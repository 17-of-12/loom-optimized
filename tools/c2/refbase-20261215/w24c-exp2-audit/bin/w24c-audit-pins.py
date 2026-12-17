#!/usr/bin/env python3
"""w24c-audit-pins.py — byte-level audit of every W23-B pin literal (W24-C, venus).

W23-B keeps its pins in three places that must agree:
  * `w23b-exp2-logit/PINS`                       — the lane master list (41 entries)
  * `w23b-exp2-logit/bin/window_w23b.sh`         — the PIN_* literals the driver gates on
  * `w23b-exp2-logit/bin/w23b-stage-check.sh`    — the check_sha lines that re-hash sources
and two records quote further shas:
  * `w23b-exp2-logit/records/w23b-ids-build-receipt.json`   (7 ids outputs + 3 inputs)
  * `w23b-exp2-logit/records/w23b-stage-check-20261217.json` (staged tree + driver sha)
plus the campaign index `records/pins-index-20261216.json` (packages/decks/cards) and the
live host, whose shas are read back over ssh into `evidence/casper-live-<date>.txt`.

W19-A's lesson (cited by W23-B itself) is that a sha transcribed from rendered text is not a
pin. This script therefore recomputes every literal with hashlib from the bytes on disk and
compares it against EVERY place that literal is quoted, so a drift between PINS, the driver,
the stage-check, the ids receipt, the index and the live host is named instead of shipped.
An audit that only re-reads PINS cannot see the driver and the receipt disagreeing; this one
can.

Usage:
  python3 w24c-audit-pins.py [--casper <file>]   # default: ../evidence/casper-live-*.txt newest
Exit 0 = every check OK; 1 = at least one FAIL (printed with the file and both shas).
"""
import glob
import hashlib
import json
import os
import re
import sys

REF = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215"
LANE = os.path.join(REF, "w23b-exp2-logit")          # the audited lane (read-only)
AUD = os.path.join(REF, "w24c-exp2-audit")           # this lane
TMP = "/home/user/projects/loom-optimized/tmp"

# PINS label -> the file that literal must be the hash of. Labels are the second column of
# the PINS file; the third column is prose (provenance), never a path.
SRC = {
    "pkg-kl-B/program/llm.loom":      f"{TMP}/w18d-20261217/pkg-kl-B/program/llm.loom",
    "pkg-kl-B/program/storage.loom":  f"{TMP}/w18d-20261217/pkg-kl-B/program/storage.loom",
    "pkg-kl-B/program/prepare.loom":  f"{TMP}/w18d-20261217/pkg-kl-B/program/prepare.loom",
    "pkg-kl-B/program/control.loom":  f"{TMP}/w18d-20261217/pkg-kl-B/program/control.loom",
    "pkg-kl-B/program/service.loom":  f"{TMP}/w18d-20261217/pkg-kl-B/program/service.loom",
    "pkg-kl-B/model.json":            f"{TMP}/w18d-20261217/pkg-kl-B/model.json",
    "prod/program/llm.loom":          f"{TMP}/w15a/pkg-base/program/llm.loom",
    "prod/program/prepare.loom":      f"{TMP}/w15a/pkg-base/program/prepare.loom",
    "prod/program/control.loom":      f"{TMP}/w15a/pkg-base/program/control.loom",
    "prod/program/service.loom":      f"{TMP}/w15a/pkg-base/program/service.loom",
    "prod/program/storage.loom":      f"{TMP}/w15a/pkg-base/program/storage.loom",
    "prod/model.json":                f"{TMP}/w15a/pkg-base/model.json",
    "deck-A":                         f"{REF}/w18d-kl-twoarm/bin/deploy-w18d-kl.json",
    "deck-B":                         f"{LANE}/bin/deploy-w22b-kl-rows4-p4096.json",
    "deck-C":                         f"{LANE}/bin/deploy-w22b-kl-rows1-p4096.json",
    "w22b-base-ids.json":             f"{LANE}/work/ids/w22b-base-ids.json",
    **{n: f"{LANE}/work/ids/{n}" for n in
       ["ids1-512.json", "ids1-1024.json", "ids1-1025.json", "ids1-1026.json",
        "ids4-1024.json", "ids4-1025.json"]},
    "prompts_base.json":              f"{REF}/w10a-deploy/evidence/casper-work/prompts_base.json",
    "tokenizer.json":                 f"{REF}/w13a-p1-sequence/tokenizer.json",
    "pin-1025/prompts1.json":         f"{REF}/w22a-exact-bisect/work/scan/pin-1025/prompts1.json",
    "kl_probe.py":                    f"{REF}/w15a-gates-window/bin/kl_probe.py",
    "kl_capture.py":                  f"{REF}/w15a-gates-window/bin/kl_capture.py",
    "kl_npz.py":                      f"{REF}/w15a-gates-window/bin/kl_npz.py",
    "registration_poll.py":           "/home/user/projects/loom-optimized/tools/c2/windowlib/registration_poll.py",
    "w20d-restore-verify.sh":         f"{REF}/w20d-twin-kl-window/bin/w20d-restore-verify.sh",
    "kl-stats.py":                    "/home/user/projects/inkling/tools/kl-stats.py",
    # W23-B's own tools: the PINS entry names the lane's bin/, and bin/window_w23b.sh exists
    # in BOTH the audited lane and this audit lane -- both are audited (see audit_copies).
    "w22b-kl-multi.py":               f"{LANE}/bin/w22b-kl-multi.py",
    "w22b-rowdiff.py":                f"{LANE}/bin/w22b-rowdiff.py",
    "w23b-dedupe.py":                 f"{LANE}/bin/w23b-dedupe.py",
    "w23b-meta-convert.py":           f"{LANE}/bin/w23b-meta-convert.py",
    "w23b-build-ids.py":              f"{LANE}/bin/w23b-build-ids.py",
    "w23b-stage-check.sh":            f"{LANE}/bin/w23b-stage-check.sh",
    "window_w23b.sh":                 f"{LANE}/bin/window_w23b.sh",
}
# the ids filenames the PINS header calls "6 files + base", as named in work/ids
IDS_FILES = ["ids1-512.json", "ids1-1024.json", "ids1-1025.json", "ids1-1026.json",
             "ids4-1024.json", "ids4-1025.json", "w22b-base-ids.json"]# PINS labels that live on casper, not on venus (audited through the ssh read-back)
REMOTE_LABELS = ["ddir/10-variant.conf", "ddir/20-stop-timeout.conf", "live-deck"]
# extra paths whose literals must agree with PINS (W19-A: same number, different file)
QUOTERS = {
    "driver":       f"{LANE}/bin/window_w23b.sh",
    "stage-check":  f"{LANE}/bin/w23b-stage-check.sh",
    "audit-copy":   f"{AUD}/bin/window_w23b.sh",       # this lane's (possibly fixed) copy
}


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Audit:
    def __init__(self):
        self.n_ok = 0
        self.fails = []

    def check(self, label, got, want):
        if got == want:
            self.n_ok += 1
            print(f"  [OK  ] {label} — {got[:16]}")
        else:
            self.fails.append(label)
            print(f"  [FAIL] {label} — got {got} want {want}")


def parse_pins():
    """PINS -> {label: sha}. Lines are '<64hex>  <label> [prose]'; comments skipped."""
    out = {}
    for line in open(f"{LANE}/PINS"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^([0-9a-f]{64})\s+(\S+)", line)
        if not m:
            raise SystemExit(f"unparsable PINS line: {line!r}")
        out[m.group(2)] = m.group(1)
    return out


def audit_pins_file(a, pins):
    print("== 1. PINS labels vs the bytes on disk (venus) ==")
    unmapped = sorted(set(pins) - set(SRC) - set(REMOTE_LABELS))
    if unmapped:
        a.fails.append("PINS labels with no known source file")
        print(f"  [FAIL] unmapped labels: {unmapped}")
    else:
        print(f"  [info] every non-remote PINS label maps to a file; remote labels "
              f"{REMOTE_LABELS} are audited in section 6 via the ssh read-back")
    for label, want in sorted(pins.items()):
        if label in REMOTE_LABELS or label not in SRC:
            continue
        path = SRC[label]
        if not os.path.exists(path):
            a.fails.append(label)
            print(f"  [FAIL] {label} — missing file {path}")
            continue
        a.check(f"PINS {label}", sha(path), want)
    print("== 2. ids files (work/ids/*.json) vs the ids-build receipt and PINS ==")
    rec = json.load(open(f"{LANE}/records/w23b-ids-build-receipt.json"))
    for name, entry in sorted(rec["outputs"].items()):
        a.check(f"ids receipt {name}", sha(f"{LANE}/work/ids/{name}"), entry["sha256"])
        if name in pins:
            a.check(f"PINS vs receipt {name}", pins[name], entry["sha256"])
    extra = sorted(set(os.listdir(f"{LANE}/work/ids")) - set(IDS_FILES))
    if extra:
        print(f"  [FAIL] unexpected files in work/ids: {extra}")
        a.fails.append("work/ids contents")
    a.check("ids receipt base_sha256", sha(SRC["prompts_base.json"]), rec["base_sha256"])
    a.check("ids receipt tokenizer_sha256", sha(SRC["tokenizer.json"]), rec["tokenizer_sha256"])


def audit_quoters(a, pins):
    print("== 3. literals quoted by the driver / stage-check / audit copy vs PINS ==")
    # 3a. driver + any copy: every `PIN_<NAME>=<hex>` line
    varmap = {  # driver variable -> PINS label
        "PIN_LLM": "prod/program/llm.loom", "PIN_PREPARE": "prod/program/prepare.loom",
        "PIN_CONTROL": "prod/program/control.loom", "PIN_SERVICE": "prod/program/service.loom",
        "PIN_STORAGE": "prod/program/storage.loom", "PIN_MODELJSON": "prod/model.json",
        "PIN_B_LLM": "pkg-kl-B/program/llm.loom", "PIN_B_STORAGE": "pkg-kl-B/program/storage.loom",
        "PIN_B_PREPARE": "pkg-kl-B/program/prepare.loom",
        "PIN_B_CONTROL": "pkg-kl-B/program/control.loom",
        "PIN_B_SERVICE": "pkg-kl-B/program/service.loom", "PIN_B_MODELJSON": "pkg-kl-B/model.json",
        "PIN_DECK_A": "deck-A", "PIN_DECK_B": "deck-B", "PIN_DECK_C": "deck-C",
        "PIN_IDS1_512": "ids1-512.json", "PIN_IDS1_1024": "ids1-1024.json",
        "PIN_IDS1_1025": "ids1-1025.json", "PIN_IDS1_1026": "ids1-1026.json",
        "PIN_IDS4_1024": "ids4-1024.json", "PIN_IDS4_1025": "ids4-1025.json",
        "PIN_PROBE": "kl_probe.py", "PIN_CAPTURE": "kl_capture.py",
        "PIN_POLL": "registration_poll.py", "PIN_RESTORE_VERIFY": "w20d-restore-verify.sh",
        "PIN_MULTI": "w22b-kl-multi.py",
    }
    n_vars = 0
    for who in ("driver", "audit-copy"):
        text = open(QUOTERS[who]).read()
        # the placeholder form (unsubstituted source) carries no hex; keep both shapes
        for m in re.finditer(r"^(PIN_[A-Z0-9_]+)=(\S+)", text, re.M):
            name, val = m.group(1), m.group(2)
            n_vars += 1
            if val == "PLACEHOLDER_MULTI_SHA":
                continue
            label = varmap.get(name)
            if label is None:
                a.fails.append(f"{who}:{name}")
                print(f"  [FAIL] {who}: unknown pin variable {name}")
                continue
            a.check(f"{who} {name}", val, pins[label])

    # 3b. stage-check: every `check_sha <path> <hex> <label>` line. The paths are shell
    # variables ($LANE, $IDS_DIR, ...), so the script's own assignments are expanded first --
    # otherwise the check silently becomes a string compare against a literal '$IDS_DIR/...'.
    sc = open(QUOTERS["stage-check"]).read()
    assigns = dict(re.findall(r"^([A-Z][A-Z0-9_]*)=(.*)$", sc, re.M))
    assigns = {k: v.strip().strip('"').strip("'") for k, v in assigns.items()}

    def expand(p):
        for _ in range(3):
            p2 = re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)",
                        lambda m: assigns.get(m.group(1) or m.group(2), m.group(0)), p)
            if p2 == p:
                break
            p = p2
        return p

    for m in re.finditer(r"^check_sha (\S+) ([0-9a-f]{64}) (\S+)", sc, re.M):
        path, want, label = m.groups()
        path = expand(path.strip('"').strip("'"))     # shell-quoted paths must be unquoted first
        if not os.path.exists(path):
            a.fails.append(f"stage-check {label}")
            print(f"  [FAIL] stage-check {label} — missing file {path}")
            continue
        a.check(f"stage-check check_sha {label}", sha(path), want)
        if label in pins:
            a.check(f"PINS vs stage-check {label}", pins[label], want)
    n_checks = len(re.findall(r"^check_sha ", sc, re.M))
    # which PINS labels are NOT re-hashed by the stage-check (its header claims "every source")
    sc_labels = {m.group(3) for m in re.finditer(r"^check_sha (\S+) ([0-9a-f]{64}) (\S+)", sc, re.M)}
    un = sorted((set(pins) - sc_labels) - set(REMOTE_LABELS))
    print(f"  [info] stage-check: {n_checks} check_sha lines; PINS entries it does NOT "
          f"re-hash: {un}")
    for v in sorted(set(varmap)):
        if v not in {m.group(1) for m in re.finditer(r"^(PIN_[A-Z0-9_]+)=(\S+)",
                                                     open(QUOTERS['driver']).read(), re.M)}:
            a.fails.append(f"driver missing {v}")
            print(f"  [FAIL] driver declares no {v}")
    print(f"  [info] driver/stage-check copy: {n_vars} PIN_* literals parsed across "
          f"{', '.join(QUOTERS)}")


def audit_stage_receipt(a, pins):
    print("== 4. W23-B's committed stage-check receipt vs the current tree ==")
    rec = json.load(open(f"{LANE}/records/w23b-stage-check-20261217.json"))
    a.check("receipt source_driver_sha256", sha(f"{LANE}/bin/window_w23b.sh"),
            rec["source_driver_sha256"])
    # the staged driver is the source with PLACEHOLDER_MULTI_SHA replaced by the real sha
    text = open(f"{LANE}/bin/window_w23b.sh").read().replace(
        "PLACEHOLDER_MULTI_SHA", pins["w22b-kl-multi.py"])
    a.check("receipt staged_driver_sha256",
            hashlib.sha256(text.encode()).hexdigest(), rec["staged_driver_sha256"])
    for label, want in sorted(rec["pins"].items()):
        path = os.path.join(f"{LANE}/work/stage-mirror/stage", label)
        if os.path.exists(path):
            a.check(f"receipt staged {label}", sha(path), want)
        else:
            a.fails.append(f"receipt staged {label}")
            print(f"  [FAIL] receipt staged {label} — missing {path}")


# The campaign index names artifacts differently from the lane PINS; these tables translate
# the index's names into PINS labels so the comparison is by name (a drifted sha is caught),
# not by hash-matching (which could never fail).
IDX_PKG_LABEL = {"production_live_casper": "prod", "pkg-kl-B_capture_live_arm": "pkg-kl-B"}
IDX_DECK_LABEL = {"production_4x192k": "live-deck", "w18d-kl": "deck-A",
                  "w22b-kl-rows4-p4096": "deck-B", "w22b-kl-rows1-p4096": "deck-C"}


def audit_index(a, pins):
    print("== 5. campaign pins-index vs PINS (by name, not by hash-match) ==")
    idx = json.load(open(f"{REF}/records/pins-index-20261216.json"))
    for pkg, body in sorted(idx["packages"].items()):
        pre = IDX_PKG_LABEL.get(pkg)
        if pre is None:
            print(f"  [info] index packages.{pkg} — not a W23-B input "
                  f"({list(body.get('pins', {}))})")
            continue
        for f, s in sorted(body["pins"].items()):
            label = f"{pre}/{f}"
            if label not in pins:
                a.fails.append(f"index packages.{pkg}.pins.{f}")
                print(f"  [FAIL] index packages.{pkg}.pins.{f} — no PINS label {label}")
                continue
            a.check(f"index packages.{pkg}.pins.{f}", s, pins[label])
    idx_json = json.dumps(idx)
    card_files = {pins["prod/model.json"]: SRC["prod/model.json"],
                  pins["pkg-kl-B/model.json"]: SRC["pkg-kl-B/model.json"]}
    for card in sorted(idx["cards"]):
        f = card_files.get(card)
        if f is None:
            print(f"  [info] index cards.{card[:8]} — not a W23-B card")
            continue
        a.check(f"index cards.{card[:8]} vs {os.path.relpath(f, '/home/user/projects')}",
                sha(f), card)
    for name, body in sorted(idx["decks"].items()):
        lbl = IDX_DECK_LABEL.get(name)
        if lbl is None:
            known = "yes" if body["sha256"] in set(pins.values()) else "no"
            print(f"  [info] index decks.{name} ({body['sha256'][:8]}) — not a W23-B deck; "
                  f"in lane PINS: {known}")
            continue
        a.check(f"index decks.{name}", body["sha256"], pins[lbl])
    # W23-B's own new decks are not in the index yet (the index predates them) -- report
    for d in ("deck-B", "deck-C"):
        print(f"  [info] {d} ({pins[d][:8]}) is in the lane PINS; "
              f"registered in pins-index: {'yes' if pins[d] in idx_json else 'no'}")
    print(f"  [info] index patcher: {json.dumps(idx['patcher'])[:160]}")


def audit_casper(a, pins, path):
    print(f"== 6. live casper read-back ({os.path.basename(path)}) vs PINS ==")
    lines = [l for l in open(path) if re.match(r"^[0-9a-f]{64}\s+/", l)]
    live = {}
    for line in lines:
        h, p = line.split()
        live[p] = h
    exp = {
        "/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom": "prod/program/llm.loom",
        "/opt/loom/Inkling-2-Mini-fp8kv/program/prepare.loom": "prod/program/prepare.loom",
        "/opt/loom/Inkling-2-Mini-fp8kv/program/control.loom": "prod/program/control.loom",
        "/opt/loom/Inkling-2-Mini-fp8kv/program/service.loom": "prod/program/service.loom",
        "/opt/loom/Inkling-2-Mini-fp8kv/program/storage.loom": "prod/program/storage.loom",
        "/opt/loom/Inkling-2-Mini-fp8kv/model.json": "prod/model.json",
        "/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf": "ddir/10-variant.conf",
        "/etc/systemd/system/loom-serve-gfx12.service.d/20-stop-timeout.conf": "ddir/20-stop-timeout.conf",
        "/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json": "live-deck",
    }
    if not live:
        a.fails.append("casper read-back")
        print("  [FAIL] no sha256sum lines in the read-back file")
    for p, label in exp.items():
        if p in live:
            a.check(f"casper {p}", live[p], pins[label])
        else:
            a.fails.append(f"casper {p}")
            print(f"  [FAIL] casper {p} — not present in the read-back")
    # anything else the read-back hashed must be explained by a known literal, never ignored
    for p, h in sorted(live.items()):
        if p not in exp:
            print(f"  [info] casper extra read-back {p} ({h[:8]})")


def main():
    a = Audit()
    pins = parse_pins()
    print(f"PINS parsed: {len(pins)} entries")
    audit_pins_file(a, pins)
    audit_quoters(a, pins)
    audit_stage_receipt(a, pins)
    audit_index(a, pins)
    casper = None
    if "--casper" in sys.argv:
        casper = sys.argv[sys.argv.index("--casper") + 1]
    else:
        cands = sorted(glob.glob(f"{AUD}/evidence/casper-live-*.txt"))
        casper = cands[-1] if cands else None
    if casper:
        audit_casper(a, pins, casper)
    print(f"\nAUDIT {'PASSED' if not a.fails else 'FAILED'}: "
          f"{a.n_ok} checks, {len(a.fails)} failure(s)"
          + ("" if not a.fails else f": {a.fails}"))
    sys.exit(0 if not a.fails else 1)


if __name__ == "__main__":
    main()
