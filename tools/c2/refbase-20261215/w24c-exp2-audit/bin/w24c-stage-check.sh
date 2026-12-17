#!/usr/bin/env bash
# w24c-stage-check.sh — stage-check for the W24-C lane (audits W23-B; follows the W23-D precedent).
#
# Four things in one command, all read-only with respect to the audited lane:
#  1. re-run W23-B's own w23b-stage-check.sh with MIRROR pointed INTO this lane, so its full
#     source-pin verification (27 check_sha lines, the mirror build, the staged-driver sed and
#     two tool selftests) is executed here rather than transcribed;
#  2. overlay this lane's FIXED driver (RUN-SHEET-AUDIT D1/D3) on that mirror and run the fixed
#     driver's own --stage-check, which now also validates the PHASES -> function table;
#  3. two negative tests that must fail closed: a tampered staged file, and a driver whose
#     function names drift from PHASES (the D1 guard);
#  4. write records/w24c-stage-check-<date>.json (both driver shas, pin-literal parity, the
#     mirror's stage/PINS).
#
# Nothing in $W23B is written: MIRROR is an override, the receipt path is derived from MIRROR
# (so it lands in this lane), and the fixed driver is copied over the staged copy, never moved.
# Usage: bash w24c-stage-check.sh          (cwd-independent, absolute paths only)
set -eu
AUD="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
W23B=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w23b-exp2-logit
MIRROR="$AUD/work/stage-mirror-fixed"
say() { printf '%s\n' "$*"; }
[ -f "$AUD/bin/window_w23b.sh" ] || { echo "FAIL: $AUD/bin/window_w23b.sh missing"; exit 1; }
bash -n "$AUD/bin/window_w23b.sh" || { echo "FAIL: bash -n on the fixed driver"; exit 1; }

# ---- 1. W23-B's own stage-check, mirrored into this lane (full source-pin verification) ----
say "\$ MIRROR=$MIRROR timeout 300 bash $W23B/bin/w23b-stage-check.sh"
if ! MIRROR="$MIRROR" timeout 300 bash "$W23B/bin/w23b-stage-check.sh" \
       > "$AUD/work/stage-check-w23b-rerun.txt" 2>&1; then
  say "FAIL: W23-B's stage-check failed; last lines:"
  tail -20 "$AUD/work/stage-check-w23b-rerun.txt"
  exit 1
fi
tail -1 "$AUD/work/stage-check-w23b-rerun.txt"

# ---- 2. stage this lane's fixed driver over the mirror's staged copy, run its check --------
# The lane copy is a *source* copy: `PIN_MULTI=PLACEHOLDER_MULTI_SHA`, exactly as W23-B's
# source is. Staging means the same substitution W23-B's stage-check performs (placeholder ->
# the real w22b-kl-multi.py sha), so the artefact tested here differs from W23-B's staged
# driver only by the D1/D3 fixes.
MULTI_SHA=$(sha256sum "$W23B/bin/w22b-kl-multi.py" | cut -c1-64)
stage_fixed() {  # (re)stage the fixed driver into the mirror with PIN_MULTI substituted
  sed "s/PLACEHOLDER_MULTI_SHA/$MULTI_SHA/" "$AUD/bin/window_w23b.sh" > "$MIRROR/window_w23b.sh"
  chmod +x "$MIRROR/window_w23b.sh"
}
stage_fixed
say "\$ WORK=$MIRROR TS=drycheck bash $MIRROR/window_w23b.sh --stage-check   (fixed driver, PIN_MULTI substituted)"
WORK="$MIRROR" TS=drycheck bash "$MIRROR/window_w23b.sh" --stage-check

# ---- 3. negative tests ----------------------------------------------------------------------
neg() { # <label> <command...> -- must exit non-zero, and say why
  local label="$1" out rc; shift
  # `out=$(...)` on its own would abort under `set -e` on the very failure being captured, so
  # the status comes from an if-context. The reported line is the last one, which is where
  # both the pin failure and the D1 guard print their reason.
  if out=$(bash -c "$*" 2>&1); then rc=0; else rc=$?; fi
  if [ "$rc" -eq 0 ]; then say "FAIL  $label — expected non-zero, got 0"; say "$out"; exit 1
  else printf 'PASS  %s (rc=%s): %s\n' "$label" "$rc" "$(printf '%s' "$out" | tail -1)"; fi
}
# (a) tampered staged file -> verify_stage must name it and refuse; restore -> rc 0
cp "$MIRROR/stage/kl_probe.py" "$AUD/work/kl_probe.py.bak"
printf 'x\n' >> "$MIRROR/stage/kl_probe.py"
neg "tampered stage/kl_probe.py refused by --stage-check" \
    "WORK=$MIRROR TS=drycheck bash $MIRROR/window_w23b.sh --stage-check"
cp "$AUD/work/kl_probe.py.bak" "$MIRROR/stage/kl_probe.py"
if WORK="$MIRROR" TS=drycheck bash "$MIRROR/window_w23b.sh" --stage-check > /dev/null; then
  say "PASS  restore after tamper: --stage-check back to rc 0"
else
  say "FAIL  restore after tamper: --stage-check still failing"; exit 1
fi
# (b) the D1 guard: PHASES names arm-b, this variant defines arm_b -> must fail closed
sed 's/^arm-b() {/arm_b() {/' "$AUD/bin/window_w23b.sh" | sed "s/PLACEHOLDER_MULTI_SHA/$MULTI_SHA/" > "$MIRROR/window_w23b.sh"
neg "PHASES/function-name drift refused (D1 guard)" \
    "WORK=$MIRROR TS=drycheck bash $MIRROR/window_w23b.sh --stage-check"
stage_fixed                                                   # put the fixed driver back

# ---- 4. receipt -----------------------------------------------------------------------------
python3 - "$AUD" "$MIRROR" "$W23B" <<'PYEOF'
import datetime, hashlib, json, os, re, sys
aud, mirror, w23b = sys.argv[1:4]
now = datetime.datetime.now(datetime.timezone.utc)


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for c in iter(lambda: fh.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


w23b_src = open(f"{w23b}/bin/window_w23b.sh").read()
fixed_src = open(f"{aud}/bin/window_w23b.sh").read()
w23b_hex, fixed_hex = set(re.findall(r"[0-9a-f]{64}", w23b_src)), set(re.findall(r"[0-9a-f]{64}", fixed_src))
w23b_pins = {}
for line in open(f"{w23b}/PINS"):
    line = line.strip()
    if line and not line.startswith("#"):
        h, rest = line.split(None, 1)
        w23b_pins[rest.split()[0]] = h
out = {
    "lane": "w24c-exp2-audit",
    "utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    "audits": "w23b-exp2-logit",
    "verdict": "STAGE-CHECK PASS",
    "mirror_fixed": mirror,
    "fixed_driver_sha256": sha(f"{aud}/bin/window_w23b.sh"),
    "fixed_staged_driver_sha256": sha(os.path.join(mirror, "window_w23b.sh")),
    "multi_sha_substituted": re.search(r"^PIN_MULTI=([0-9a-f]{64})",
                                       open(os.path.join(mirror, "window_w23b.sh")).read(),
                                       re.M).group(1),
    "source_driver_sha256_w23b": sha(f"{w23b}/bin/window_w23b.sh"),
    # the fix must be pin-neutral: the same set of 64-hex literals, no more and no fewer
    "pin_literals_identical": fixed_hex == w23b_hex,
    "pin_literals_w23b_driver": len(w23b_hex),
    "pin_literals_fixed_driver": len(fixed_hex),
    "pin_literals_only_in_fixed": sorted(fixed_hex - w23b_hex),
    "pin_literals_only_in_w23b": sorted(w23b_hex - fixed_hex),
    "w23b_pins_labels": len(w23b_pins),
    "mirror_stage_pins": dict(l.split(None, 1)[::-1]
                              for l in open(os.path.join(mirror, "stage", "PINS")).read().splitlines()),
}
path = os.path.join(aud, f"records/w24c-stage-check-{now.strftime('%Y%m%d')}.json")
json.dump(out, open(path, "w"), indent=1)
print("receipt:", path)
print("pin_literals_identical:", out["pin_literals_identical"],
      f"({out['pin_literals_w23b_driver']} literals in both drivers)")
PYEOF

say "W24-C STAGE-CHECK PASS: fixed driver staged at $MIRROR"
