"""The switching state machine, with the per-model controller replaced by a fake."""
import json
import os
import unittest
from unittest import mock

from dsq4 import catalog, service
from tests.support import synthetic_catalog

SYNTHETIC = synthetic_catalog.build()


class FakeControllers:
    """Stands in for `dsq4 runtime --model ID ACTION` and records the calls."""

    def __init__(self, running=None, healthy=True, available_gib=60.0, start_error=None, stop_error=None, start_error_but_up=False,
                 preflight_error=None, regenerated=(), start_errors=None, unhealthy_after_start=()):
        self.start_error_but_up = start_error_but_up
        self.preflight_error = preflight_error
        self.regenerated = list(regenerated)
        self.start_errors = dict(start_errors or {})      # model -> error, for that model's start only
        self.unhealthy_after_start = set(unhealthy_after_start)
        self.preflights = []
        self.running = set(running or [])
        self.healthy = healthy
        self.available_gib = available_gib
        self.start_error = start_error
        self.stop_error = stop_error
        self.calls = []

    def __call__(self, model_id, *arguments, timeout=None):
        action = arguments[0]
        self.calls.append((model_id, action))
        if action == "status":
            return {"ok": True, "running": model_id in self.running, "healthy": model_id in self.running and self.healthy,
                    "pid": 100 if model_id in self.running else None, "endpoint": "http://127.0.0.1:1/v1"}
        if action == "stop":
            if self.stop_error:
                return {"ok": False, "error": self.stop_error}
            self.running.discard(model_id)
            return {"ok": True, "stopped": 100}
        if action == "requirement":
            return {"ok": True, "required_gib": 52.09, "available_gib": self.available_gib}
        if action == "preflight":
            self.preflights.append((model_id, arguments[1:]))
            if self.preflight_error:
                return {"ok": False, "error": self.preflight_error}
            return {"ok": True, "regenerated": self.regenerated,
                    "admission": {"required_gib": 29.25, "available_gib": self.available_gib}}
        if action == "start":
            self.assert_exclusive(model_id)
            if model_id in self.start_errors:
                return {"ok": False, "error": self.start_errors[model_id]}
            if self.start_error_but_up:
                self.running.add(model_id)
                return {"ok": False, "error": "controller interrupted"}
            if self.start_error:
                return {"ok": False, "error": self.start_error}
            self.running.add(model_id)
            return {"ok": True, "pid": 101, "load_seconds": 2.0}
        if action == "health":
            return {"ok": self.healthy and model_id not in self.unhealthy_after_start}
        raise AssertionError(action)

    def assert_exclusive(self, model_id):
        assert not (self.running - {model_id}), "a second model would be loaded"


class LifecycleTests(unittest.TestCase):
    """Runs on a synthetic three-model catalog (tests/support/synthetic_catalog.py): Q4 ships one model, but the
    inherited switching logic is model-agnostic and stays covered."""

    def setUp(self):
        load = mock.patch.object(catalog, "load", return_value=SYNTHETIC)
        load.start()
        self.addCleanup(load.stop)
        self.saved = {}
        patches = [mock.patch.object(service, "store_selection"), mock.patch.object(service, "store_active",
                   side_effect=lambda p: self.saved.__setitem__("active", p)), mock.patch.object(service, "lifecycle_log")]
        self.selection, self.active, _ = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)

    def switch(self, fake, profile, lifecycle=None):
        with mock.patch.object(service, "controller", fake):
            result = (lifecycle or service.Lifecycle()).switch(profile)
        return result, self.active

    def stop(self, fake, lifecycle=None):
        with mock.patch.object(service, "controller", fake):
            return (lifecycle or service.Lifecycle()).stop_all()

    def test_start_from_idle(self):
        fake = FakeControllers()
        result, store = self.switch(fake, "qwen4-high")
        self.assertTrue(result["ok"])
        self.assertEqual(fake.running, {"qwen4"})
        store.assert_called_once_with("qwen4-high")
        self.selection.assert_called_once_with("qwen4-high")

    def test_switching_family_stops_the_other_model_first(self):
        fake = FakeControllers(running=["qwen4"])
        result, _ = self.switch(fake, "alpha-high")
        self.assertTrue(result["ok"])
        self.assertEqual(fake.running, {"alpha"})
        self.assertLess(fake.calls.index(("qwen4", "stop")), fake.calls.index(("alpha", "start")))

    def test_changing_effort_does_not_restart(self):
        fake = FakeControllers(running=["beta"])
        result, store = self.switch(fake, "beta-xhigh")
        self.assertTrue(result["ok"])
        self.assertNotIn(("beta", "start"), fake.calls)
        self.assertNotIn(("beta", "stop"), fake.calls)
        store.assert_called_once_with("beta-xhigh")

    def test_refused_stop_leaves_everything_as_it_was(self):
        fake = FakeControllers(running=["qwen4"], stop_error="A client is connected. Finish the turn before stopping.")
        result, store = self.switch(fake, "beta-low")
        self.assertFalse(result["ok"])
        self.assertIn("client is connected", result["error"])
        self.assertEqual(fake.running, {"qwen4"})
        self.assertNotIn(("beta", "start"), fake.calls)
        self.assertNotIn(mock.call("beta-low"), store.call_args_list)

    def test_failed_start_reports_the_controllers_message(self):
        message = "Cyber requires approximately 52.1 GiB available for the configured 64K context; 40.0 GiB is currently available."
        fake = FakeControllers(start_error=message)
        result, store = self.switch(fake, "beta-low")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], message)
        self.assertEqual(fake.running, set())
        self.assertNotIn(mock.call("beta-low"), store.call_args_list)

    def test_unhealthy_target_is_not_restarted(self):
        fake = FakeControllers(running=["alpha"], healthy=False)
        result, _ = self.switch(fake, "alpha-low")
        self.assertFalse(result["ok"])
        self.assertNotIn(("alpha", "start"), fake.calls)
        self.assertNotIn(("alpha", "stop"), fake.calls)

    def test_unknown_profile(self):
        result, _ = self.switch(FakeControllers(), "beta-128k")
        self.assertFalse(result["ok"])

    def test_high_stop_then_low_starts_with_low_active(self):
        """Regression (inherited from DwarfStar): one model at a higher effort, Stop, select its LOW profile, Start."""
        fake = FakeControllers()
        lifecycle = service.Lifecycle()
        first, _ = self.switch(fake, "beta-high", lifecycle)
        self.assertTrue(first["ok"])
        self.assertEqual(self.saved["active"], "beta-high")
        stopped = self.stop(fake, lifecycle)
        self.assertTrue(stopped["ok"])
        self.assertEqual(fake.running, set())                 # old process gone
        self.assertIsNone(self.saved["active"])               # no stale reasoning state
        self.assertFalse(lifecycle.current["busy"])           # controller idle
        second, _ = self.switch(fake, "beta-low", lifecycle)
        self.assertTrue(second["ok"], second.get("error"))
        self.assertEqual(fake.running, {"beta"})
        self.assertEqual(self.saved["active"], "beta-low")
        self.assertEqual([c for c in fake.calls if c[1] == "start"], [("beta", "start"), ("beta", "start")])

    def test_a_start_reported_as_failed_keeps_a_healthy_model(self):
        fake = FakeControllers(start_error_but_up=True)
        result, store = self.switch(fake, "beta-low")
        self.assertTrue(result["ok"])
        self.assertEqual(fake.running, {"beta"})
        self.assertNotIn(("beta", "stop"), fake.calls)
        store.assert_called_with("beta-low")

    # ------------------------------------------------------------------ 0.2.1: transactional switching

    def test_the_destination_is_preflighted_before_the_running_model_is_stopped(self):
        fake = FakeControllers(running=["qwen4"])
        result, _ = self.switch(fake, "alpha-low")
        self.assertTrue(result["ok"], result.get("error"))
        self.assertLess(fake.calls.index(("alpha", "preflight")), fake.calls.index(("qwen4", "stop")))
        model, arguments = fake.preflights[0]
        self.assertEqual(model, "alpha")
        self.assertEqual(arguments[:2], ("--stopping", "qwen4"))          # its process and port are expected
        self.assertEqual(arguments[2], "--freeing-gib")                    # its planned memory counts as freed
        self.assertGreater(float(arguments[3]), 0)

    def test_every_preflight_failure_keeps_the_running_model_and_all_state(self):
        for error in ("Generated configuration differs from the catalog (runtime.json: missing). Nothing was started.",
                      "Model files are missing; nothing was started: target: /x",
                      "Model files are not verified yet. Run `dsq4 assets --model alpha`.",
                      "Splash engine, shaders or metadata adapter differ from the pinned build; reinstall Q4's pinned runtime.",
                      "Alpha requires approximately 99.0 GiB; 60.0 GiB would be available. Nothing was changed.",
                      "Local port 8031 (production DwarfStar) is occupied. No process was stopped."):
            with self.subTest(error=error[:40]):
                self.saved.clear()
                self.selection.reset_mock()
                self.active.reset_mock()
                fake = FakeControllers(running=["qwen4"], preflight_error=error)
                result, store = self.switch(fake, "alpha-low")
                self.assertFalse(result["ok"])
                self.assertTrue(result["error"].startswith(error))
                self.assertIn("is still running", result["error"])
                self.assertEqual(fake.running, {"qwen4"})                # the healthy model stays available
                self.assertNotIn(("qwen4", "stop"), fake.calls)
                self.assertNotIn(("alpha", "start"), fake.calls)
                store.assert_not_called()                                 # active profile untouched
                self.selection.assert_not_called()                        # selection untouched

    def test_a_regenerated_configuration_is_reported_and_the_switch_completes(self):
        fake = FakeControllers(running=["qwen4"], regenerated=["runtime.json"])
        result, _ = self.switch(fake, "alpha-low")
        self.assertTrue(result["ok"], result.get("error"))
        self.assertTrue(any("Regenerated" in s["text"] and "runtime.json" in s["text"] for s in result["steps"]))
        self.assertEqual(fake.running, {"alpha"})

    def test_a_start_failure_after_the_stop_restores_the_previous_model_once(self):
        fake = FakeControllers(running=["qwen4"], start_errors={"alpha": "startup exited 1"})
        with mock.patch.object(service, "active_profile", return_value="qwen4-high"):
            result, _ = self.switch(fake, "alpha-low")
        self.assertFalse(result["ok"])
        self.assertEqual(result["restored"], "qwen4-high")
        self.assertIn("startup exited 1", result["error"])
        self.assertIn("was restored", result["error"])
        self.assertEqual(fake.running, {"qwen4"})
        self.assertEqual(self.saved["active"], "qwen4-high")             # truthful: the restored profile
        self.assertEqual([c for c in fake.calls if c[1] == "start"], [("alpha", "start"), ("qwen4", "start")])
        self.selection.assert_not_called()

    def test_a_failed_restore_is_not_retried_and_leaves_truthful_metadata(self):
        fake = FakeControllers(running=["qwen4"], start_errors={"alpha": "startup exited 1", "qwen4": "port busy"})
        result, _ = self.switch(fake, "alpha-low")
        self.assertFalse(result["ok"])
        self.assertNotIn("restored", result)
        self.assertIn("no model is running", result["error"])
        self.assertEqual(fake.running, set())
        self.assertIsNone(self.saved["active"])
        self.assertEqual([c for c in fake.calls if c[1] == "start"], [("alpha", "start"), ("qwen4", "start")])  # one each, no loop

    def test_without_an_active_profile_the_previous_models_low_profile_is_restored(self):
        fake = FakeControllers(running=["qwen4"], start_errors={"alpha": "boom"})
        with mock.patch.object(service, "active_profile", return_value=None):
            result, _ = self.switch(fake, "alpha-low")
        self.assertEqual(result["restored"], "qwen4-low")

    def test_an_unhealthy_destination_is_stopped_and_the_previous_model_restored(self):
        fake = FakeControllers(running=["qwen4"], unhealthy_after_start=["alpha"])
        with mock.patch.object(service, "active_profile", return_value="qwen4-low"), mock.patch.object(service.time, "sleep"):
            result, _ = self.switch(fake, "alpha-low")
        self.assertFalse(result["ok"])
        self.assertEqual(result["restored"], "qwen4-low")
        self.assertEqual(fake.running, {"qwen4"})
        self.assertIn(("alpha", "stop"), fake.calls)

    def test_a_failed_start_from_idle_has_nothing_to_restore(self):
        fake = FakeControllers(start_errors={"alpha": "startup exited 1"})
        result, _ = self.switch(fake, "alpha-low")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "startup exited 1")
        self.assertEqual([c for c in fake.calls if c[1] == "start"], [("alpha", "start")])
        self.assertEqual(fake.preflights[0][1][:2], ("--stopping", ""))

    def test_a_destination_already_active_is_neither_preflighted_nor_restarted(self):
        fake = FakeControllers(running=["alpha"])
        result, store = self.switch(fake, "alpha-high")
        self.assertTrue(result["ok"])
        self.assertEqual(fake.preflights, [])
        self.assertNotIn(("alpha", "start"), fake.calls)
        store.assert_called_once_with("alpha-high")
        self.selection.assert_called_once_with("alpha-high")

    def test_selection_and_active_profile_change_only_after_readiness(self):
        fake = FakeControllers(running=["qwen4"])
        order = []
        self.selection.side_effect = lambda p: order.append(("selection", p, sorted(fake.running)))
        self.active.side_effect = lambda p: (self.saved.__setitem__("active", p), order.append(("active", p, sorted(fake.running))))
        result, _ = self.switch(fake, "alpha-low")
        self.assertTrue(result["ok"])
        self.assertEqual(order[-2:], [("selection", "alpha-low", ["alpha"]), ("active", "alpha-low", ["alpha"])])
        self.assertTrue(all(entry[1] is None for entry in order[:-2]))   # before readiness only "nothing active"

    def test_the_command_line_and_the_service_api_share_one_switch(self):
        """`dsq4 switch` and POST /api/switch both reach Lifecycle._switch; there is no second implementation."""
        import inspect

        reached = []
        with mock.patch.object(service.Lifecycle, "_switch", lambda self, p: reached.append(p) or {"ok": True}), \
             mock.patch("builtins.print"):
            self.assertEqual(service.main(["switch", "alpha-low"]), 0)
            service.Lifecycle().submit("switch", "beta-low", wait=True)
        self.assertEqual(reached, ["alpha-low", "beta-low"])
        handler = inspect.getsource(service)
        self.assertIn('service.lifecycle.submit("switch"', handler)
        self.assertEqual(handler.count("def _switch("), 1)

    def test_stop_waits_until_the_process_is_gone(self):
        fake = FakeControllers(running=["beta"])
        result = self.stop(fake)
        self.assertTrue(result["ok"])
        stop_index = fake.calls.index(("beta", "stop"))
        self.assertIn(("beta", "status"), fake.calls[stop_index + 1:])

    def test_one_job_at_a_time_and_identical_requests_join(self):
        import threading

        gate = threading.Event()
        fake = FakeControllers()
        original = fake.__call__

        def slow(model_id, *arguments, timeout=None):
            if arguments[0] == "start":
                gate.wait(5)
            return original(model_id, *arguments, timeout=timeout)

        lifecycle = service.Lifecycle()
        with mock.patch.object(service, "controller", slow):
            accepted = lifecycle.submit("switch", "beta-low", wait=False)
            self.assertTrue(accepted["accepted"])
            joined = lifecycle.submit("switch", "beta-low", wait=False)
            self.assertTrue(joined.get("joined"))
            refused = lifecycle.submit("switch", "qwen4-high", wait=False)
            self.assertFalse(refused["ok"])
            self.assertTrue(refused["busy"])
            self.assertEqual(refused["target"], "beta-low")
            gate.set()
            outcome = lifecycle.wait(accepted["job"])
        self.assertTrue(outcome["ok"])
        self.assertFalse(lifecycle.current["busy"])

    def test_controller_output_parsing_ignores_stray_lines(self):
        self.assertEqual(service.parse_controller_output('warning: something\n{"ok": true, "pid": 3}\n'), {"ok": True, "pid": 3})
        self.assertIsNone(service.parse_controller_output("Traceback ...\nError"))

    def test_an_active_profile_for_a_model_that_is_not_running_is_ignored(self):
        with mock.patch.object(service, "active_profile", return_value="alpha-high"):
            self.assertIsNone(service.consistent_active(["beta"]))
            self.assertEqual(service.consistent_active(["alpha"]), "alpha-high")

    def test_state_computed_across_a_lifecycle_step_is_not_cached(self):
        """A status poll that started before a stop must not be served after the stop as current state."""
        svc = service.Service.__new__(service.Service)
        svc.state_cache, svc.state_generation, svc.lifecycle = None, 0, service.Lifecycle()
        calls = []

        def stale_then_fresh(lifecycle, detail=False):
            calls.append(1)
            if len(calls) == 1:
                svc.invalidate()  # the stop finishes while this poll is still collecting status
                return {"running_models": ["qwen4"], "lifecycle": {"busy": False}}
            return {"running_models": [], "lifecycle": {"busy": False}}

        with mock.patch.object(service, "state_document", stale_then_fresh):
            self.assertEqual(svc.state()["running_models"], ["qwen4"])  # that poll's own answer
            self.assertEqual(svc.state()["running_models"], [])         # but it was not cached
        self.assertEqual(len(calls), 2)

    def test_stop_succeeds_when_a_status_poll_already_retired_the_ledger(self):
        """The real race: the window's status poll retires the ledger of the exited server while stop() is finishing."""
        import tempfile
        from pathlib import Path

        os.environ.setdefault("DSQ4_MODEL", "qwen4")
        from dsq4 import runtime_control

        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            row = {"pid": 4242, "birth": "b", "argv_sha256": "a", "command": str(runtime_control.SERVER) + " -u -P -m server.server"}
            (state / "server.json").write_text(json.dumps(row))
            alive = {"n": 2}

            def identity(pid):
                alive["n"] -= 1
                if alive["n"] <= 0:
                    (state / "server.json").unlink(missing_ok=True)  # the concurrent poll got there first
                    return None
                return dict(row)

            with mock.patch.object(runtime_control, "STATE", state), \
                 mock.patch.object(runtime_control, "identity", identity), \
                 mock.patch.object(runtime_control, "requests", return_value=[]), \
                 mock.patch.object(runtime_control, "run", return_value=mock.Mock(returncode=1, stdout="")), \
                 mock.patch.object(runtime_control, "occupied", return_value=False), \
                 mock.patch.object(runtime_control, "config", return_value={"port": 1}), \
                 mock.patch.object(runtime_control.os, "kill"), mock.patch.object(runtime_control, "emit"):
                result = runtime_control.stop()
            self.assertTrue(result["ok"])
            self.assertFalse((state / "server.json").exists())
            self.assertTrue((state / "last-stopped.json").exists())

    def test_fresh_state_selects_the_default(self):
        with mock.patch.object(service, "STATE_FILE", service.STATE_FILE.with_name("does-not-exist.json")):
            self.assertEqual(service.stored_selection(), "qwen4-low")  # the catalog default (M5)


if __name__ == "__main__":
    unittest.main()
