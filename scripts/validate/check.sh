#!/bin/sh
# Cheap local validation: no model is loaded. Run from anywhere. Tests run against temporary roots only.
set -e
here="$(cd "$(dirname "$0")/../.." && pwd -P)"
cd "$here"
for name in $(env | sed -n 's/^\(DWARFSTAR_[A-Za-z0-9_]*\)=.*/\1/p'); do unset "$name"; done
python="${DSQ4_PYTHON:-$(command -v python3.12 || command -v python3)}"
scratch="$(mktemp -d)"; trap 'rm -rf "$scratch"' EXIT
mkdir -p "$scratch/assets" "$scratch/data" "$scratch/cache" "$scratch/logs"
export PYTHONPATH="$here/src" PYTHONDONTWRITEBYTECODE=1
export DSQ4_ASSETS="$scratch/assets" DSQ4_DATA="$scratch/data" DSQ4_CACHE="$scratch/cache" DSQ4_LOGS="$scratch/logs"
echo "== unit and isolation tests"
"$python" -B -m unittest discover -s tests -t . -q
echo "== python syntax"
"$python" -B - <<'PY'
import ast, pathlib
files = [p for root in ("src", "agent-tools", "scripts", "tests", "app") for p in pathlib.Path(root).rglob("*.py") if "node_modules" not in p.parts]
for path in files:
    ast.parse(path.read_text(), str(path))
print(len(files), "files parse")
PY
if command -v uvx >/dev/null 2>&1; then echo "== lint"; uvx --offline --quiet ruff check .; fi  # cached ruff only: validation never downloads
echo "== catalog and generated configuration"
bin/dsq4 models >/dev/null && echo "catalog valid"
bin/dsq4 generate >/dev/null   # into the scratch roots only
"$python" -B -c "
from dsq4 import catalog, instance
for model in catalog.models():
    problems = instance.check(model)
    print(model, 'generated configuration matches' if not problems else problems)
    assert not problems
"
echo "== repository hygiene (large files, weights, secrets, home paths, chats)"
out="$("$python" -B scripts/validate/repo_hygiene.py)" || { echo "$out"; exit 1; }; echo "$out" | tail -1
echo "== documentation links"
out="$("$python" -B scripts/validate/doc_links.py)" || { echo "$out"; exit 1; }; echo "$out" | tail -1
echo "== JavaScript and TypeScript syntax"
for file in agent-tools/bin/*.mjs agent-tools/lib/*.mjs app/workstation/web/*.js; do node --check "$file"; done
if [ -x "$HOME/.bun/bin/bun" ]; then
  out="$(mktemp -d)"
  for file in acp/*.ts agent-tools/extension.ts; do "$HOME/.bun/bin/bun" build --no-bundle "$file" --outdir "$out" >/dev/null; done
  rm -rf "$out"; echo "typescript transpiles"
fi
echo "ALL CHECKS PASSED"
