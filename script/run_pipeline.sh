#!/usr/bin/env bash
# Kept for compatibility: the pipelines now run with `lynx` (script/lynx.py, or `uv run lynx`).
#   script/run_pipeline.sh person          ==  lynx run person
#   script/run_pipeline.sh --all           ==  lynx run --all
#   script/run_pipeline.sh --list          ==  lynx list
# Configuration: script/config/lynx.yaml and script/config/datasets/*.yaml.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -n "${PIPELINE_PYTHON:-}" ]]; then read -r -a PY <<< "$PIPELINE_PYTHON"
elif command -v uv >/dev/null 2>&1; then PY=(uv run --project "$SCRIPT_DIR/.." python)
else PY=(python3); fi
if [[ "${1:-}" == "--list" ]]; then exec "${PY[@]}" "$SCRIPT_DIR/lynx.py" list; fi
exec "${PY[@]}" "$SCRIPT_DIR/lynx.py" run "$@"
