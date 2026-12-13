#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_ROOT"

echo "Advisory only: inspect life-index eval --judge keyword evidence with the Host Agent."

# tests/eval/test_golden_rejection.py is opt-in: it skips unless the private
# eval run is explicitly requested, and this script is the documented way to
# request it. Preserve the caller's data directory for read-only eval lookup
# before pytest's conftest.py redirects LIFE_INDEX_DATA_DIR to a temp sandbox.
export LIFE_INDEX_RUN_PRIVATE_EVAL=1
if [ -z "${LIFE_INDEX_EVAL_DATA_DIR:-}" ] && [ -n "${LIFE_INDEX_DATA_DIR:-}" ]; then
  export LIFE_INDEX_EVAL_DATA_DIR="${LIFE_INDEX_DATA_DIR}/.eval"
fi

python -m pytest \
  tests/unit/test_eval_advisory.py \
  tests/unit/test_eval_runner.py \
  tests/eval/test_broad_eval_soft_gate.py \
  tests/eval/test_golden_rejection.py \
  -v --timeout=120
