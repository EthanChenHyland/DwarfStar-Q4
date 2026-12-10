"""M13 inference telemetry, model-free: the /status mapping, window scopes and resets, receipts, the hub, the sampler's
lifecycle, failure behaviour, privacy, the disable switch and ports. The agent transport's receipts run through Q4's
real transport in tests/js/inference_receipt_fixture.ts (Bun)."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from dsq4 import identity, paths, telemetry
from dsq4.telemetry import hub as hub_module
from dsq4.telemetry import inference as I

CODE = Path(__file__).resolve().parents[1]
BUN = shutil.which("bun") or str(Path.home() / ".bun/bin/bun")
VENDOR = CODE / "acp" / "vendor" / "omp" / "pi-ai" / "src"
SECRET = "PROMPT-SECRET-7f3a"


def status(instance="a1b2c3d4e5f6", started=1000.0, prefill=100, prefill_ms=500.0, decode=200, decode_ms=2000.0, drafted=300,
           accepted=150, prompt=100, reused=0, completed=1, encodes=0, ple_req=50, ple_read=10, active=(), step=None, **extra):
    value = {
        "schema_version": 8, "ready": True, "verify_rows": "all", "thermal_state": "nominal", "memory_pressure": "normal", "vision": True,
        "maximum_context_tokens": 131072, "weights": {"released": False},
        "instance": {"id": instance, "started_at": started, "model": "mlx-community/Qwen4-35B-A3B-4bit"},
        "requests": {"submitted": completed + len(active), "completed": completed, "cancelled": 0, "timed_out": 0, "failed": 0},
        "active_requests": list(active),
        "metrics": {"prefill_input_tokens": prefill, "prefill_wall_ms": prefill_ms, "prefill_tokens_per_second": prefill * 1000 / prefill_ms,
                    "decode_output_tokens": decode, "decode_wall_ms": decode_ms, "decode_tokens_per_second": decode * 1000 / decode_ms,
                    "drafted_tokens": drafted, "accepted_draft_tokens": accepted, "draft_acceptance_rate": accepted / drafted,
                    "ttft_ms": {"p50": 150.0, "p95": 300.0, "samples": completed}, "itl_ms": {"p50": 10.0, "p95": 40.0, "samples": 9},
                    "current_decode_batch": step or {"valid": False}},
        "cache": {"prompt_tokens": prompt, "reused_tokens": reused, "token_hit_rate": reused / prompt if prompt else 0,
                  "reuse_ends": {"nothing_matched": 1, "prefix_end": 0, "kv_without_state": 0, "disk_read_failed": 0, SECRET: 5}},
        "streamed_table": {"table_bytes": 11520222192, "cache_bytes": 208142336, "cache_capacity_rows": 2097152, "cached_rows": 600,
                           "evictions": 0, "read_bytes": 4096, "read_errors": 0, "read_ms": {"p50": 1.0, "p95": 2.0, "samples": 9},
                           "prefill": {"requested_rows": ple_req, "hit_rows": ple_req - ple_read, "read_rows": ple_read, "hit_rate": 0.8},
                           "decode": {"requested_rows": 0, "hit_rows": 0, "read_rows": 0, "hit_rate": 0}},
        "images": {"encodes": encodes, "embedding_reuses": 0, "arena_bytes": 0, "cached_bytes": 0},
        "memory_actual": {"current_bytes": 23 << 30, "peak_bytes": 24 << 30},
        "memory_governor": {"headroom_bytes": 30 << 30, "host_telemetry": {"phys_footprint_bytes": 23 << 30, "compressed_bytes": 0},
                            "accounts": [{"name": "kv", "current_bytes": 95682560}, {"name": "vision_arena", "current_bytes": 0},
                                         {"name": SECRET, "current_bytes": 1}]},
        "memory_plan": {"model": {"memory": {"target_weights_bytes": 19766936576, "draft_weights_bytes": 406208512, "vision_weights_bytes": 901939200}}},
        "kv": {"pages_active": 3, "pages_allocated": 512, "active_bytes": 1000, "block_tokens": 32},
        "state": {"bytes": 2048},
        "model_timing": {"prefill": {"total_gpu_ms": 10.0}, "decode": {"total_gpu_ms": 20.0}},
        # Unknown and content-bearing fields a future Splash might add: ignored, never copied.
        "future_field": {"text": SECRET}, "last_prompt": SECRET,
    }
    value.update(extra)
    return value


class SnapshotTests(unittest.TestCase):
    def test_a_read_maps_to_the_versioned_schema_with_scopes(self):
        value, baseline = I.snapshot(status(), None, now=10.0)
        self.assertEqual(value["schema"], "dsq4.inference/1")
        self.assertEqual(value["state"], "running")
        self.assertEqual(value["reset"], "first_read")
        self.assertNotIn("window", value)  # no window on the first read: nothing is invented
        self.assertEqual(value["lifetime"]["drafted"], 300)
        self.assertAlmostEqual(value["lifetime"]["acceptance"], 0.5)
        self.assertEqual(value["runtime"]["instance"], "a1b2c3d4e5f6")
        self.assertEqual(value["capabilities"]["routing"], "unavailable")
        self.assertEqual(value["memory"]["weights"]["target_bytes"], 19766936576)
        self.assertEqual(baseline["counters"]["decode_tokens"], 200)

    def test_the_window_is_the_difference_of_two_reads_of_one_engine(self):
        _, b = I.snapshot(status(), None, now=10.0)
        value, _ = I.snapshot(status(prefill=1100, prefill_ms=1500.0, decode=300, decode_ms=3000.0, drafted=400, accepted=230,
                                     prompt=1100, reused=800, completed=2, encodes=1, ple_req=150, ple_read=30), b, now=10.2)
        w = value["window"]
        self.assertEqual(w["interval_ms"], 200.0)
        self.assertEqual((w["prefill_tokens"], w["decode_tokens"], w["drafted"], w["accepted"]), (1000, 100, 100, 80))
        self.assertAlmostEqual(w["prefill_tokens_per_second"], 1000.0)
        self.assertAlmostEqual(w["decode_tokens_per_second"], 100.0)
        self.assertAlmostEqual(w["acceptance"], 0.8)
        self.assertAlmostEqual(w["reuse"], 0.8)
        self.assertEqual((w["requests_completed"], w["image_encodes"], w["ple_rows_requested"], w["ple_rows_read"]), (1, 1, 100, 20))

    def test_an_idle_window_has_no_rates_rather_than_zero_rates(self):
        _, b = I.snapshot(status(), None, now=10.0)
        w = I.snapshot(status(), b, now=10.2)[0]["window"]
        self.assertEqual(w["decode_tokens"], 0)
        self.assertNotIn("decode_tokens_per_second", w)
        self.assertNotIn("acceptance", w)

    def test_a_new_engine_or_a_counter_reset_starts_over_instead_of_mixing_processes(self):
        _, b = I.snapshot(status(decode=5000), None, now=10.0)
        restarted, b2 = I.snapshot(status(instance="ffff0000ffff", started=2000.0, decode=10), b, now=10.2)
        self.assertEqual(restarted["reset"], "model_start")
        self.assertNotIn("window", restarted)
        self.assertEqual(restarted["lifetime"]["decode_tokens"], 10)
        reset, _ = I.snapshot(status(instance="ffff0000ffff", started=2000.0, decode=3), b2, now=10.4)
        self.assertEqual(reset["reset"], "counter_reset")
        self.assertNotIn("window", reset)

    def test_live_requests_and_the_latest_decode_step(self):
        active = [{"id": 7, "phase": "decode", "prompt_tokens": 900, "prompt_processed": 900, "generated_tokens": 12, "max_new_tokens": 32768,
                   "age_ms": 1500, "prompt": SECRET}]
        step = {"valid": True, "width": 1, "output_tokens": 5, "drafted_tokens": 7, "accepted_draft_tokens": 4, "wall_ms": 40.0, "tokens_per_second": 125.0}
        live = I.snapshot(status(active=active, step=step), None)[0]["live"]
        self.assertEqual(live["phase"], "decode")
        self.assertEqual(live["requests"][0], {k: v for k, v in active[0].items() if k != "prompt"})
        self.assertEqual(live["last_step"]["accepted"], 4)
        prefill = I.snapshot(status(active=[{"id": 8, "phase": "prefill"}]), None)[0]["live"]
        self.assertEqual(prefill["phase"], "prefill")
        self.assertEqual(I.snapshot(status(), None)[0]["live"]["phase"], "idle")

    def test_missing_fields_stay_missing_and_bad_values_are_dropped(self):
        s = status()
        del s["streamed_table"], s["images"]
        s["metrics"]["decode_tokens_per_second"] = float("nan")
        s["metrics"]["drafted_tokens"] = "300"
        s["thermal_state"] = "melting"
        value = I.snapshot(s, None)[0]
        self.assertNotIn("ple", value)
        self.assertNotIn("decode_tokens_per_second", value["lifetime"])
        self.assertNotIn("drafted", value["lifetime"])
        self.assertNotIn("thermal_state", value["runtime"])

    def test_a_server_that_is_not_ready_or_not_json_is_unavailable(self):
        for bad in (None, "nope", [], {"ready": False}, {"ready": "yes"}):
            value, baseline = I.snapshot(bad, None)
            self.assertEqual(value["state"], "unavailable")
            self.assertIsNone(baseline)

    def test_privacy_no_text_from_status_reaches_a_snapshot(self):
        active = [{"id": 1, "phase": SECRET, "prompt": SECRET}]
        s = status(active=active)
        s["instance"]["id"] = SECRET
        value = json.dumps(I.snapshot(s, None)[0])
        self.assertNotIn(SECRET, value)
        self.assertNotIn(SECRET.lower(), value.lower())


class ReceiptTests(unittest.TestCase):
    def test_numbers_and_enums_only_with_splash_derived_ratios(self):
        event = {"kind": "inference_request", "t": 5.0, "prompt_tokens": 1200, "cached_tokens": 1024, "output_tokens": 200, "drafted": 300,
                 "accepted": 160, "cycles": 40, "ttft_ms": 411.0, "reuse_end": "prefix_end", "outcome": "stop", "effort": "low",
                 "profile": "qwen4-low", "content": SECRET, "path": "/x/" + SECRET, "prompt_ms": "410", "images": 2, "wall_ms": -1}
        r = I.receipt(event)
        self.assertEqual(r["scope"], "request")
        self.assertAlmostEqual(r["tokens_per_cycle"], 1 + 160 / 40)
        self.assertAlmostEqual(r["acceptance"], 160 / 300)
        self.assertAlmostEqual(r["reuse"], 1024 / 1200)
        self.assertEqual((r["outcome"], r["effort"], r["profile"], r["reuse_end"], r["images"]), ("stop", "low", "qwen4-low", "prefix_end", 2))
        self.assertNotIn("prompt_ms", r)  # a string is not a number
        self.assertNotIn("wall_ms", r)  # nor is a negative count
        self.assertNotIn(SECRET, json.dumps(r))

    def test_unknown_enums_and_empty_events_are_refused(self):
        self.assertIsNone(I.receipt({"content": SECRET}))
        self.assertIsNone(I.receipt("not a dict"))
        r = I.receipt({"outcome": "guard_stopped"})
        self.assertEqual(r["outcome"], "guard_stopped")
        r = I.receipt({"output_tokens": 3, "outcome": SECRET, "effort": SECRET, "profile": SECRET, "reuse_end": SECRET})
        self.assertEqual(set(r) - {"schema", "scope", "t"}, {"output_tokens"})

    def test_parse_tolerates_newer_versions_and_unknown_fields_and_rejects_the_rest(self):
        self.assertEqual(I.parse(json.dumps({"schema": "dsq4.inference/2", "new": {"x": 1}}))["new"], {"x": 1})
        for bad in (b"\xff\xfe", "{", "[]", json.dumps({"schema": "other/1"}), None):
            self.assertIsNone(I.parse(bad))


class HubTests(unittest.TestCase):
    def setUp(self):
        self.hub = hub_module.Hub(event_port=1, record=False)
        self.sub = self.hub.subscribe()

    def drain(self):
        out = []
        while not self.sub.queue.empty():
            out.append(self.sub.queue.get_nowait())
        return out

    def test_receipts_and_snapshots_reach_subscribers_but_are_never_recorded(self):
        with mock.patch.object(self.hub, "_record") as record:
            self.hub.ingest({"kind": "inference_request", "src": "agent", "output_tokens": 5, "outcome": "stop", "content": SECRET})
            self.hub.inference({"schema": I.SCHEMA, "state": "running"})
            record.assert_not_called()
        events = self.drain()
        self.assertEqual([e["kind"] for e in events], ["inference_request", "inference"])
        self.assertNotIn(SECRET, json.dumps(events))
        self.assertEqual(self.hub.snapshot()["inference"]["state"], "running")
        self.assertEqual(self.hub.snapshot()["inference_request"]["output_tokens"], 5)

    def test_spoofed_snapshots_and_malformed_receipts_are_counted_and_dropped(self):
        self.hub.ingest({"kind": "inference", "state": "running", "src": "agent"})
        self.hub.ingest({"kind": "inference_request", "content": SECRET})
        self.assertEqual(self.drain(), [])
        self.assertEqual((self.hub.counts["refused"], self.hub.counts["malformed"]), (1, 1))
        self.assertNotIn("inference", self.hub.snapshot())

    def test_a_model_start_or_stop_clears_the_live_inference_picture(self):
        self.hub.inference({"schema": I.SCHEMA, "state": "running"})
        self.hub.ingest({"kind": "runtime", "phase": "starting", "model": "qwen4"})
        self.assertNotIn("inference", self.hub.snapshot())

    def test_garbage_datagrams_never_stop_the_receiver(self):
        port = free_udp_port()
        hub = hub_module.Hub(event_port=port, record=False)
        hub.start()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
                for data in (b"\x00\xff", b"{", b"[1,2]", json.dumps({"kind": "inference_request", "drafted": "x"}).encode(),
                             json.dumps({"kind": "inference_request", "drafted": 10, "accepted": 4, "cycles": 2}).encode()):
                    sender.sendto(data, ("127.0.0.1", port))
            deadline = time.time() + 3
            while time.time() < deadline and "inference_request" not in hub.snapshot():
                time.sleep(0.05)
            self.assertAlmostEqual(hub.snapshot()["inference_request"]["tokens_per_cycle"], 3.0)
            self.assertGreaterEqual(hub.counts["malformed"], 2)
        finally:
            hub.stop()


def free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class SamplerTests(unittest.TestCase):
    def make(self, statuses, watched=True, endpoint="http://127.0.0.1:8130/v1", enabled=True):
        self.published, self.reads = [], []
        sequence = iter(statuses)

        def fetch(url):
            self.reads.append(url)
            return next(sequence)

        clock = iter(x * 0.2 for x in range(1000))
        self.watched, self.endpoint, self.enabled = watched, endpoint, enabled
        return I.Sampler(self.published.append, lambda: self.endpoint, lambda: self.watched, enabled=lambda: self.enabled,
                         fetch=fetch, clock=lambda: next(clock))

    def test_nothing_is_read_unless_watched_enabled_and_a_model_runs(self):
        for watched, endpoint, enabled in ((False, "http://x/v1", True), (True, None, True), (True, "http://x/v1", False)):
            sampler = self.make([status()], watched=watched, endpoint=endpoint, enabled=enabled)
            for _ in range(5):
                sampler.step()
            self.assertEqual((self.reads, self.published), ([], []))

    def test_lifecycle_running_then_stopped_then_restarted(self):
        sampler = self.make([status(), status(decode=260), status(instance="bbbb0000bbbb", decode=4)])
        first, second = sampler.step(), sampler.step()
        self.assertEqual((first["reset"], second["window"]["decode_tokens"]), ("first_read", 60))
        self.endpoint = None  # model stopped
        offline = sampler.step()
        self.assertEqual(offline["state"], "offline")
        self.assertIsNone(sampler.step())  # said once, not every tick
        self.endpoint = "http://127.0.0.1:8130/v1"
        restarted = sampler.step()
        self.assertEqual(restarted["reset"], "first_read")  # the stopped engine's baseline is gone
        self.assertEqual(restarted["lifetime"]["decode_tokens"], 4)

    def test_a_failed_read_or_a_failing_consumer_never_raises(self):
        sampler = self.make([None, status()])
        self.assertEqual(sampler.step()["state"], "unavailable")
        sampler.publish = mock.Mock(side_effect=RuntimeError("consumer gone"))
        sampler.step()
        self.assertEqual(sampler.failures, 1)
        sampler.endpoint = mock.Mock(side_effect=RuntimeError("state failed"))
        sampler.step()

    def test_the_rate_is_five_reads_a_second_at_most(self):
        self.assertEqual(I.POLL_HZ, 5.0)
        sampler = I.Sampler(lambda v: None, lambda: None, lambda: False)
        self.assertAlmostEqual(sampler.interval, 0.2)


class SwitchAndPortTests(unittest.TestCase):
    def test_telemetry_can_be_disabled_by_environment_or_local_config(self):
        with mock.patch.dict(os.environ, {"DSQ4_TELEMETRY": "0"}):
            self.assertFalse(telemetry.enabled())
        with mock.patch.dict(os.environ, {"DSQ4_TELEMETRY": "1"}), mock.patch.object(paths, "local_config", return_value={"telemetry": False}):
            self.assertFalse(telemetry.enabled())
        with mock.patch.dict(os.environ, {"DSQ4_TELEMETRY": "1"}), mock.patch.object(paths, "local_config", return_value={}):
            self.assertTrue(telemetry.enabled())

    def test_disabled_emit_sends_nothing(self):
        with mock.patch.dict(os.environ, {"DSQ4_TELEMETRY": "0"}), mock.patch.object(telemetry, "_socket") as sock:
            telemetry.emit("runtime", phase="running")
            sock.sendto.assert_not_called()

    def test_q4_telemetry_never_uses_production_ports(self):
        self.assertNotIn(identity.TELEMETRY_PORT, identity.Production.PORTS)
        self.assertNotIn(identity.SERVICE_PORT, identity.Production.PORTS)
        for port in identity.Production.PORTS:
            with mock.patch.dict(os.environ, {"DSQ4_TELEMETRY_PORT": str(port), "DSQ4_HTTP_PORT": str(port)}):
                self.assertEqual((telemetry.event_port(), telemetry.http_port()), (identity.TELEMETRY_PORT, identity.SERVICE_PORT))


@unittest.skipUnless(Path(BUN).exists() and VENDOR.is_dir(), "needs Bun and Q4's Oh My Pi sources")
class AgentReceiptFixtureTests(unittest.TestCase):
    """tests/js/inference_receipt_fixture.ts: receipts from Q4's real transport over loopback UDP."""

    @classmethod
    def setUpClass(cls):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("DSQ4_GUARD", "DSQ4_WIRE", "DSQ4_LATENCY", "DSQ4_INSTANCE", "DSQ4_TELEMETRY"))}
        result = subprocess.run([BUN, "run", str(CODE / "tests/js/inference_receipt_fixture.ts")], cwd=CODE, env=env,
                                capture_output=True, text=True, timeout=120)
        if result.returncode:
            raise AssertionError(result.stderr[-2000:])
        cls.r = json.loads(result.stdout)

    def test_one_receipt_per_request_with_splash_numbers(self):
        for kind, outcome in (("normal", "stop"), ("tool", "tool_calls")):
            receipts = self.r[kind]["receipts"]
            self.assertEqual(len(receipts), 1, kind)
            r = I.receipt(receipts[0])
            self.assertEqual((r["outcome"], r["cycles"], r["accepted"], r["cached_tokens"], r["reuse_end"]), (outcome, 40, 160, 1024, "prefix_end"))
            self.assertAlmostEqual(r["tokens_per_cycle"], 5.0)

    def test_older_servers_malformed_chunks_and_guard_stops_still_produce_a_safe_receipt(self):
        self.assertEqual(I.receipt(self.r["old"]["receipts"][0])["prompt_tokens"], 1200)
        self.assertNotIn("cycles", self.r["old"]["receipts"][0])
        self.assertEqual(len(self.r["malformed"]["receipts"]), 1)
        self.assertEqual(I.receipt(self.r["loop"]["receipts"][0])["outcome"], "guard_stopped")
        self.assertEqual(self.r["loop"]["terminal"], "error")  # the guard still stops the request

    def test_no_receiver_changes_nothing(self):
        self.assertEqual((self.r["no_receiver"]["terminal"], self.r["no_receiver"]["stop_reason"], self.r["no_receiver"]["receipts"]),
                         ("done", "stop", []))

    def test_no_text_ever_leaves_the_transport(self):
        self.assertFalse(self.r["secret_anywhere"])
        u = self.r["units"]
        self.assertIsNone(u["absorb_text_only"])
        self.assertEqual(u["absorb_bad_types"], {})
        self.assertEqual(u["facts"], {"images": 2, "effort": "high"})
        self.assertEqual(u["facts_unknown_effort"], {"images": 0})
        self.assertEqual(u["outcomes"], ["stop", "length", "tool_calls", "stop", "guard_stopped", "interrupted"])


class WorkstationCardsTests(unittest.TestCase):
    """tests/js/inference_cards_smoke.mjs: the Advanced view's Qwen4 runtime cards (inference.js), headless."""

    @classmethod
    def setUpClass(cls):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node is not installed")
        result = subprocess.run([node, str(CODE / "tests/js/inference_cards_smoke.mjs")], capture_output=True, text=True, timeout=60)
        if result.returncode:
            raise AssertionError(result.stderr[-2000:])
        cls.out = json.loads(result.stdout)

    def test_no_state_renders_a_fake_or_broken_value(self):
        for state, html in self.out.items():
            for bad in ("NaN", "undefined", "null", "Infinity"):
                self.assertNotIn(bad, html, state)

    def test_stopped_and_unavailable_say_so_instead_of_showing_numbers(self):
        self.assertIn("No model running", self.out["offline"])
        self.assertIn("did not answer", self.out["unavailable"])
        self.assertNotIn("tok/s", self.out["stopped"])

    def test_live_values_appear_while_decoding_with_their_scope(self):
        self.assertIn("108.5 tok/s", self.out["decode"])
        self.assertIn("4 of 7 accepted", self.out["decode"])
        self.assertIn("ACTIVE", self.out["decode"])  # an image encode in the window
        self.assertIn("Tokens per cycle", self.out["receipt"])
        self.assertIn("last request", self.out["receipt"])

    def test_a_new_engine_shows_nothing_from_the_old_one_and_hides_what_it_lacks(self):
        restarted = self.out["restarted"]
        self.assertNotIn("PLE", restarted)
        self.assertNotIn("Vision", restarted)
        self.assertNotIn("999", restarted)
        self.assertNotIn("999", self.out["newer"])

    def test_a_fresh_engine_shows_no_zero_rates_percentiles_reuse_or_acceptance(self):
        fresh = self.out["fresh"]
        for label in ("TTFT p50 / p95", "0.0 tok/s", "0 ms / 0 ms", "Prefix reuse", "Acceptance", "0.0% of 0"):
            self.assertNotIn(label, fresh)
        self.assertIn("Metal in use", fresh)  # what Splash did measure is still shown
        self.assertIn("TTFT p50 / p95", self.out["idle"])

    def test_routing_is_never_drawn_and_is_named_as_not_reported(self):
        for state in ("idle", "decode", "receipt", "newer"):
            self.assertNotIn("<h2>Routing", self.out[state])
            self.assertIn("routing, shared expert, stage timing", self.out[state])


@unittest.skipUnless(sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").exists() and Path(BUN).exists(), "macOS seatbelt and Bun")
class AgentSandboxTelemetryTests(unittest.TestCase):
    """A Workspace Auto agent's telemetry datagrams leave its Seatbelt (they were refused before M13: EPERM on bind),
    and production DwarfStar's ports stay closed to UDP."""

    def setUp(self):
        sys.path.insert(0, str(CODE / "agent-tools"))
        import boundary

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.workspace = Path(folder.name) / "workspace"
        self.workspace.mkdir()
        with mock.patch.object(boundary, "mode", return_value="safe_auto"):
            self.rules_text = boundary.tooling_policy(self.workspace)
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.settimeout(3)
        self.addCleanup(self.listener.close)
        self.port = self.listener.getsockname()[1]

    def send(self, rules):
        code = ("import dgram from 'node:dgram'; const s=dgram.createSocket('udp4'); s.on('error',()=>process.exit(3)); s.bind(0,'127.0.0.1'); "
                f"s.send(Buffer.from('{{\"kind\":\"probe\"}}'), {self.port}, '127.0.0.1', ()=>s.close());")
        subprocess.run(["/usr/bin/sandbox-exec", "-p", rules, BUN, "-e", code], cwd=self.workspace, capture_output=True, timeout=30)
        try:
            return json.loads(self.listener.recv(1024))
        except socket.timeout:
            return None

    def test_a_loopback_datagram_reaches_the_hub_port(self):
        self.assertEqual(self.send(self.rules_text), {"kind": "probe"})

    def test_without_the_loopback_bind_rule_it_is_refused(self):
        refused = "\n".join(line for line in self.rules_text.splitlines() if "local udp" not in line)
        self.assertIsNone(self.send(refused))

    def test_production_ports_are_denied_for_udp_as_for_tcp(self):
        for port in identity.Production.PORTS:
            self.assertIn(f'(deny network-outbound (remote udp "localhost:{port}"))', self.rules_text)
            self.assertIn(f'(deny network-outbound (remote tcp "localhost:{port}"))', self.rules_text)
        self.assertNotIn('(allow network-bind (local udp "*', self.rules_text)


if __name__ == "__main__":
    unittest.main()
