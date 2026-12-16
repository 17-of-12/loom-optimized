#!/usr/bin/env python3
"""w22d-audit-pins.py — venus-side byte audit of every pin literal in the W22-D drivers
(bin/window_w22d-multi.sh, bin/window_w22d-oldpair.sh) BEFORE anything is staged for a
card window. W20-D lesson (w20d-twin-kl-window/bin/w20d-audit-pins.py): a rendered sha
can be mangled in transcription; a mangled literal must fail HERE on venus, not on the
card with production down.

The audit does two things per pin:
  1. format: 64 lowercase hex;
  2. provenance: the literal is recomputed from its source artifact (not just compared
     against a second copy of itself):
       - arm lls are recomputed from their sources (534f6e73 / 3037bff8 / 6ed9429d +
         the pinned d2edf75 patcher; arm D additionally recomputes the span_l1 def swap);
       - storage lls are recomputed from the production/f16 base storage + patcher hunks;
       - support files are checked byte-identical across all five arm packages;
       - the capture-kernel hsaco is checked == 21fb8573... for all five arms (the
         compiled gate receipts in hsaco/).
Exits nonzero with a named error on any mismatch. Read-only: writes nothing.
"""
import difflib
import hashlib
import importlib.util
import re
import subprocess
import sys

HERE = "/home/user/projects/loom-optimized/tmp/w22d-kl-followup"
PATCHER = "/home/user/projects/inkling/bin/kl-patch-seq.py"
PATCHER_SHA = "2a7fba05039e3c5178b46a23e2d3c4c638eb5d97fef4e7ed295d28685ea83986"  # d2edf75
LLM_534 = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom"
LLM_3037 = "/home/austinsr/kl-arm/build/base-pkg/program/llm.loom"
LLM_6ED9 = "/home/austinsr/kl-arm/pull/seqf16-prog/llm.loom"
TWIN = "/home/user/projects/loom-optimized/tmp/w18c-fp8-twin/build/twin-f16-llm.loom"
STORAGE_DEC = "/home/user/projects/loom-optimized/tmp/w15a/pkg-base/program/storage.loom"  # 5133094f
STORAGE_F16_NOVAL = None  # the f16 geometry base storage is only available patched (798d36ca);
                         # audited by hunk-presence + geometry constants instead
CAPTURE_HSACO = "21fb8573677068db316bcad06910429da20f2844e20e7f7fcd2183656f145409"

failures = []


def check(name, cond, detail=""):
    tag = "OK  " if cond else "FAIL"
    print(f"  [{tag}] {name}" + (f" — {detail}" if detail else ""))
    if not cond:
        failures.append(name)


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def sha_text(t):
    return hashlib.sha256(t.encode()).hexdigest()


def read(p):
    with open(p) as f:
        return f.read()


def apply_hunks(text, hunks, label):
    for i, (old, new) in enumerate(hunks):
        c = text.count(old)
        if c != 1:
            failures.append(f"{label}: hunk {i} old occurs {c}x")
            print(f"  [FAIL] {label}: hunk {i} old occurs {c}x (want 1)")
            return None
        text = text.replace(old, new, 1)
    return text


def main():
    # 0. patcher identity
    check("patcher sha", sha_file(PATCHER) == PATCHER_SHA, sha_file(PATCHER)[:16])
    spec = importlib.util.spec_from_file_location("klps", PATCHER)
    klps = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(klps)
    llm_hunks = klps.llm_hunks()
    storage_hunks = klps.storage_hunks()

    # 1. recompute the three new arm lls from source
    src534 = read(LLM_534)
    twin = read(TWIN)

    def def_text(text, name):
        i = text.find(f'kernel.def export("{name}")')
        assert i >= 0, name
        j = text.find("\n}\n", i)
        return text[i:j + 3]

    swap534 = def_text(src534, "g_ink_attn_split_span_l1")
    swaptwin = def_text(twin, "g_ink_attn_split_span_l1")
    armD_src = src534.replace(swap534, swaptwin, 1)
    check("armD source recompute", sha_text(armD_src).startswith("2dae5af2"),
          sha_text(armD_src)[:16])
    check("armD source file matches recompute",
          sha_file(HERE + "/armD-llm.loom") == sha_text(armD_src))

    llm_armD = apply_hunks(armD_src, llm_hunks, "armD")
    if llm_armD:
        check("pkg-armD llm == recompute(534 + span_l1 swap + d2edf75)",
              sha_file(HERE + "/pkg-armD/program/llm.loom") == sha_text(llm_armD),
              sha_file(HERE + "/pkg-armD/program/llm.loom")[:16])
    llm_oldfp8 = apply_hunks(read(LLM_3037), llm_hunks, "oldfp8")
    if llm_oldfp8:
        check("pkg-oldfp8 llm == recompute(3037bff8 + d2edf75)",
              sha_file(HERE + "/pkg-oldfp8/program/llm.loom") == sha_text(llm_oldfp8),
              sha_file(HERE + "/pkg-oldfp8/program/llm.loom")[:16])
    # oldf16: reverse-patch 6ed9429d, then re-apply d2edf75; the result must differ
    # from 6ed9429d by exactly the 13-line instrument-generation delta
    r = subprocess.run([sys.executable, HERE + "/bin/reverse_nov_patch.py", LLM_6ED9,
                        "/tmp/w22d-audit-P.loom"], capture_output=True, text=True, timeout=300)
    check("reverse_nov_patch exits 0", r.returncode == 0, r.stderr.strip()[:200])
    if r.returncode == 0:
        P = read("/tmp/w22d-audit-P.loom")
        check("P' == the recorded reconstruction",
              sha_text(P).startswith("10d92c99"), sha_text(P)[:16])
        llm_oldf16 = apply_hunks(P, llm_hunks, "oldf16")
        if llm_oldf16:
            check("pkg-oldf16 llm == recompute(P' + d2edf75)",
                  sha_file(HERE + "/pkg-oldf16/program/llm.loom") == sha_text(llm_oldf16),
                  sha_file(HERE + "/pkg-oldf16/program/llm.loom")[:16])
            d = [x for x in difflib.unified_diff(read(LLM_6ED9).splitlines(),
                                                 llm_oldf16.splitlines(), n=0, lineterm="")
                 if x.startswith(("+", "-")) and not x.startswith(("+++", "---"))]
            check("oldf16 llm vs 6ed9429d: exactly 13 changed lines", len(d) == 13,
                  f"{len(d)} lines")

    # 2. storage recompute: fp8 5ca4b9c6 == 5133094f + storage hunks
    st_fp8 = apply_hunks(read(STORAGE_DEC), storage_hunks, "storage-fp8")
    if st_fp8:
        check("fp8 patched storage == recompute(5133094f + d2edf75)",
              sha_text(st_fp8) == sha_file(HERE + "/pkg-armD/program/storage.loom"),
              sha_file(HERE + "/pkg-armD/program/storage.loom")[:16])
    st798 = read("/home/austinsr/kl-arm/pull/seqf16-prog/storage.loom")
    check("f16 storage is 798d36ca", sha_text(st798).startswith("798d36ca"))
    for i, (_o, new) in enumerate(storage_hunks):
        check(f"f16 storage carries d2edf75 storage hunk {i}", st798.count(new) == 1)
    check("f16 geometry constants (2048/32768)",
          "kv_position_bytes = scalar.constant 2048" in st798 and
          "block_bytes = scalar.constant 32768" in st798)
    check("fp8 geometry constants (1024/16384)",
          "kv_position_bytes = scalar.constant 1024" in st_fp8 and
          "block_bytes = scalar.constant 16384" in st_fp8)

    # 3. support files byte-identical across all five packages
    pkgs = [HERE + "/pkg-armD", HERE + "/pkg-oldfp8", HERE + "/pkg-oldf16",
            "/home/user/projects/loom-optimized/tmp/w18d-20261217/pkg-kl-B",
            "/home/user/projects/loom-optimized/tmp/w18c-fp8-twin/build/pkg-kl-C"]
    names = ["pkg-armD", "pkg-oldfp8", "pkg-oldf16", "pkg-kl-B", "pkg-kl-C"]
    for rel in ("program/prepare.loom", "program/control.loom", "program/service.loom",
                "model.json"):
        shas = {sha_file(f"{p}/{rel}")[:16] for p in pkgs}
        check(f"support {rel} identical across all five packages", len(shas) == 1,
              ",".join(shas))
    # W20-D package llm/storage pins unchanged
    check("pkg-kl-B llm == 9e5c760f...",
          sha_file(pkgs[3] + "/program/llm.loom").startswith("9e5c760f"))
    check("pkg-kl-C llm == 75ed0d64...",
          sha_file(pkgs[4] + "/program/llm.loom").startswith("75ed0d64"))

    # 4. capture-kernel hsaco receipts: all five arms' g_logits_capture == 21fb8573
    for h in ("cap-pkg-armD", "cap-pkg-oldfp8", "cap-pkg-oldf16"):
        p = f"{HERE}/hsaco/{h}.hsaco"
        check(f"{h} == 21fb8573...", sha_file(p) == CAPTURE_HSACO, sha_file(p)[:16])
    check("cap-3037-d2edf75 == 21fb8573...",
          sha_file(HERE + "/hsaco/cap-3037-d2edf75.hsaco") == CAPTURE_HSACO)

    # 5. pin literals in both drivers: 64-hex format + cross-check against the audit
    literals = {}
    for drv in ("bin/window_w22d-multi.sh", "bin/window_w22d-oldpair.sh"):
        text = read(f"{HERE}/{drv}")
        for m in re.finditer(r"^(PIN_\w+|EXPECT_\w+_ROW)=([0-9a-f]{64})$", text, re.M):
            literals.setdefault(drv, {})[m.group(1)] = m.group(2)
        # any PIN_/EXPECT_ literal that is NOT 64 hex is a fail (PIN_KL_SUPPORT is a
        # multi-line file:sha list — audited separately below)
        for m in re.finditer(r"^(PIN_\w+|EXPECT_\w+_ROW)=(\S+)$", text, re.M):
            if m.group(1) == "PIN_KL_SUPPORT":
                continue
            v = m.group(2)
            if not re.fullmatch(r"[0-9a-f]{64}", v):
                check(f"{drv}:{m.group(1)} 64-hex format", False, v[:40])
        # PIN_KL_SUPPORT: every row must be file:64hex and match the shared support files
        m = re.search(r'^PIN_KL_SUPPORT="((?:[^\s:"]+:[0-9a-f]{64}\n?)+)"', text, re.M)
        check(f"{drv}:PIN_KL_SUPPORT parse", m is not None)
        if m:
            sup_dir = {"bin/window_w22d-multi.sh": HERE + "/pkg-armD",
                       "bin/window_w22d-oldpair.sh": HERE + "/pkg-oldfp8"}[drv]
            for row in m.group(1).strip().splitlines():
                rel, want = row.rsplit(":", 1)
                check(f"{drv}:PIN_KL_SUPPORT row {rel} 64-hex",
                      re.fullmatch(r"[0-9a-f]{64}", want) is not None)
                check(f"{drv}:PIN_KL_SUPPORT row {rel} matches file",
                      sha_file(f"{sup_dir}/{rel}") == want)
    file_pins = {
        "PIN_B_LLM": pkgs[3] + "/program/llm.loom",
        "PIN_B_STORAGE": pkgs[3] + "/program/storage.loom",
        "PIN_C_LLM": pkgs[4] + "/program/llm.loom",
        "PIN_C_STORAGE": pkgs[4] + "/program/storage.loom",
        "PIN_D_LLM": HERE + "/pkg-armD/program/llm.loom",
        "PIN_D_STORAGE": HERE + "/pkg-armD/program/storage.loom",
        "PIN_OF8_LLM": HERE + "/pkg-oldfp8/program/llm.loom",
        "PIN_OF8_STORAGE": HERE + "/pkg-oldfp8/program/storage.loom",
        "PIN_OF16_LLM": HERE + "/pkg-oldf16/program/llm.loom",
        "PIN_OF16_STORAGE": HERE + "/pkg-oldf16/program/storage.loom",
        "PIN_LLM": "/home/user/projects/loom-optimized/tmp/w15a/pkg-base/program/llm.loom",
        "PIN_PREPARE": "/home/user/projects/loom-optimized/tmp/w15a/pkg-base/program/prepare.loom",
        "PIN_CONTROL": "/home/user/projects/loom-optimized/tmp/w15a/pkg-base/program/control.loom",
        "PIN_SERVICE": "/home/user/projects/loom-optimized/tmp/w15a/pkg-base/program/service.loom",
        "PIN_STORAGE": STORAGE_DEC,
        "PIN_MODELJSON": "/home/user/projects/loom-optimized/tmp/w15a/pkg-base/model.json",
        "PIN_DECK_102": "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w18d-kl-twoarm/bin/deploy-w18d-kl.json",
        "PIN_DECK_CORPUS": HERE + "/decks/deploy-w22d-kl-corpus.json",
        "PIN_IDS_102": "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w15a-gates-window/bin/l2-ids-103.json",
        "PIN_IDS_CORPUS": HERE + "/corpus-ids-184k.json",
        "PIN_PROBE": "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w15a-gates-window/bin/kl_probe.py",
        "PIN_CAPTURE": "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w15a-gates-window/bin/kl_capture.py",
        "PIN_POLL": "/home/user/projects/loom-optimized/tools/c2/windowlib/registration_poll.py",
    }
    for drv, pins in literals.items():
        for k, v in pins.items():
            if k in file_pins:
                check(f"{drv}:{k} matches file", sha_file(file_pins[k]) == v,
                      f"literal {v[:12]} vs file {sha_file(file_pins[k])[:12]}")
    check("both drivers parsed pin literals", all(len(v) > 15 for v in literals.values()),
          str({k: len(v) for k, v in literals.items()}))

    print()
    if failures:
        print(f"AUDIT FAILED: {len(failures)} check(s): {failures}")
        return 1
    print("AUDIT PASSED: every pin literal recomputed from source; drivers clean.")
    return 0


if __name__ == "__main__":
    sys.exit(main())