#!/bin/bash
set -u
cd "$(dirname "$0")"
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
for r in llm_prep_q8_0_q4_0 llm_advance llm_verify llm_dflash_warm llm_dflash_propose; do
  [ -s "roots.$r.log" ] && grep -q '^ok' "roots.$r.log" && { echo "skip $r"; continue; }
  if timeout 900 "$LC" patched.llm --target=amdgpu:gfx1151 --format=amdgpu-hsaco \
       --root="@$r" --output="roots.$r.hsaco" \
       --compile-report=details --compile-report-output="roots.$r.report.json" \
       >"roots.$r.log" 2>&1; then
    echo "ok $r $(stat -c%s roots.$r.hsaco)" | tee "roots.$r.log"
  else
    echo "FAIL $r $(tail -2 roots.$r.log | tr '\n' ' ')" | tee "roots.$r.log"
  fi
done
echo ROOTSDONE > roots.done
