"""Memory admission: a model is judged by its own plan against what is available."""
import os
import unittest
from unittest import mock

os.environ.setdefault("DSQ4_MODEL", "qwen4")
from dsq4 import runtime_control  # noqa: E402


class AdmissionTests(unittest.TestCase):
    def admit(self, model_id, available):
        with mock.patch.object(runtime_control, "MODEL", model_id), \
             mock.patch.object(runtime_control, "available_memory_gib", return_value=available):
            return runtime_control.admit_memory()

    def test_requirement_is_the_models_own_plan_plus_reserve(self):
        need = runtime_control.memory_requirement("qwen4")["required_gib"]
        self.assertGreater(need, 20.0)
        self.assertLess(need, 51.84)

    def test_admitted_when_its_own_plan_fits(self):
        self.assertTrue(self.admit("qwen4", 58.0)["ok"])

    def test_refusal_names_the_model_the_numbers_and_what_to_do(self):
        with self.assertRaises(RuntimeError) as caught:
            self.admit("qwen4", 12.0)
        message = str(caught.exception)
        self.assertIn("Qwen4", message)
        required = runtime_control.memory_requirement("qwen4")["required_gib"]
        self.assertIn(f"{required:.1f} GiB", message)
        self.assertIn("12.0 GiB", message)
        self.assertIn("Nothing was started", message)


if __name__ == "__main__":
    unittest.main()
