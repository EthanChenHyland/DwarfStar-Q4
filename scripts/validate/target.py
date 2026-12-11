"""Which catalog model a live validation script talks to (M17: Q4 has more than one).

Set DSQ4_VALIDATE_MODEL to a catalog id (config/models/<id>.json); qwen4 by default, so every earlier milestone's
command line still measures what it measured. The port and served model name come from the catalog, never typed.
"""
import json
import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ID = os.environ.get("DSQ4_VALIDATE_MODEL", "qwen4")
_MODEL = json.loads((REPO / "config/models" / f"{ID}.json").read_text())
PORT = int(_MODEL["port"])
MODEL = _MODEL["served_model_id"]
BASE = f"http://127.0.0.1:{PORT}"
LOGS = Path.home() / "Library/Logs/DwarfStar-Q4" / ID
