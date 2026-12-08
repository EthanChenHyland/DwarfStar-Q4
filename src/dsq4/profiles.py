"""Agent-facing view of the current model's profiles.

Reads the generated ``acp/profiles.json`` of the current model's runtime root,
so the Python launcher and the TypeScript agent extensions see the same data.
"""
from __future__ import annotations

import json

from dsq4.paths import instance

BASE_AGENT_CONFIG = (
    "memory:\n  backend: off\nautolearn:\n  enabled: false\ntools:\n  async: false\n"
    "task:\n  maxConcurrency: 1\n  maxRecursionDepth: 1\n"
)


def registry() -> dict:
    return json.loads((instance() / "acp/profiles.json").read_text())


def profile(profile_id: str) -> dict:
    value = registry()["profiles"][profile_id]
    return {**value, "id": profile_id}


# OMP's per-turn history rewrites (compaction.supersedeReads, compaction.dropUseless), by policy. "default" keeps
# OMP's own; "stable" turns both off so earlier tool results are never rewritten between requests (M10).
HISTORY_POLICIES = {"default": {}, "stable": {"supersedeReads": False, "dropUseless": False}}


def agent_config(profile_id: str, history_policy: str | None = None) -> str:
    """Keep the agent's native defaults unless a profile explicitly overrides async compaction. The profile's history
    policy (catalog agent.history_policy, M10: stable) sets OMP's per-turn rewrite settings; history_policy, an opt-in
    validation aid (DSQ4_HISTORY_POLICY_TEST), may name the other one for an A/B."""
    overrides = profile(profile_id).get("omp_settings", {})
    if not isinstance(overrides, dict) or set(overrides) - {"compaction.asyncEnabled"}:
        raise ValueError("Unsupported profile OMP setting")
    if history_policy not in (None, *HISTORY_POLICIES):
        raise ValueError(f"Unsupported history policy {history_policy!r}")
    compaction = dict(HISTORY_POLICIES[history_policy or profile(profile_id).get("history_policy", "default")])
    if overrides:
        enabled = overrides["compaction.asyncEnabled"]
        if not isinstance(enabled, bool):
            raise ValueError("Async compaction must be boolean")
        compaction["asyncEnabled"] = enabled
    if not compaction:
        return BASE_AGENT_CONFIG
    return BASE_AGENT_CONFIG + "compaction:\n" + "".join(f"  {k}: {str(v).lower()}\n" for k, v in compaction.items())
