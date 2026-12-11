"""M4 vision, model-free: when image input is offered, how the server is launched, what the agent provider declares,
how Workstation chats store and send images, the synthetic fixtures and their token cost, and the doctor's layered
vision rows. Live vision checks (scripts/validate/vision/) are evidence, not ordinary tests: no model is loaded here.
"""
import base64
import copy
import json
import os
import struct
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("DSQ4_MODEL", "qwen4")

from dsq4 import catalog, chats, identity, instance  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/vision"
PNG = (FIXTURES / "code.png").read_bytes()


def with_serve(**serve):
    """catalog.model patched so qwen4's serve block is replaced by `serve`."""
    real = catalog.model

    def patched(model_id):
        value = copy.deepcopy(real(model_id))
        value["serve"] = {**value.get("serve", {}), **serve}
        return value
    return mock.patch.object(catalog, "model", patched)


class ImageInputGate(unittest.TestCase):
    def test_offered_only_when_the_tower_is_served_and_validated(self):
        cases = {(True, True): False, (True, False): False, (False, False): False, (False, True): True}
        for (language_only, validated), expected in cases.items():
            with self.subTest(language_only=language_only, image_input=validated), with_serve(language_only=language_only, image_input=validated):
                self.assertIs(catalog.image_input("qwen4"), expected)

    def test_provider_declares_images_only_when_offered(self):
        profile = catalog.default_profile()["id"]
        with with_serve(language_only=False, image_input=True):
            self.assertIn("input: [text, image]", instance.provider_yaml(profile))
        for serve in ({"language_only": True, "image_input": True}, {"language_only": False, "image_input": False}):
            with self.subTest(**serve), with_serve(**serve):
                text = instance.provider_yaml(profile)
                self.assertIn("input: [text]", text)
                self.assertNotIn("image]", text)

    def test_launch_flag_follows_language_only(self):
        with with_serve(language_only=False):
            self.assertNotIn("--language-only", instance.server_command("qwen4")[0])
        with with_serve(language_only=True):
            self.assertIn("--language-only", instance.server_command("qwen4")[0])

    def test_vision_changes_nothing_else_in_the_launch(self):
        with with_serve(language_only=True):
            text_only = instance.server_command("qwen4")[0]
        with with_serve(language_only=False):
            vision = instance.server_command("qwen4")[0]
        self.assertEqual([a for a in text_only if a != "--language-only"], vision)
        for flag, value in (("--max-context", "131072"), ("--verify-rows", "all"), ("--served-model-name", "qwen4-35b-a3b")):
            self.assertEqual(vision[vision.index(flag) + 1], value)

    def test_catalog_payload_reports_image_input(self):
        model = next(m for m in catalog.summary()["models"] if m["id"] == "qwen4")
        self.assertIs(model["image_input"], catalog.image_input("qwen4"))

    def test_admission_counts_the_vision_tower(self):
        self.assertGreaterEqual(catalog.model("qwen4")["memory"]["projector_gib"], 0.8)


class Fixtures(unittest.TestCase):
    def test_dimensions_and_token_cost(self):
        manifest = json.loads((FIXTURES / "manifest.json").read_text())
        expected_tokens = {"text.png": 102, "shapes.png": 152, "code.png": 182}  # measured live in M4
        for name, entry in manifest.items():
            with self.subTest(image=name):
                data = (FIXTURES / name).read_bytes()
                self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
                width, height = struct.unpack(">II", data[16:24])
                self.assertEqual((width, height), (entry["width"], entry["height"]))
                self.assertLess(len(data), 64 * 1024, "fixtures stay small")
                # Splash's Qwen resize keeps sides that are multiples of 32 as they are: (H/32)*(W/32) merged tokens + 2 markers
                self.assertEqual(width % 32 + height % 32, 0)
                self.assertEqual((height // 32) * (width // 32) + 2, expected_tokens[name])

    @unittest.skipUnless((identity.default_roots(Path(os.path.expanduser("~")))["assets"] / "Runtimes/splash-m1-1.7.7-m1/server/images.py").is_file(),
                         "Splash runtime not installed")
    def test_splash_resize_agrees(self):
        runtime = identity.default_roots(Path(os.path.expanduser("~")))["assets"] / "Runtimes/splash-m1-1.7.7-m1"
        code = ("import json, sys; sys.path.insert(0, sys.argv[1]); from server import images; "
                "print(json.dumps([images.smart_resize(h, w, images.MAX_PIXELS) for h, w in ((160, 640), (320, 480), (288, 640))]))")
        with tempfile.TemporaryDirectory() as home:
            result = subprocess.run([str(runtime / "python/bin/python3"), "-I", "-B", "-c", code, str(runtime)],
                                    capture_output=True, text=True, timeout=60, env={"HOME": home, "PATH": "/usr/bin:/bin"}, cwd=home)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [[160, 640], [320, 480], [288, 640]])


class FakeAgent:
    prompts: list = []

    def __init__(self, profile_id, workspace):
        workspace.mkdir(parents=True, exist_ok=True)

    def request(self, method, params, timeout, on_update=None):
        if method == "session/new":
            return {"sessionId": "agent-session-1"}
        if method == "session/prompt":
            FakeAgent.prompts.append(params["prompt"])
            on_update({"sessionUpdate": "agent_message_chunk", "content": {"text": "4500"}})
            return {"stopReason": "end_turn", "usage": {"inputTokens": 10, "outputTokens": 1, "totalTokens": 11}}
        return {}

    def close(self):
        pass


class WorkstationImages(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(chats, "ROOT", Path(self.directory.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.directory.cleanup)
        self.chat = chats.create(catalog.default_profile()["id"])
        FakeAgent.prompts = []

    def image(self, data=PNG, mime="image/png"):
        return {"mimeType": mime, "data": base64.b64encode(data).decode()}

    def test_stored_once_in_the_chats_own_folder(self):
        stored = chats.store_images(self.chat["id"], [self.image(), self.image()])
        self.assertEqual(len({s["file"] for s in stored}), 1)
        path = chats.image_path(self.chat["id"], stored[0]["file"])
        self.assertEqual(path.parent, Path(self.directory.name) / self.chat["id"] / "images")
        self.assertEqual(path.read_bytes(), PNG)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(stored[0], {"file": path.name, "mime_type": "image/png", "bytes": len(PNG)})

    def test_refusals(self):
        for images, why in (([self.image()] * (chats.MAX_IMAGES + 1), "at most"),
                            ([self.image(mime="image/svg+xml")], "PNG, JPEG"),
                            ([self.image(data=b"GIF89a" + PNG[6:])], "does not match"),
                            ([self.image(mime="image/jpeg")], "does not match"),
                            ([{"mimeType": "image/png", "data": "not base64!"}], "Invalid image data"),
                            ([self.image(data=PNG[:8] + b"\0" * (chats.MAX_IMAGE_BYTES + 1))], "at most 8 MB")):
            with self.subTest(why=why), self.assertRaisesRegex(chats.ChatError, why):
                chats.store_images(self.chat["id"], images)
        self.assertFalse((Path(self.directory.name) / self.chat["id"] / "images").exists())

    def test_image_names_are_never_paths(self):
        stored = chats.store_images(self.chat["id"], [self.image()])
        for name in ("../chat.json", "/etc/hosts", stored[0]["file"].replace(".png", ".svg"), "a" * 64 + ".png", stored[0]["file"] + "/x"):
            with self.subTest(name=name), self.assertRaises(chats.ChatError):
                chats.image_path(self.chat["id"], name)

    def test_turn_sends_acp_image_blocks_and_records_metadata_only(self):
        with mock.patch.object(catalog, "image_input", return_value=True):
            turns = chats.Turns()
            turns.start(self.chat["id"], "What is TIMEOUT_MS?", ["qwen4"], agent_factory=FakeAgent, images=[self.image()])
            for _ in range(100):
                if not turns.progress(self.chat["id"]):
                    break
                time.sleep(0.05)
        prompt = FakeAgent.prompts[0]
        self.assertEqual(prompt[0], {"type": "text", "text": "What is TIMEOUT_MS?"})
        self.assertEqual(prompt[1], {"type": "image", "mimeType": "image/png", "data": base64.b64encode(PNG).decode()})
        record = json.loads((Path(self.directory.name) / self.chat["id"] / "chat.json").read_text())
        user = [m for m in record["messages"] if m["role"] == "user"][0]
        self.assertEqual(list(user["images"][0]), ["file", "mime_type", "bytes"])
        self.assertNotIn(base64.b64encode(PNG).decode()[:40], json.dumps(record))

    def test_images_refused_while_the_model_does_not_take_them(self):
        with mock.patch.object(catalog, "image_input", return_value=False):
            with self.assertRaisesRegex(chats.ChatError, "does not take images"):
                chats.Turns().start(self.chat["id"], "look", ["qwen4"], agent_factory=FakeAgent, images=[self.image()])
        self.assertFalse((Path(self.directory.name) / self.chat["id"] / "images").exists())

    def test_fork_copies_the_images_it_references(self):
        stored = chats.store_images(self.chat["id"], [self.image()])
        record = chats.get(self.chat["id"])
        chats.add_message(record, "user", "see this", images=stored)
        chats.add_message(record, "assistant", "ok")
        chats._write(record)
        fork = chats.fork(self.chat["id"])
        self.assertEqual(chats.image_path(fork["id"], stored[0]["file"]).read_bytes(), PNG)

class ImagePaths(unittest.TestCase):
    def test_images_live_in_q4_data_only(self):
        from dsq4 import paths
        self.assertEqual(chats.ROOT, paths.DATA / "chats")
        self.assertTrue(chats.images_dir("c20260101000000-abcdef").is_relative_to(paths.DATA))
        self.assertIsNone(identity.overlaps_production(chats.ROOT))


class Service(unittest.TestCase):
    def test_request_body_is_bounded(self):
        from dsq4 import service
        largest_message = chats.MAX_IMAGES * (chats.MAX_IMAGE_BYTES * 4 // 3 + 4) + 65536
        self.assertGreater(service.MAX_REQUEST_BYTES, largest_message)
        self.assertLessEqual(service.MAX_REQUEST_BYTES, 64 << 20)


class DoctorRows(unittest.TestCase):
    def rows(self):
        from dsq4 import diagnostics
        prefix = catalog.model("qwen4")["display_name"] + " vision"  # qwen4's rows (M17: each model has its own)
        return {r["name"]: r for r in diagnostics.checks() if r["name"].startswith(prefix)}

    def test_layers_are_separate_and_never_ready_while_text_only(self):
        with with_serve(language_only=True, image_input=False):
            rows = self.rows()
        names = {name.split(" ", 1)[1] for name in rows}
        self.assertEqual(names, {"vision (model)", "vision in Workstation chats", "vision in the agent", "vision in Zed"})
        self.assertTrue(all(r["level"] == "pending" for r in rows.values()))


if __name__ == "__main__":
    unittest.main()
