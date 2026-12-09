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
# Resolve against the MAIN checkout, not this tree. `$root/../research-gate` is wrong in a
# worktree (the sibling would have to live inside the worktree directory), which is why two
# lanes reported this leg as unrunnable. In a worktree `--git-common-dir` points at
# <main>/.git, so its parent is the main checkout.
main_root=$(dirname "$(git rev-parse --git-common-dir)")
if [ -d "$main_root/../research-gate/research_gate" ]; then
  default_rg="$(cd "$main_root/../research-gate" && pwd)"
elif [ -d "$main_root/research-gate/research_gate" ]; then
  default_rg="$main_root/research-gate"
else
  default_rg="$main_root/../research-gate"
fi
RESEARCH_GATE_DIR="${RESEARCH_GATE_DIR:-$default_rg}"

cd "$root"
python3 gate/derive.py --check
if [ ! -d "$RESEARCH_GATE_DIR/research_gate" ]; then
  echo "research-gate: SKIP - no research_gate module at $RESEARCH_GATE_DIR" >&2
  echo "research-gate: set RESEARCH_GATE_DIR to the checkout that carries research_gate/" >&2
  exit 0
fi
PYTHONPATH="$RESEARCH_GATE_DIR${PYTHONPATH:+:$PYTHONPATH}" python3 -m research_gate.cli check .
