#!/usr/bin/env bash
# w20d-restore-verify.sh — independent post-window production verification on casper.
# Adapted from w19a-kl-window/bin/w19a-restore-verify.sh; two deliberate changes:
#   - stray-file suffix .w20d-new (this lane's swap suffix) instead of .w18d-new
#   - needle completion at max_tokens=256: W19-A found max_tokens=16 spent the whole
#     budget on reasoning_content and the needle check failed spuriously (REPORT §6).
# Byte-level pin comparisons happen ON the host; only OK/FAIL + short ids are printed.
set -u
PKG=/opt/loom/Inkling-2-Mini-fp8kv
DDIR=/etc/systemd/system/loom-serve-gfx12.service.d
PORT=8402
fails=0
chk() { # <label> <expected-sha> <file>
  local g
  g=$(sha256sum "$3" 2>/dev/null | cut -c1-64)
  if [ "$g" = "$2" ]; then echo "OK   $1 ${2:0:12}…"; else echo "FAIL $1 got=$g want=$2"; fails=$((fails+1)); fi
}
chk program/llm.loom    534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb $PKG/program/llm.loom
chk program/prepare.loom 3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54 $PKG/program/prepare.loom
chk program/control.loom ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633 $PKG/program/control.loom
chk program/service.loom a390abcfc00a5cd0a2969751194f79bf064f8174d1ed045e985006a2cfd8832b $PKG/program/service.loom
chk program/storage.loom 5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f $PKG/program/storage.loom
chk model.json          00c66e6404d2d52c8c2129be9322c1033777cf9a868d72c7dbc2e5afb0768607 $PKG/model.json
chk live-deck           7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e /home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
chk dropin-10-variant   7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302 $DDIR/10-variant.conf
chk dropin-20-stop      4aa498974491523557b84c12c82dd6ab6eacd6c771c2b08eb204ca8386d1514e $DDIR/20-stop-timeout.conf
# drop-in dir contents exactly the two production files (no 30-w20d-kl.conf left behind)
dd=$(ls "$DDIR" | tr '\n' ' ')
[ "$dd" = "10-variant.conf 20-stop-timeout.conf " ] && echo "OK   dropin-dir contents: $dd" || { echo "FAIL dropin-dir: $dd"; fails=$((fails+1)); }
# no stray .new anywhere in the package
stray=$(find $PKG -name '*.w20d-new' -o -name '*.new' 2>/dev/null | wc -l)
[ "$stray" = 0 ] && echo "OK   no stray .new files" || { echo "FAIL stray .new: $stray"; fails=$((fails+1)); }
# unit state
act=$(systemctl is-active loom-serve-gfx12)
[ "$act" = active ] && echo "OK   unit active" || { echo "FAIL unit: $act"; fails=$((fails+1)); }
echo "info ExecMainPID=$(systemctl show loom-serve-gfx12 -p ExecMainPID --value) NRestarts=$(systemctl show loom-serve-gfx12 -p NRestarts --value)"
echo "info qwen35: $(systemctl is-active loom-serve-qwen35)/$(systemctl is-enabled loom-serve-qwen35 2>/dev/null)"
echo "info page_faults_cum=$(sudo -n dmesg 2>/dev/null | grep -c '0000:64:00.0.*page fault')"
# model id + registration
m=$(curl -s --max-time 10 "http://127.0.0.1:$PORT/v1/models")
echo "$m" | grep -q '"id":"inkling-4x192k-agent"' && echo "OK   /v1/models = inkling-4x192k-agent" || { echo "FAIL /v1/models: $m"; fails=$((fails+1)); }
echo "$m" | grep -q '"registration":"ready"' && echo "OK   registration ready" || { echo "FAIL registration"; fails=$((fails+1)); }
# real completion (needle; 256 tokens so reasoning_content cannot spend the budget — W19-A §6)
comp=$(curl -s --max-time 120 -X POST "http://127.0.0.1:$PORT/v1/chat/completions" \
  -H "Content-Type: application/json" \
  -d '{"model":"inkling-4x192k-agent","messages":[{"role":"user","content":"What is 17 x 23? Answer with just the number."}],"max_tokens":256,"temperature":0}')
echo "$comp" | python3 -c '
import json,sys
d=json.load(sys.stdin)
t=d["choices"][0]["message"]["content"]
print("OK   completion tokens=%s finish=%s content=%r" % (d["usage"]["completion_tokens"], d["choices"][0]["finish_reason"], t[:80]))
sys.exit(0 if "391" in t else 1)
' || { echo "FAIL needle completion: $comp"; fails=$((fails+1)); }
echo "VERIFY_FAILS=$fails"
exit $(( fails > 0 ))
