#!/usr/bin/env bash
# tests/run.sh — the single entry point for this campaign's tests.
#
#   tests/run.sh                      python tests (offline) + the simulated abort test
#   LOOM_TEST_LIVE=1 tests/run.sh     also exercise the live card: the pre-registered base
#                                     sha, a real completion, and a live abort/restore cycle
#
# Both modes must exit 0 before any result from this campaign is published (AGENTS: zero
# tolerance for failing tests).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
rc=0

echo "== python tests (tests/test_*.py) =="
python3 -m unittest discover -s tests -p 'test_*.py' 2>&1 | grep -v ResourceWarning
py=$?

echo
echo "== abort test (tests/test_abort_trap.sh) =="
bash tests/test_abort_trap.sh
ab=$?

echo
echo "python: exit $py   abort: exit $ab"
[[ $py -ne 0 || $ab -ne 0 ]] && rc=1
exit $rc
