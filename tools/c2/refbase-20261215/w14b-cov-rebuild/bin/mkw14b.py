#!/usr/bin/env python3
"""mkw14b.py — W14-B: records[2] (`cov`) derived from host-written record fields, so the
determinism contract needs no host C rebuild.

Contract being served
---------------------
../w11a-determinism-a/CONTRACT-RECORDS2.md §2 assigns `records[row][2] := S` (the step's input
frontier) to the HOST, and ../w8b-det-fix-impl/SOUNDNESS.md §3/§4-4 specify the reader rule

    covers_new := (S == D) | (S == F & S != 0)      # D = records[2], F = records[3]

W12-B (../w12b-cov-programside/w12b-cov.patch) implemented the host's write program-side but only
for at_fork events; W13-B (../w13b-cov-hostloom/REPORT.md §2-§3) showed the host cannot stamp the
row's start from its current record and priced a 4-line C change. This lane closes the gap with
neither: the host's own fields already carry the value, because the plan's per-span POSITION is
the very quantity the host publishes into records[row][3].

Inputs (every one hash-pinned; every rule below is fail-closed — the script exits 1 rather than
emit a surprise):

  BASE_W11A  ../w11a-determinism-a/casper-deployed.w11a-det.loom        ff1433ea...  patched file
  BASE_534   ../w8a-combined/build/casper-deployed.w8a-combined.loom    534f6e73...  deployed llm
  CONTROL    ../w10a-deploy/evidence/preflight-inputs/control.loom      ebe653e0...  host llm half
  C_CONTROL  hrx-system loom/src/loom/serve/service/text/control.c:68   record stride line
  C_MODEL    hrx-system loom/src/loom/serve/service/text/model.c:1129,1148-1153
             (the publish function whose four stores define rows[row][0..3]; HEAD
             54b42d1d0c4c91a4cfd29b554152ca173a02ce39 — the installed 0.3.0 loom-serve is
             stamped 0.3.0@e2c41a720363911c04606ce0f4417e2d55630352, see REBUILD-FEASIBILITY.md)

Output
------
  casper-deployed.w14b-cov.loom   (+ w14b-cov.patch, verified to reproduce the artifact with
                                   `patch -p1`, and build/edited.json for bin/parity.py)

Change (3 sites, 2 blocks)
--------------------------
  A  func.def inline @g_gdn_slots   cov := at_fork ? start64 : records[2]  (was: records[2])
  B  kernel.def export("g_ink_swa_fork_copy_all")
       same derivation, plus `view.store %w14b_cov64, %recs[2]` gated on `nz_start & at_fork`
       (W12-B's store, gate widened from `nz_start & at_fork & diff_slot` to the derivation's
       own condition, value now the derived word instead of the bare start64)

Nothing else in the program reads or writes records[2]: @g_gdn_span reads the metadata only,
@g_kv_offset reads records[4], @encode_state (control.loom) owns the C→device mirror and is not
part of this file. See build/edited.json plus the structural census asserted below.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))          # w14b-cov-rebuild/
C2 = os.path.dirname(HERE)                                                   # refbase-20261215/

BASE_W11A = os.path.join(C2, "w11a-determinism-a", "casper-deployed.w11a-det.loom")
BASE_W11A_SHA = "ff1433eae82e466405e04db4754087bdd841a72b1bc710b2b58052d7010d9a9b"
BASE_534 = os.path.join(C2, "w8a-combined", "build", "casper-deployed.w8a-combined.loom")
BASE_534_SHA = "534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb"
CONTROL = os.path.join(C2, "w10a-deploy", "evidence", "preflight-inputs", "control.loom")
CONTROL_SHA = "ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633"

HRX = "/home/user/projects/inkling/reference/hrx-system"
HRX_HEAD = "54b42d1d0c4c91a4cfd29b554152ca173a02ce39"
C_CONTROL = os.path.join(HRX, "loom/src/loom/serve/service/text/control.c")
C_MODEL = os.path.join(HRX, "loom/src/loom/serve/service/text/model.c")

# The C lines the derivation rests on, pinned by number AND text. hrx-system HEAD
# 54b42d1d0c4c91a4cfd29b554152ca173a02ce39 (the same tree the task statement cites as
# "model.c:1148-1163 writes record at count++*32 with 4 int64 fields").
C_PINS = {
    C_CONTROL: {
        68: "4ull * state->row_count * sizeof(int64_t),",   # 4 words per row, 8 bytes each
    },
    C_MODEL: {
        1129: "static iree_status_t loom_serve_text_publish_state_bindings(",  # only writer
        1148: "uint8_t* record =",
        1149: "model->control.host.bytes[TEXT_HOST_STATE_BINDINGS].data + count++ * 32;",
        1150: "iree_unaligned_store_le_u64(record, i);",                 # word 0 row index
        1151: "iree_unaligned_store_le_u64(record + 8, read_origin);",   # word 1 read slot
        1152: "iree_unaligned_store_le_u64(record + 16, origin);",       # word 2 write slot
        1153: "iree_unaligned_store_le_u64(record + 24, row->position);",  # word 3 == start
    },
}

OUT = os.path.join(HERE, "casper-deployed.w14b-cov.loom")
PATCH = os.path.join(HERE, "w14b-cov.patch")
BUILD = os.path.join(HERE, "build")

# ---------------------------------------------------------------- helper: single blocks --------
# A .loom monolith is a flat list of top-level blocks: every `kernel.def export("k") ...` and
# every `func.def [inline|public] @f(...) ...` starts at column 0 and is closed by `}` at column
# 0. That is what the compiler emits and what every prior lane of this tree preserves, so the
# parser needs nothing else. Used here to name the blocks an edit touches; bin/parity.py uses it
# to diff the two files and walk the call graph.
#
# NOTE - a gap every earlier lane of this tree inherited: 30 of the 166 kernel defs in the
# deployed monolith are qualified, e.g.
#     kernel.def target(@rdna3) export("g_ink_attention_flash2_swa")
#     kernel.def target(@rdna4) export("g_ink_attention_flash2_swa_rdna4")
# The earlier lanes derived their root list from a pattern that matched only the 136
# unqualified `kernel.def export("k")` lines, so those 30 roots were never compiled there.
# This lane matches both forms (see bin/compile-all.sh, 166 roots) and keeps the byte-parity
# cross-check against W11-A's list restricted to the unqualified subset.
OPEN_RE = re.compile(r"^(?:kernel\.def (?:target\(@[A-Za-z0-9_+\-]+\) )?export\(\"(?P<k>[^\"]+)\"\)|"
                     r"func\.def (?:(?P<v>inline|public) )?@(?P<f>[A-Za-z0-9_]+))")


def blocks(lines):
    """[(kind, name, text)] — kind is 'kernel' or 'func'; text excludes the opening line."""
    out, start, cur = [], None, None
    for i, line in enumerate(lines):
        if cur is not None and line == "}":
            out.append((cur[0], cur[1], "\n".join(lines[start:i + 1])))
            cur, start = None, None
            continue
        m = OPEN_RE.match(line)
        if m and not line.startswith((" ", "\t")):
            if cur is not None:
                raise SystemExit(f"ABORT: unterminated block {cur} starting line {start + 1}")
            cur = ("kernel" if m.group("k") else "func", m.group("k") or m.group("f"))
            start = i
    if cur is not None:
        raise SystemExit(f"ABORT: unterminated trailing block {cur}")
    return out


def index_blocks(lines):
    return {(kind, name): text for kind, name, text in blocks(lines)}


def callees(text):
    return set(re.findall(r"func\.call @([A-Za-z0-9_]+)", text))


def expected_roots(base_lines, patched_lines, edited):
    """Roots whose code can differ = blocks that changed + every caller (transitively) of a
    changed func.def. Only kernel.def blocks are compiled as roots, so funcs never appear in the
    result on their own — they drag their callers in instead."""
    b, p = index_blocks(base_lines), index_blocks(patched_lines)
    changed = {(f"{kind}:{name}") for (kind, name) in b if b[(kind, name)] != p.get((kind, name))}
    if set(p) != set(b):
        raise SystemExit("ABORT: patched file declares a block the base does not")
    if changed != set(edited["blocks"]):
        raise SystemExit(f"ABORT: source diff touched {sorted(changed)}, "
                         f"patcher declared {sorted(edited['blocks'])}")
    # call graph over the base file, then walk backwards from every changed func
    graph = {name: callees(text) for (kind, name), text in b.items() if kind == "func"}
    roots = {name for key in changed if key.startswith("kernel:") for name in [key.split(":")[1]]}
    frontier = [key.split(":")[1] for key in changed if key.startswith("func:")]
    seen = set(frontier)
    while frontier:
        cur = frontier.pop()
        for fname, calls in graph.items():
            # every func that calls `cur` is now itself affected, and its callers with it
            if cur in calls and fname not in seen:
                seen.add(fname)
                frontier.append(fname)
    # every kernel that (transitively) calls a changed func
    kgraph = {name: callees(text) for (kind, name), text in b.items() if kind == "kernel"}
    changed_funcs = {key.split(":")[1] for key in changed if key.startswith("func:")} | seen
    for kname, calls in kgraph.items():
        if calls & changed_funcs:
            roots.add(kname)
    return sorted(changed), sorted(roots)


def check(path, want_sha, label):
    if not os.path.exists(path):
        raise SystemExit(f"ABORT: {label} missing: {path}")
    got = hashlib.sha256(open(path, "rb").read()).hexdigest()
    if want_sha and got != want_sha:
        raise SystemExit(f"ABORT: {label} sha256 {got} != pinned {want_sha}")
    return got


def check_c(path, pins, label):
    """Pin C citations: each expected line, at its exact line number."""
    if not os.path.exists(path):
        raise SystemExit(f"ABORT: {label} missing: {path}")
    raw = open(path, "rb").read()
    lines = raw.decode().splitlines()
    for lineno, expect in sorted(pins.items()):
        if lineno > len(lines):
            raise SystemExit(f"ABORT: {label} has {len(lines)} lines, need {lineno}")
        got = lines[lineno - 1].strip()
        if got != expect:
            raise SystemExit(f"ABORT: {label}:{lineno} is {got!r}, pinned {expect!r}")
    return hashlib.sha256(raw).hexdigest()


# --------------------------------------------------------------------- the three sites ---------
A_OLD = """\
  %cw11a_cov_eq = scalar.cmpi eq, %start64, %cov64 : i64
  %covers = scalar.andi %cw11a_cov_eq, %cw11a_nz32 : i1"""

A_NEW = """\
  // W14-B: cov is DERIVED, not read. The host writes one 4-word record per row
  // (hrx-system control.c:68 `4ull * state->row_count * sizeof(int64_t)`;
  // model.c:1148-1153 stores {row index, read slot, write slot, row->position}), and
  // control.loom @encode_state lays those into rows[row][0]/[1]/[3] — the record it publishes
  // has no word for rows[row][2]. The one host quantity that names this step's frontier is
  // therefore rows[row][3] == row->position, which is exactly the plan POSITION the %start32
  // above is loaded from (epoch_plan.c:34, copied verbatim by control.loom:2612), so a row
  // published by this submit has cov == start by construction. Reading the stored word keeps
  // the predicate firing for a host that does stamp it (W13-B's C half) in the fork-first
  // ordering, where the record names a frontier other than this start.
  %w14b_cov64 = scf.select %at_fork, %start64, %cov64 : i64
  %cw11a_cov_eq = scalar.cmpi eq, %start64, %w14b_cov64 : i64
  %covers = scalar.andi %cw11a_cov_eq, %cw11a_nz32 : i1"""

B_OLD = """\
    %cw11a_cov_eq = scalar.cmpi eq, %start64, %cov64 : i64
    %cw11a_fork_or_cov = scalar.ori %at_fork, %cw11a_cov_eq : i1
    %a0 = scalar.andi %nz_start, %cw11a_fork_or_cov : i1
    %a1 = scalar.andi %a0, %diff_slot : i1
    %need = scalar.andi %a1, %short_span : i1"""

B_NEW = """\
    // W14-B: cov := at_fork ? start : records[2] — see @g_gdn_slots for the derivation. The
    // store below is the contract's host write performed by the program; the value is the
    // derived word (== start64 whenever W12-B wrote start64, so W12-B's artifact is subsumed)
    // and the gate is the derivation's own condition, widened from W12-B's triple by dropping
    // diff_slot: a row published at start==0 is still covered by the new value even though the
    // writer never fires there (W8-B SOUNDNESS 4.4, the frozen zero-start case).
    %w14b_cov64 = scf.select %at_fork, %start64, %cov64 : i64
    %cw11a_cov_eq = scalar.cmpi eq, %start64, %w14b_cov64 : i64
    %cw11a_fork_or_cov = scalar.ori %at_fork, %cw11a_cov_eq : i1
    %a0 = scalar.andi %nz_start, %cw11a_fork_or_cov : i1
    %a1 = scalar.andi %a0, %diff_slot : i1
    %need = scalar.andi %a1, %short_span : i1
    %w14b_mark = scalar.andi %nz_start, %at_fork : i1
    scf.if %w14b_mark {
      view.store %w14b_cov64, %recs[2] : i64, view<5xi64>
    }"""

EDITS = [("func:g_gdn_slots", A_OLD, A_NEW),
         ("kernel:g_ink_swa_fork_copy_all", B_OLD, B_NEW)]


def main():
    # 1. inputs
    sha_w11a = check(BASE_W11A, BASE_W11A_SHA, "BASE_W11A")
    check(BASE_534, BASE_534_SHA, "BASE_534")
    sha_control = check(CONTROL, CONTROL_SHA, "CONTROL")
    sha_c = {p: check_c(p, pins, os.path.basename(p)) for p, pins in C_PINS.items()}

    base_text = open(BASE_W11A).read()
    base_lines = base_text.splitlines()

    # 2. the C<->Loom field correspondence the derivation rests on, re-proved from the shipped
    #    control program: @encode_state reads the four words of the host record and writes
    #    rows[row][0]=read, [1]=write, [3]=position, never [2]. Any change to that pairing
    #    invalidates this lane (it is the exact claim W12-B and W13-B made, now machine-checked).
    ctl = open(CONTROL).read()
    m = re.search(r"func\.def public @encode_state\(.*?\n\}", ctl, re.S)
    if not m:
        raise SystemExit("ABORT: @encode_state not found in control.loom")
    enc = m.group(0)

    def fld(pattern, label):
        g = re.findall(pattern, enc)
        if len(g) != 1:
            raise SystemExit(f"ABORT: {label} not found exactly once in @encode_state")
        return g[0]

    table4 = "view<[%length]x4xi64>" in enc and "%stride = scalar.constant 40 : i64" in enc
    table5 = "view<[%capacity]x5xi64>" in enc
    src_row = fld(r"%row64 = view\.load %records\[%i, (\d)\]", "row-index word")
    src_read = fld(r"%read = view\.load %records\[%i, (\d)\]", "read word")
    src_write = fld(r"%write = view\.load %records\[%i, (\d)\]", "write word")
    src_pos = fld(r"%position = view\.load %records\[%i, (\d)\]", "position word")
    dst = {n: re.findall(rf"view\.store %{n}, %rows\[%row, (\d)\]", enc) or ["?"]
           for n in ("read", "write", "position")}
    if (not table4 or not table5 or (src_row, src_read, src_write, src_pos) != ("0", "1", "2", "3")
            or dst["read"] != ["0"] or dst["write"] != ["1"] or dst["position"] != ["3"]):
        raise SystemExit(f"ABORT: @encode_state field mapping changed: "
                         f"4wide={table4} 5wide={table5} "
                         f"src={{row:{src_row},read:{src_read},write:{src_write},"
                         f"pos:{src_pos}}} dst={dst}")
    mapping = {"host_record_word": {"0": "row index", "1": "read slot", "2": "write slot",
                                   "3": "row->position"},
               "origins_row_field": {"0": "read slot", "1": "write slot", "3": "row->position",
                                     "2": "nobody (the contract's cov — W14-B writes it)",
                                     "4": "paged-KV map base (storage.loom, row creation)"}}

    # 3. anchors must be present exactly once each, and the new SSA names must be absent
    text = base_text
    for name, old, new in EDITS:
        if text.count(old) != 1:
            raise SystemExit(f"ABORT: anchor for {name} occurs {text.count(old)} times, want 1")
    for ssa in ("%w14b_cov64", "%w14b_mark"):
        if ssa in text:
            raise SystemExit(f"ABORT: {ssa} already present in the base file")

    # 4. structural census before (proves the anchor set is the whole story)
    def census(t):
        return {
            "loads_origins_2": len(re.findall(r"view\.load %(?:records|recs)\[2\]", t)),
            "stores_origins_2": len(re.findall(r"view\.store [^,]+, %(?:records|recs)\[2\]", t)),
            "views_5xi64": len(re.findall(r"view<5xi64>", t)),
            "kernel_defs": len(re.findall(r"^kernel\.def ", t, re.M)),
            "kernel_defs_plain": len(re.findall(r"^kernel\.def export\(\"", t, re.M)),
            "func_defs": len(re.findall(r"^func\.def ", t, re.M)),
        }

    pre = census(base_text)
    if pre != {"loads_origins_2": 2, "stores_origins_2": 0, "views_5xi64": 14,
               "kernel_defs": 166, "kernel_defs_plain": 136, "func_defs": 29}:
        raise SystemExit(f"ABORT: base census {pre} != the W11-A artifact census")

    # 5. splice
    for name, old, new in EDITS:
        text = text.replace(old, new, 1)

    # 6. structural census after
    post = {"loads_origins_2": 2, "stores_origins_2": 1, "views_5xi64": 15,
            "kernel_defs": 166, "kernel_defs_plain": 136, "func_defs": 29}
    got = census(text)
    if got != post:
        raise SystemExit(f"ABORT: patched census {got} != {post}")
    for name, old, new in EDITS:
        if text.count(new) != 1:
            raise SystemExit(f"ABORT: replacement for {name} not present exactly once")

    # 7. write the artifact, then the canonical diff, then prove the patch reproduces the
    #    artifact byte-for-byte (so the committed patch — not only the committed artifact — is
    #    what bin/compile-all.sh compiles), and that the patcher is deterministic.
    os.makedirs(BUILD, exist_ok=True)
    with open(OUT, "w") as fh:
        fh.write(text)
    artifact_sha = check(OUT, None, "OUT")
    diff = subprocess.run(["diff", "-u",
                           "--label", "casper-deployed.w11a-det.loom",
                           "--label", "casper-deployed.w14b-cov.loom",
                           BASE_W11A, OUT], capture_output=True, text=True)
    if diff.returncode != 1:
        raise SystemExit(f"ABORT: diff exit {diff.returncode} (want 1 = files differ)")
    with open(PATCH, "w") as fh:
        fh.write(diff.stdout)

    rerender = HERE + ".rerender"
    with open(rerender, "w") as fh:
        fh.write(text)
    if hashlib.sha256(open(rerender, "rb").read()).hexdigest() != artifact_sha:
        raise SystemExit("ABORT: re-render differs (non-deterministic patcher)")
    os.remove(rerender)

    tmp = tempfile.mkdtemp(prefix="w14b-roundtrip-")
    try:
        shutil.copyfile(BASE_W11A, os.path.join(tmp, "casper-deployed.w11a-det.loom"))
        ap = subprocess.run(["patch", "--quiet", "--backup", "-p0", "-i", PATCH],
                            cwd=tmp, capture_output=True, text=True)
        if ap.returncode != 0:
            raise SystemExit(f"ABORT: patch -p0 failed ({ap.returncode}): {ap.stderr.strip()}")
        back = hashlib.sha256(open(os.path.join(tmp, "casper-deployed.w11a-det.loom"),
                                   "rb").read()).hexdigest()
        if back != artifact_sha:
            raise SystemExit(f"ABORT: patch -p0 gives {back}, artifact is {artifact_sha}")
    finally:
        shutil.rmtree(tmp)

    with open(os.path.join(BUILD, "edited.json"), "w") as fh:
        json.dump({
            "base": {"path": os.path.relpath(BASE_W11A, C2), "sha256": sha_w11a},
            "control": {"path": os.path.relpath(CONTROL, C2), "sha256": sha_control},
            "c_source": {"repo": HRX, "head": HRX_HEAD,
                         "files": {os.path.relpath(p, HRX): h for p, h in sha_c.items()},
                         "pinned_lines": {os.path.relpath(p, HRX): pins for p, pins in C_PINS.items()}},
            "encode_state": {"reads_words": [src_row, src_read, src_write, src_pos],
                             "stores_fields": dst, "field_map": mapping},
            "blocks": [name for name, _, _ in EDITS],
            "hunks": len([l for l in open(PATCH) if l.startswith("@@")]),
            "lines_in": len(base_lines), "lines_out": len(text.splitlines()),
        }, fh, indent=2, sort_keys=True)
        fh.write("\n")

    # 8. expected changed roots (parity.py recomputes this independently and cross-checks)
    changed_blocks, expected = expected_roots(base_lines, text.splitlines(),
                                              {"blocks": [name for name, _, _ in EDITS]})
    with open(os.path.join(BUILD, "expected_changed_roots.json"), "w") as fh:
        json.dump({"changed_blocks": changed_blocks, "expected_changed_roots": expected},
                  fh, indent=2)
        fh.write("\n")

    print(f"base        {BASE_W11A}\n            {sha_w11a}")
    print(f"patched     {OUT}\n            {artifact_sha}")
    print(f"patch       {PATCH} ({os.path.getsize(PATCH)} bytes, "
          f"{len([l for l in open(PATCH) if l.startswith('@@')])} hunks)")
    print(f"lines       {len(base_lines)} -> {len(text.splitlines())}")
    print(f"citations   {sum(len(v) for v in C_PINS.values())} lines verified in {HRX} "
          f"@ {HRX_HEAD[:8]}")
    print(f"encode_state host words 0..3 -> {json.dumps(mapping['origins_row_field'])}")
    print(f"roots       {len(expected)} exported kernels may change "
          f"(1 edited + {len(expected) - 1} callers of @g_gdn_slots)")


if __name__ == "__main__":
    main()
