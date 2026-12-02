#!/usr/bin/env python3
"""kvint8v2: fail-closed composition chain — int8 KV + V2 attention.

Goal (task 2026-12-02): build ~/models/Inkling-int8v2 by applying the two
published, independently measured APU patches to the stock program
`113c95b7…` in a DEFINED ORDER, with a fail-closed chain:
  - sha256 asserted after every stage (expected value pinned up front),
  - site-count pre-check of the NEXT stage's required sites in the current
    program state before that stage runs,
  - any mismatch => REFUSE, halt, non-zero exit, no artifact written.

Defined order (why): stage 1 is the pure structural rewrite (V2, one
kernel); stage 2+ is the int8 format chain (store -> read -> storage ->
dynfix) whose read stage is the one that must land its K-read dequant
inside g_ink_attn_split.  The int8 chain is run with its published pins
intact (they pin stage inputs to the STOCK program); the chain's own
sha/site gates are the composition layer.  Order B (int8 first, then V2)
is run as diagnostic D2 with the same unmodified patchers.

Published patchers used UNMODIFIED (imported, not copied):
  V2      : /home/user/projects/inkling/tools/c2/attnvar-20261202/patch_v2.py
  sidecar : /home/user/projects/loom-optimized/tools/c2/kvint8-sidecar-20261201/patch_sidecar.py
  dynfix  : /home/user/projects/loom-optimized/tools/c2/kvint8-dynfix-20261201/patch_dynstore.py
  pairing : /home/user/projects/loom-optimized/tools/c2/kvint8-dynfix-20261201/check_pairing.py

Usage:  python3 chain_int8v2.py [--diagnostic]
Exit:   0 = chain completed (package built), 1 = chain refused at a stage.
"""
import hashlib
import importlib.util
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "work")
LOG = os.path.join(WORK, "chain.log")

INKLING = "/home/user/projects/inkling/tools/c2/attnvar-20261202"
SIDECAR = "/home/user/projects/loom-optimized/tools/c2/kvint8-sidecar-20261201"
DYNFIX = "/home/user/projects/loom-optimized/tools/c2/kvint8-dynfix-20261201"

# --- pinned shas (all previously measured; cross-verified byte-identical
# --- against the deployed APU packages ~/models/Inkling-{2-Mini-fp8kv,
# --- attnv2,int8v3}/program/{llm,storage}.loom on 2026-12-02)
SHA_STOCK_LLM = "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224"
SHA_STOCK_STORAGE = "5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f"
SHA_V2 = "9f9f0426a1bd3ea4db69a9206e006b8e2fe399bf7199bb5a9948170bf3102343"
SHA_SIDECAR_STORE = "427a9b7be9eda23ee375987d92c2c12fc70dede0c7dacf5a9e1cbcda0e675030"
SHA_SIDECAR_LLM = "37e60bdc04e146625f046edc40bae0b0ca06d8fad178429783dd0a83873ebd36"
SHA_SIDECAR_STORAGE = "02d7ffbb8b9d6ac0bd1c8273439e624fc29dc7f09118a13c8e00fdc6e8b28364"
SHA_DYNFIX = "e5395f7bc5b6307cca0aa5ccd445ee64d71b92b5661184597d4427d32081e9a0"


def sha_text(t):
    return hashlib.sha256(t.encode()).hexdigest()


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


_log_lines = []


def log(s=""):
    print(s)
    _log_lines.append(s)


def flush_log():
    with open(LOG, "w") as f:
        f.write("\n".join(_log_lines) + "\n")


def gate_count(text, probe, expect, ctx):
    n = text.count(probe)
    ok = "OK" if n == expect else "MISMATCH"
    log("    %-30s found %d expected %d  %s" % (ctx + ":", n, expect, ok))
    return n == expect


def capture_refusal(label, fn):
    """Run a published patcher stage; return (result, None) or (None, message).
    patch_sidecar/patch_dynfix die() prints its FAIL line then sys.exit(1);
    patch_v2 raises PatchError carrying the message."""
    log("  [stage] %s" % label)
    try:
        return fn(), None
    except SystemExit as e:
        return None, ("stage exited rc=%s (verbatim FAIL line above)" % e.code)
    except Exception as e:
        return None, "%s: %s" % (type(e).__name__, e)


# ---------------------------------------------------------------------------
# stage 1: V2
# ---------------------------------------------------------------------------

def v2_precheck(text, patch_v2):
    log("  [pre-check] V2 required sites in current program state")
    ok = True
    ok &= gate_count(text, patch_v2.MARKER, 0, "v2 marker (absent)")
    ok &= gate_count(text, patch_v2.LAUNCH_HDR, 1, "launch header")
    ok &= gate_count(text, patch_v2.NEAR_HDR, 1, "near loop header")
    ok &= gate_count(text, patch_v2.FAR_HDR, 1, "far loop header")
    (ni, nj), (fi, fj) = patch_v2.extract_blocks(text)
    ok &= gate_count(text[ni:nj], patch_v2.NEAR_REDUCE, 1, "near scalar reduce")
    ok &= gate_count(text[fi:fj], patch_v2.FAR_REDUCE, 1, "far scalar reduce")
    k0 = text.index('kernel.def export("g_ink_attn_split") @g_ink_attn_split')
    k1 = text.index('kernel.def export("g_ink_attn_combine")')
    kernel = text[k0:k1]
    for name in ("%cLDS", "%lds", "%ldsv", "%v2zero"):
        ok &= gate_count(kernel, name, 0, "kernel name %s (free)" % name)
    ok &= gate_count(kernel, "buffer.alloca", 0, "buffer.alloca (none yet)")
    ok &= gate_count(kernel, "kernel.barrier", 0, "kernel.barrier (none yet)")
    return ok


# ---------------------------------------------------------------------------
# diagnostics (run only after the chain has halted; clearly labeled; they
# never write into the chain's artifact path and never deploy anything)
# ---------------------------------------------------------------------------

def diag_d1(ps, patch_v2, v2_text):
    """D1: order A anatomy.  Store run in the published dev mode
    (PRISTINE_LLM_SHA=None = skip the stock input pin; the selftest uses the
    same mechanism), then the read stage's site audit — the exact conflict
    the chain's next-stage site gate is for."""
    log("== D1: order A anatomy (repinned store, then read-site audit) ==")
    old_pristine, old_store = ps.PRISTINE_LLM_SHA, ps.SIDECAR_STORE_SHA
    ps.PRISTINE_LLM_SHA = None  # published dev mode: skip store input pin
    try:
        t = ps.stage_store(v2_text)
    finally:
        ps.PRISTINE_LLM_SHA, ps.SIDECAR_STORE_SHA = old_pristine, old_store
    log("  repinned store on V2 output: applied (anchor 1/1, K block 2/2,")
    log("    inv_store invariants passed)  sha256=%s" % sha_text(t)[:16])
    seg = {nm: s for s, nm in ps.def_segments(t) if nm}["g_ink_attn_split"]
    log("  read-stage site audit for g_ink_attn_split (V2+store state):")
    gate_count(seg, ps.posb_line(6), 1, "pos_bytes line (indent 6)")
    gate_count(seg, ps.ko_base_old(10), 1, "ko_base line (indent 10)")
    n14 = gate_count(seg, ps.unit5_old(14), 2, "K read unit @ indent 14")
    n16 = gate_count(seg, ps.unit5_old(16), 2, "K read unit @ indent 16 (V2 else branch)")
    log("  V2-introduced K sites with NO int8 read template:")
    gate_count(seg,
               "vector.load %kc[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>",
               2, "staging pool K load (e4m3)")
    gate_count(seg,
               "%ldsv[%c0, %j, %lane, %c0] : " + patch_v2.LDS_VIEW + " -> vector<4xf8E4M3>",
               2, "phase-2 LDS K load (e4m3)")
    log("  published stage_read on this state (verbatim refusal):")
    ps.SIDECAR_STORE_SHA = None  # dev mode: skip read input pin, reach sites
    try:
        ps.stage_read(t)
        log("    UNEXPECTED: stage_read applied")
    except SystemExit:
        pass  # FAIL line already printed verbatim
    ps.SIDECAR_STORE_SHA = old_store
    log("  D1 verdict: unit(14) sites 0!=2 while indent-16 copies exist at 2 —")
    log("    V2 MOVED the stock K read into the re-indented partial-page else")
    log("    branch and replaced the full-page pool K read with the LDS staging")
    log("    read; the int8 read patch has no template for the latter.")
    return n14 == 0 and n16 == 2


def diag_d2(ps, patch_v2, pd, stock_text, storage_text):
    """D2: order B with unmodified patchers: int8 chain (stock-pinned) first,
    then V2.  Expected: int8 chain reproduces the published shas; V2 refuses
    at its stock sha pin."""
    log("== D2: order B (int8 first, then V2), unmodified patchers ==")
    o = os.path.join(WORK, "orderb")
    os.makedirs(o, exist_ok=True)
    t, err = capture_refusal("int8 store (stock)", lambda: ps.stage_store(stock_text))
    if err:
        log("  D2 aborted: %s" % err)
        return False
    t, err = capture_refusal("int8 read", lambda: ps.stage_read(t))
    if err:
        log("  D2 aborted: %s" % err)
        return False
    s, err = capture_refusal("int8 storage", lambda: ps.stage_storage(storage_text))
    if err:
        log("  D2 aborted: %s" % err)
        return False
    log("  int8 chain: llm sha %s  storage sha %s  %s" % (
        sha_text(t)[:16], sha_text(s)[:16],
        "OK (match published pins)" if (sha_text(t) == SHA_SIDECAR_LLM
                                        and sha_text(s) == SHA_SIDECAR_STORAGE)
        else "MISMATCH"))
    with open(os.path.join(o, "llm-dynfix.loom"), "w") as f:
        f.write(t)
    with open(os.path.join(o, "storage.loom"), "w") as f:
        f.write(s)
    got, err = capture_refusal("int8 dynfix", lambda: pd.chain(
        os.path.join(o, "llm-dynfix.loom"), os.path.join(o, "llm-dynfix-out.loom")))
    if err:
        log("  D2 aborted: %s" % err)
        return False
    log("  dynfix: sha %s  %s" % (got[:16],
        "OK (matches deployed int8v3)" if got == SHA_DYNFIX else "MISMATCH"))
    try:
        v2 = patch_v2.apply(open(os.path.join(o, "llm-dynfix-out.loom"), "rb").read())
        log("  V2 on dynfix output: UNEXPECTEDLY APPLIED sha=%s" % sha_text(v2)[:16])
        return False
    except Exception as e:
        log("  V2 on dynfix output: REFUSED  %s" % e)
        return "sha_mismatch" in str(e)


def diag_d3(patch_v2, dynfix_text):
    """D3: forcing — bypass V2's sha pin (call the internal patch() directly)
    on the int8 (dynfix) output.  If it applies, the forced artifact is run
    through the independent format-pairing census; a silent e4m3-over-int8
    fast path must be caught there, proving the refusal is correct."""
    log("== D3: forcing V2 onto the int8 output (sha pin bypassed) ==")
    try:
        forced = patch_v2.patch(dynfix_text)
    except Exception as e:
        log("  V2.patch() refused even with the pin bypassed: %s" % e)
        return "site-refusal"
    d = os.path.join(WORK, "forced")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "forced-int8v2.loom")
    with open(p, "w") as f:
        f.write(forced)
    log("  V2.patch() APPLIED (its own site checks pass — the near/far loop")
    log("    headers, launch header and reduce lines are untouched by int8)")
    log("    artifact sha256=%s  %s" % (sha_text(forced)[:16], p))
    r = subprocess.run([sys.executable,
                        os.path.join(DYNFIX, "check_pairing.py"), p],
                       capture_output=True, text=True, timeout=300)
    tail = [ln for ln in (r.stdout + r.stderr).splitlines()
            if "FAIL" in ln or "PAIRING" in ln or "paged K" in ln]
    log("  check_pairing.py rc=%d:" % r.returncode)
    for ln in tail:
        log("    %s" % ln)
    return "pairing-fail" if r.returncode == 1 else "pairing-pass"


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main():
    diagnostic = "--diagnostic" in sys.argv
    log("kvint8v2 composition chain — defined order: V2 -> int8(store,read,storage) -> dynfix")
    log("inputs (copies): work/stock.loom work/storage.loom")

    # stage 0: input gate
    log("== stage 0: input sha gate ==")
    g1 = sha_file(os.path.join(WORK, "stock.loom"))
    g2 = sha_file(os.path.join(WORK, "storage.loom"))
    log("  stock.loom    %s %s" % (g1[:16], "OK" if g1 == SHA_STOCK_LLM else "MISMATCH"))
    log("  storage.loom  %s %s" % (g2[:16], "OK" if g2 == SHA_STOCK_STORAGE else "MISMATCH"))
    if g1 != SHA_STOCK_LLM or g2 != SHA_STOCK_STORAGE:
        log("CHAIN REFUSED: stage 0 (input gate)")
        flush_log()
        return 1
    stock_text = open(os.path.join(WORK, "stock.loom")).read()
    storage_text = open(os.path.join(WORK, "storage.loom")).read()

    import patch_v2
    import patch_sidecar as ps
    import patch_dynstore as pd

    # stage 1: V2
    log("== stage 1: V2 (patch_v2.py unmodified) on stock ==")
    if not v2_precheck(stock_text, patch_v2):
        log("CHAIN REFUSED: stage 1 pre-check (V2 sites)")
        flush_log()
        return 1
    v2_text, err = capture_refusal("V2 on stock", lambda: patch_v2.apply(stock_text.encode()))
    if err:
        log("CHAIN REFUSED: stage 1 (V2): %s" % err)
        flush_log()
        return 1
    got = sha_text(v2_text)
    log("  stage 1 output sha256=%s %s" % (got[:16],
        "OK (matches deployed Inkling-attnv2)" if got == SHA_V2 else "MISMATCH"))
    if got != SHA_V2:
        log("CHAIN REFUSED: stage 1 sha assert")
        flush_log()
        return 1
    with open(os.path.join(WORK, "v2.loom"), "w") as f:
        f.write(v2_text)

    # stage 2: int8 store
    log("== stage 2: int8 store (patch_sidecar.stage_store, published pin intact) ==")
    log("  [pre-check] store required sites in current (V2) state:")
    ok = gate_count(v2_text, ps.Q4K_ANCHOR, 1, "Q4K anchor (offset8s insert)")
    ok &= gate_count(v2_text, ps.K_BLOCK_OLD, 2, "store K block (2 twins)")
    if not ok:
        log("CHAIN REFUSED: stage 2 pre-check (store sites)")
        flush_log()
        return 1
    t, err = capture_refusal("int8 store on V2 output", lambda: ps.stage_store(v2_text))
    if err:
        log("CHAIN REFUSED: stage 2 (int8 store): %s" % err)
        log("  the published store stage pins its INPUT to the stock program")
        log("  (sha %s…); the current program is the V2 output"
            % SHA_STOCK_LLM[:8])
        log("  (sha %s…).  The store region itself is disjoint (pre-check" % SHA_V2[:8])
        log("   passed), so this stop is the chain's composition gate, not a")
        log("   site conflict — the site-level conflict is in the NEXT stage")
        log("   (int8 read, g_ink_attn_split), documented in diagnostic D1.")
        log("")
        log("CHAIN HALTED.  No stage-2/3/4/5 artifacts written; the")
        log("composition package ~/models/Inkling-int8v2 is NOT built and")
        log("nothing is deployed to the APU.")
        if diagnostic:
            diag_d1(ps, patch_v2, v2_text)
            diag_d2(ps, patch_v2, pd, stock_text, storage_text)
            dynfix_text = open(os.path.join(WORK, "orderb", "llm-dynfix-out.loom")).read()
            diag_d3(patch_v2, dynfix_text)
        flush_log()
        return 1

    # Fail-closed by construction: a V2-first store output has no published
    # pin, and stages 3-5 (read/storage/dynfix) pin their inputs to the
    # stock-based sidecar shas.  Never emit a half-pinned package.
    log("CHAIN REFUSED: stage 2 applied but stages 3-5 are undefined for a")
    log("V2-first order (no published pins); extend the chain before use.")
    flush_log()
    return 1


if __name__ == "__main__":
    sys.path.insert(0, INKLING)
    sys.path.insert(0, SIDECAR)
    sys.path.insert(0, DYNFIX)
    sys.exit(main())
