"""A synthetic three-model catalog for tests of generic multi-model code (the lifecycle state machine).

DwarfStar Q4 ships two models (qwen4 and, since M17, qwen4-abliterated on 8131). The switching logic it inherited is model-agnostic, so its tests run against
this catalog: the real Q4 catalog plus two made-up models, "alpha" and "beta", on Q4-range ports. They are never
written to config/ and never shipped.
"""
import copy

from dsq4 import catalog


def build() -> dict:
    real = catalog.load()
    synthetic = copy.deepcopy(real)
    base = real["models"]["qwen4"]
    for order, (model_id, name, port, efforts) in enumerate(
            (("alpha", "Alpha", 8132, ["low", "high"]), ("beta", "Beta", 8133, ["off", "low", "high", "xhigh"])), start=2):
        model = copy.deepcopy(base)
        model.update(id=model_id, display_name=name, short_name=name, port=port, order=order, default=False,
                     served_model_id=model_id, reasoning_efforts=efforts)
        synthetic["models"][model_id] = model
    profiles = synthetic["profile_file"]["profiles"]
    for model_id in ("alpha", "beta"):
        for effort in synthetic["models"][model_id]["reasoning_efforts"]:
            profiles.append({"id": f"{model_id}-{effort}", "model": model_id, "reasoning_effort": effort})
    catalog._validate(synthetic)
    return synthetic
