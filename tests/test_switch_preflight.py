"""0.2.1: the destination's preflight (runtime_control.preflight), with every system probe replaced. No model is loaded."""
import os
import unittest
from unittest import mock

os.environ.setdefault("DSQ4_MODEL", "qwen4")
from dsq4 import catalog, runtime_control  # noqa: E402

Q4_SERVER = f"{runtime_control.paths.RUNTIMES}/splash-m1/python/bin/python3 -u -P -m server.server --port 8131"
PRODUCTION = f"{runtime_control.Production.roots(runtime_control.real_home())['assets']}/Runtimes/x/python/bin/python3 -m server.server"


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.generated = []
        self.problems = [[]]
        patches = [
            mock.patch.object(runtime_control, "owned", return_value=None),
            mock.patch.object(runtime_control.instance, "check", side_effect=lambda m: self.problems.pop(0) if self.problems else []),
            mock.patch.object(runtime_control.instance, "generate",
                              side_effect=lambda m: self.generated.append(m) or {"written": ["runtime.json"], "removed": []}),
            mock.patch.object(runtime_control, "pinned", return_value={"endpoint": "http://127.0.0.1:8130/v1"}),
            mock.patch.object(runtime_control, "available_memory_gib", return_value=10.0),
        ]
        self.pinned = patches[3]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def run_preflight(self, stopping=(), freeing=0.0, table="", busy=()):
        return runtime_control.preflight(tuple(stopping), freeing, table=table, occupied_port=lambda port: port in busy)

    def test_a_stale_configuration_is_regenerated_then_rechecked_by_the_pins(self):
        self.problems = [["runtime.json: differs from the catalog"]]
        result = self.run_preflight(stopping=["qwen4-abliterated"], freeing=40.0)
        self.assertTrue(result["ok"])
        self.assertEqual(self.generated, [runtime_control.MODEL])
        self.assertEqual(result["regenerated"], ["runtime.json"])
        runtime_control.pinned.assert_called_once()        # pinned() re-runs instance.check after generation

    def test_a_current_configuration_is_not_rewritten(self):
        self.assertEqual(self.run_preflight(freeing=40.0)["regenerated"], [])
        self.assertEqual(self.generated, [])

    def test_missing_assets_or_a_changed_runtime_refuse(self):
        for message in ("Model files are missing; nothing was started: target: /x",
                        "Splash engine, shaders or metadata adapter differ from the pinned build"):
            with self.subTest(message=message[:20]), \
                 mock.patch.object(runtime_control, "pinned", side_effect=RuntimeError(message)):
                with self.assertRaisesRegex(RuntimeError, message[:20]):
                    self.run_preflight(freeing=40.0)

    def test_the_running_models_memory_counts_as_freed(self):
        need = catalog.memory_plan(runtime_control.MODEL)["planned_gib"] + 1.5
        with self.assertRaisesRegex(RuntimeError, "Nothing was changed"):
            self.run_preflight(freeing=0.0)                   # 10 GiB free alone is not enough
        result = self.run_preflight(stopping=["qwen4-abliterated"], freeing=need)
        self.assertTrue(result["admission"]["ok"])
        self.assertAlmostEqual(result["admission"]["freeing_gib"], round(need, 2))

    def test_the_model_being_stopped_may_hold_its_process_and_port(self):
        other = "qwen4-abliterated" if runtime_control.MODEL == "qwen4" else "qwen4"
        port = catalog.model(other)["port"]
        result = self.run_preflight(stopping=[other], freeing=40.0, table=f"77 {Q4_SERVER}\n", busy={port})
        self.assertTrue(result["ok"])
        with self.assertRaisesRegex(RuntimeError, "heavyweight runtime"):
            self.run_preflight(freeing=40.0, table=f"77 {Q4_SERVER}\n")          # nothing to stop: not expected
        with self.assertRaisesRegex(RuntimeError, f"port {port}"):
            self.run_preflight(freeing=40.0, busy={port})

    def test_production_dwarfstar_or_its_ports_always_refuse(self):
        other = "qwen4-abliterated" if runtime_control.MODEL == "qwen4" else "qwen4"
        with self.assertRaisesRegex(RuntimeError, "Production DwarfStar"):
            self.run_preflight(stopping=[other], freeing=40.0, table=f"88 {PRODUCTION}\n")
        with self.assertRaisesRegex(RuntimeError, "production DwarfStar"):
            self.run_preflight(stopping=[other], freeing=40.0, busy={runtime_control.Production.PORTS[0]})

    def test_a_running_destination_needs_no_preflight(self):
        with mock.patch.object(runtime_control, "owned", return_value={"pid": 1}), \
             mock.patch.object(runtime_control, "health", return_value={"ok": True}):
            self.assertEqual(self.run_preflight(), {"ok": True, "already_running": True, "healthy": True})
        self.assertEqual(self.generated, [])

    def test_preflight_is_a_controller_action(self):
        self.assertIn("preflight", runtime_control.ACTIONS)


if __name__ == "__main__":
    unittest.main()
