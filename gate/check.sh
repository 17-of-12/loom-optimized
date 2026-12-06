#!/bin/bash
# The publication gate for this repository's benchmark record.
#
#   1. derive --check : the committed registries and the rendered document still match the
#                       records (a record edit without a regenerate is a failure);
#   2. research_gate  : every number in the rendered document is a registered measurement or a
#                       declared exemption with a reason, and every claim is still present.
#
# Both directions matter. (1) catches a record change that the document has not followed; (2)
# catches a number in the document that no record produces. On 2026-12-06 a ratio was published
# three times too large and a claim was withdrawn within hours; neither was visible to
# scripts/doc-staleness-check.sh, which checks paths and hashes, not arithmetic.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(dirname "$here")
RESEARCH_GATE_DIR="${RESEARCH_GATE_DIR:-$root/../research-gate}"

cd "$root"
python3 gate/derive.py --check
PYTHONPATH="$RESEARCH_GATE_DIR${PYTHONPATH:+:$PYTHONPATH}" python3 -m research_gate.cli check .
