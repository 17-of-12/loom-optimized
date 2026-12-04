#!/usr/bin/env python3
"""Arm D (`apu-prefill-port-20261203`) — give our deployed program the reference's
`g_ink_attention_flash2_ts2` **body**, with our KV layout.

    base   $HOME/models/Inkling-attnv2-pool64/program/llm.loom  (work/ours.llm,
           sha256 4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef)
           ts2 = `kernel.def target(@rdna3) ...` -> 6,462 instrs / 3,697 VALU
    donor  Inkling-2-Mini-Swift-loom/program/llm.loom  (work/ref.llm,
           sha256 a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5)
           ts2 = `kernel.def export(...) ...` (generic) -> 3,195 instrs / 1,691 VALU
    arm D  our program with the ts2 region replaced by the donor's body plus the
           adaptations below.  `--target rdna3` keeps our declaration (so D differs
           from arm A in the body only); `--target generic` takes the donor's.

WHAT THE PORT CARRIES (the two cheap halves ../apu-prefill-gemm-20261203 §3 names, in
the order task step 2 asks for):

  (a) relative bias: our 16 `vector.dotf<reassoc|contract>` per key tile (2 key
      sub-blocks x 8, each loading a global `view<1024x16xf32>` row — 256
      `v_fmac_f32` + 256 `v_bfi_b32` in the object) become the workgroup-staged LDS
      table pair `%rb_lds` view<64x24xf16> (3,072 B) + `%b_lks` view<6x48x17xf32>
      (19,584 B): 64 global rows read once per key tile by the workgroup
      (`%wi_rb_ok` -> `scf.if` -> fptrunc -> store), `kernel.barrier<workgroup>`, then
      3 `vector.mma %rb_f*, %rf` — i.e. the bias is built cooperatively once per
      workgroup instead of once per wave, and read back with 2 `view.load` +
      1 `vector.addf` instead of 8 dotf per sub-block.
  (b) PV: our duplicated paths (`%on0_0..%on7_0 = scf.if %need0 -> (8 x
      vector<8xf32>)` around a 16-MMA `scf.for %mc_0_0 = [%c0 to %c16 step %c1]`
      compare/select chain, 8 more MMAs in the else arm, and 16 `pl*` MMAs) collapse
      to the donor's single straight-line block (`%on0_0..%on7_0`, `%on0..%on7` =
      8 + 8 MMAs, no `scf.if`, no `vector.select` on the mask).

ADAPTATIONS — everything not listed here is the donor's text, byte-for-byte:

  A1 fp8 KV (the one thing the import cannot be blind about).  Our KV is fp8 e4m3 at
     1,024 B/position, the donor's is f16 at 2,048.  Our `%pos_bytes`,
     `func.call @g_kv_offset8(...)`, `buffer.view %arena[...] -> view<8x128xf8E4M3>`,
     `vector.load ... -> vector<16xf8E4M3>` and `vector.extf ... to vector<16xf16>`
     lines are copied verbatim from our kernel into both of the donor's staging passes,
     so the bytes arm D reads and the fp8->f16 conversion it performs are exactly the
     ones the fleet runs today.  The donor's `@g_kv_offset` (f16, 2,048 B/position) is
     not used: our rdna3 ts2 addresses the pool64 arena through `@g_kv_offset8`, and
     `@g_kv_offset` exists in the program only for the f16 kernels.
  A2 no far path.  `%far_end`/`%far_m`/`%far_l` come off the donor's signature; our
     runtime cannot supply them (in the donor they are `buffer.alloca<global>` objects
     in the driver kernel, written by `g_ink_attention_flash2_far` and zeroed by
     `g_ink_far_zero` — neither exists in our program).  The far read is dropped,
     `%key_low` falls back to `%c0` (the donor's own value whenever `far_end == 0`, and
     our deployed value), and the `scf.if %has_far_init` prologue collapses to its
     `else` arm — textually our `%m_init = scalar.addf %sink_raw, %zero_f`,
     `%l_init = %one_init`, `%a0..%a7 = %init`.  See REPORT.md "Boundary found".
  A3 our epilogue guard `scf.if %mine { ... }` around the 8 output stores.  Verified
     against the donor: the donor's ts2 body already wraps its stores in the same
     `scf.if %mine { ... }`, so for this pair the gate changes nothing and the builder
     reports no A3 edit (the check is still executed and would fire on a body that stores
     unconditionally, which is what our own kernel does when the guard is absent).

THE `--adapt` AXIS (which adaptation to apply) and why `--target` is separate:
    `--target rdna3`   rewrite the donor's `kernel.def export(...)` line to our
                       `kernel.def target(@rdna3) export(...)` — so arm D differs from
                       arm A by the *body* only and the fleet entry name / work
                       all-compare rows are preserved.  `--target generic` keeps the
                       donor's declaration verbatim.
    `--adapt CSV`      CSV over {fp8, nofar, epi} (or `all`/`none`), naming which of
                       A1/A2/A3 to apply, so a single-adaptation arm can be built
                       without editing the script:
                         fp8    -> rewrite the donor's f16 K/V reads + %pos_bytes to ours
                         nofar  -> drop the far path (signature args, %far_end read,
                                   %key_low, the %ai*/%m_init/%l_init prologue)
                         epi    -> wrap the 8 output stores in our `scf.if %mine { }`
                       With `--target rdna3` all three are **required**: our rdna3 ts2 is
                       the fp8 pool64 kernel with no far args and guarded stores, so any
                       subset would build a kernel that is neither ours nor the
                       reference's (`@g_kv_offset` would read the f16 arena for fp8
                       data).  The script refuses such a combination instead of guessing.
                       With `--target generic` each gate is optional, which is how the
                       control builds in compile-all.log were produced:
                         d_generic = generic + all        (target-attribute probe)
                         r_nofar   = generic + nofar,epi  (f16 KV: measures the fp8 tax)
                         r_plain   = generic + none       (donor body verbatim)

Usage:
    patch_arm_d.py SRC.loom DST.loom [--ref REF.loom] [--target rdna3|generic]
                     [--adapt all|none|csv of fp8,nofar,epi] [--expect-sha256 SHA]
                     [--expect-ref-sha256 SHA] [--dry-run]

Fails closed (exit 2, writes nothing) when: a named file is missing; SRC's or the
donor's sha does not match the given --expect-sha256/--expect-ref-sha256; `--adapt` or
`--target` is not understood or the combination is not realisable (see above); SRC has
!= 1 `g_ink_attention_flash2_ts2` region; SRC's region is already an arm D build
(marker) or hashes to something other than a `known.json` entry; any donor line the
patch names is absent or ambiguous; the header block (constants + launch.config)
differs from the source program's; or lines outside the ts2 region would change.
"""
import argparse
import hashlib
import json
import os
import re
import sys

KERNEL_NAME = "g_ink_attention_flash2_ts2"
ADAPT = ("fp8", "nofar", "epi")                              # A1, A2, A3
MARKER_TMPL = ("  // apu-prefill-port-20261203 arm D: ts2 body ported from {ref} "
               "[target={target} adapt={adapt}] - see work/patch_arm_d.py")
MARKER_RE = re.compile(r"^  // apu-prefill-port-20261203 arm D: ts2 body ported from (\S+) "
                       r"\[target=(\S+) adapt=(\S+)\]")

# -- A1: our fp8 KV text -------------------------------------------------------------
OURS_POS_BYTES = "  %pos_bytes = index.constant 1024 : offset"
REF_POS_BYTES = "  %pos_bytes = index.constant 2048 : offset"

REF_KV_P0 = [
    "      %k_off_p0 = func.call @g_kv_offset(%origins, %row, %kp_p0, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)",  # noqa: E501
    "      %v_off_p0 = index.add %k_off_p0, %plane_stride : offset",
    "      %k_cache_p0 = buffer.view %arena[%k_off_p0] : buffer -> view<8x128xf16>",
    "      %v_cache_p0 = buffer.view %arena[%v_off_p0] : buffer -> view<8x128xf16>",
    "      %kh_p0 = vector.load %k_cache_p0[%kv, %st_dim_p0] : view<8x128xf16> -> vector<16xf16>",  # noqa: E501
    "      %vh_p0 = vector.load %v_cache_p0[%kv, %st_dim_p0] : view<8x128xf16> -> vector<16xf16>",  # noqa: E501
]
OURS_KV_P0 = [
    "      %k_off_p0 = func.call @g_kv_offset8(%origins, %row, %kp_p0, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)",  # noqa: E501
    "      %v_off_p0 = index.add %k_off_p0, %plane_stride : offset",
    "      %k_cache_p0 = buffer.view %arena[%k_off_p0] : buffer -> view<8x128xf8E4M3>",
    "      %v_cache_p0 = buffer.view %arena[%v_off_p0] : buffer -> view<8x128xf8E4M3>",
    "      %kh8_p0 = vector.load %k_cache_p0[%kv, %st_dim_p0] : view<8x128xf8E4M3> -> vector<16xf8E4M3>",  # noqa: E501
    "      %vh8_p0 = vector.load %v_cache_p0[%kv, %st_dim_p0] : view<8x128xf8E4M3> -> vector<16xf8E4M3>",  # noqa: E501
    "      %kh_p0 = vector.extf %kh8_p0 : vector<16xf8E4M3> to vector<16xf16>",
    "      %vh_p0 = vector.extf %vh8_p0 : vector<16xf8E4M3> to vector<16xf16>",
]
REF_KV_P1 = [l.replace("      ", "        ", 1).replace("_p0", "_p1") for l in REF_KV_P0]
OURS_KV_P1 = [l.replace("      ", "        ", 1).replace("_p0", "_p1") for l in OURS_KV_P0]

# -- A2: no far path -----------------------------------------------------------------
REF_LAUNCH = ("} launch(%tokens_arg: index, %layer_arg: index, %sliding: i32, "
              "%context_arg: index, %pool_arg: index, %q: buffer, %r: buffer, "
              "%rel_bias: buffer, %sinks: buffer, %gate: buffer, %info: buffer, "
              "%tiles: buffer, %origins: buffer, %arena: buffer, %out: buffer, "
              "%far_m: buffer, %far_l: buffer, %far_end: buffer) {")
REF_LAUNCH_NOFAR = REF_LAUNCH.replace(", %far_m: buffer, %far_l: buffer, %far_end: buffer", "")

REF_FAR_READ = [
    "  %far_end_v = buffer.view %far_end[%origin] : buffer -> view<[%tokens]xi32>",
    "  %fe32_r = view.load %far_end_v[%anchor] : view<[%tokens]xi32> -> i32",
    "  %fe32 = kernel.subgroup.broadcast %fe32_r from %c0_i32 : i32, i32",
    "  %fe_b = scalar.assume %fe32 [range(%fe32, 0, 1048576)] : i32",
    "  %far_pos = index.cast %fe_b : i32 to index",
    "  %has_far_init = index.cmp ugt, %far_pos, %c0 : index",
]
REF_KEY_LOW = "  %key_low = scf.select %use_window, %window_start, %far_pos : index"
OURS_KEY_LOW = "  %key_low = scf.select %use_window, %window_start, %c0 : index"

REF_SINK0 = "  %sink_raw0 = view.load %sinks_view[%q_token, %head] : view<[%tokens]x24xf32> -> f32"  # noqa: E501
REF_SINK1 = "  %sink_raw = scalar.addf %sink_raw0, %zero_f : f32"
REF_L_INIT = "  %l_init = scalar.addf %l_init_tot, %zero_f : f32"
REF_ELSE_YIELD = ("    scf.yield %sink_raw, %one_init, %init, %init, %init, %init, "
                  "%init, %init, %init, %init : f32, f32, vector<8xf32>, vector<8xf32>, "
                  "vector<8xf32>, vector<8xf32>, vector<8xf32>, vector<8xf32>, "
                  "vector<8xf32>, vector<8xf32>")
OURS_ML = [
    "  %sink_raw = view.load %sinks_view[%q_token, %head] : view<[%tokens]x24xf32> -> f32",  # noqa: E501
    "  %m_init = scalar.addf %sink_raw, %zero_f : f32",
    "  %l_init = scalar.addf %one_init, %zero_f : f32",
]

REF_LOOP_HDR = ("  %m_final, %l_final, %o0, %o1, %o2, %o3, %o4, %o5, %o6, %o7 = scf.for"
                " %kt = [%c0 to %key_tiles step %c1](%m = %m_init : f32, %l = %l_init : f32,"
                " %a0 = %ai0 : vector<8xf32>, %a1 = %ai1 : vector<8xf32>, %a2 = %ai2 :"
                " vector<8xf32>, %a3 = %ai3 : vector<8xf32>, %a4 = %ai4 : vector<8xf32>,"
                " %a5 = %ai5 : vector<8xf32>, %a6 = %ai6 : vector<8xf32>, %a7 = %ai7 :"
                " vector<8xf32>) -> (f32, f32, vector<8xf32>, vector<8xf32>,"
                " vector<8xf32>, vector<8xf32>, vector<8xf32>, vector<8xf32>,"
                " vector<8xf32>, vector<8xf32>) {")
OURS_LOOP_HDR = (REF_LOOP_HDR
                 .replace("%a0 = %ai0 ", "%a0 = %init ").replace("%a1 = %ai1 ", "%a1 = %init ")
                 .replace("%a2 = %ai2 ", "%a2 = %init ").replace("%a3 = %ai3 ", "%a3 = %init ")
                 .replace("%a4 = %ai4 ", "%a4 = %init ").replace("%a5 = %ai5 ", "%a5 = %init ")
                 .replace("%a6 = %ai6 ", "%a6 = %init ").replace("%a7 = %ai7 ", "%a7 = %init ")
                 .replace("vector<8xf32>, vector<8xf32>, vector<8xf32>, vector<8xf32>,"
                          " vector<8xf32>, vector<8xf32>, vector<8xf32>, vector<8xf32>) {",
                          "vector<8xf32>, vector<8xf32>, vector<8xf32>, vector<8xf32>,"
                          " vector<8xf32>, vector<8xf32>, vector<8xf32>, vector<8xf32>) {"))

# -- A3: our epilogue guard ------------------------------------------------------------
REF_EPI_HEAD = ("  %gate_view = buffer.view %gate[%out_offset] : buffer ->"
                " view<128x16xf32, %out_layout>")
REF_EPI_LAST = ("  vector.fragment.store<result> %of7, %out_view[%d112r, %c0]"
                " shape [%c16, %c16] : vector<8xf32>, view<128x16xf32, %out_layout>")


def refuse(msg):
    print(f"REFUSING: {msg}", file=sys.stderr)
    return 2


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read(path):
    return open(path, "r", errors="strict").read().split("\n")


def region(lines, name, label):
    want = f'export("{name}")'
    starts = [n for n, l in enumerate(lines) if l.startswith("kernel.def") and want in l]
    if len(starts) != 1:
        raise ValueError(f"{label} has {len(starts)} kernel.def {want} lines, expected 1")
    end = next((n for n in range(starts[0] + 1, len(lines)) if lines[n] == "}"), None)
    if end is None:
        raise ValueError(f"no closing `}}` for {want} in {label}")
    return starts[0], end


def replace_block(lines, old, new, what, notes):
    hits, out, i = 0, [], 0
    while i < len(lines):
        if lines[i:i + len(old)] == old:
            out.extend(new)
            hits += 1
            if notes is not None:
                notes.append((i + 1, len(old), len(new), what))
            i += len(old)
            continue
        out.append(lines[i])
        i += 1
    if hits == 0:
        raise ValueError(f"{what}: block not found (first line `{old[0].strip()[:90]}`)")
    if hits > 1:
        raise ValueError(f"{what}: matched {hits}x, expected 1x")
    return out


def replace_line(lines, old, new, what, notes=None):
    n = lines.count(old)
    if n == 0:
        raise ValueError(f"{what}: line not present `{old.strip()[:90]}`")
    if n > 1:
        raise ValueError(f"{what}: {n} matches, expected 1")
    if notes is not None:
        notes.append((lines.index(old) + 1, 1, 1, what))
    return [new if l == old else l for l in lines]


def build_d_body(donor, header, marker, adapt):
    """Apply the selected adaptations to the donor's ts2 body; return (body, edits).

    `header` is the `kernel.def` line to write (from `header_variant`), `marker` the
    provenance comment, `adapt` a set drawn from ADAPT.  A gate that is off leaves the
    donor's text untouched — that is what the control builds are made of:
        d_generic = generic + all        (target-attribute probe)
        r_nofar   = generic + nofar,epi  (f16 KV: measures the fp8 tax)
        r_plain   = generic + none       (donor body verbatim)
    """
    unknown = set(adapt) - set(ADAPT)
    if unknown:
        raise ValueError(f"unknown --adapt gate(s) {sorted(unknown)}, allowed: "
                         f"all|none|{','.join(ADAPT)}")
    if not header.startswith("kernel.def ") or f'export("{KERNEL_NAME}")' not in header:
        raise ValueError(f"header is not a {KERNEL_NAME} kernel.def: {header[:90]}")
    body = [header, marker] + donor[1:]
    edits = [(1, 1, 2, f"kernel.def -> `{header[:64]}...` + marker")]

    if "nofar" in adapt:
        body = replace_line(body, REF_LAUNCH, REF_LAUNCH_NOFAR,
                            "A2 launch signature (drop %far_m/%far_l/%far_end)", edits)
        body = replace_block(body, REF_FAR_READ, [], "A2 far_end read (removed)", edits)
        body = replace_line(body, REF_KEY_LOW, OURS_KEY_LOW, "A2 %key_low %far_pos -> %c0",
                            edits)
        # the whole far-init prologue (%sink_raw0/%sink_raw + %fm_view/%fl_view + the
        # out_in_* offset math + the scf.if %has_far_init block + %l_init) -> our three
        # lines, which are the donor's own `else` arm.
        i0 = body.index(REF_SINK0)
        i1 = body.index(REF_L_INIT)
        block = body[i0:i1 + 1]
        if REF_ELSE_YIELD not in block:
            raise ValueError("A2: the far-init block does not contain the else-arm yield "
                             "the port claims to keep (its `%m_init/%l_init/%a0..%a7` "
                             "are the documented collapse target)")
        if len(block) < 40:
            raise ValueError(f"A2: far-init block is {len(block)} lines, expected >= 40")
        body = body[:i0] + OURS_ML + body[i1 + 1:]
        edits.append((i0 + 1, len(block), len(OURS_ML),
                      "A2 far-init scf.if collapsed to its else arm (our %m_init/%l_init)"))
        body = replace_line(body, REF_LOOP_HDR, OURS_LOOP_HDR,
                            "A2 loop header: %a0..%a7 = %ai0..%ai7 -> %init", edits)

    if "fp8" in adapt:
        body = replace_block(body, REF_KV_P0, OURS_KV_P0, "A1 fp8 K/V read block, pass 0",
                             edits)
        body = replace_block(body, REF_KV_P1, OURS_KV_P1, "A1 fp8 K/V read block, pass 1",
                             edits)
        body = replace_line(body, REF_POS_BYTES, OURS_POS_BYTES,
                            "A1 %pos_bytes 2048 -> 1024", edits)

    if "epi" in adapt:
        i2 = body.index(REF_EPI_HEAD)
        i3 = body.index(REF_EPI_LAST)
        if body[i3 + 1] not in ("  }", "}"):
            raise ValueError(f"A3: unexpected line after the last epilogue store: "
                             f"`{body[i3 + 1][:60]}`")
        if body[i2 + 1] != "  scf.if %mine {":
            body = body[:i2 + 1] + ["  scf.if %mine {"] + body[i2 + 1:i3 + 1] + ["  }"] + \
                body[i3 + 2:]
            edits.append((i2 + 1, 0, 2, "A3 epilogue wrapped in `scf.if %mine { ... }`"))
    return body, edits


def header_variant(target):
    """Our variant `kernel.def` line for `target` (the single source of truth)."""
    if target == "generic":
        return f'kernel.def export("{KERNEL_NAME}") @{KERNEL_NAME}(%tokens: index) {{'
    return (f'kernel.def target(@rdna3) export("{KERNEL_NAME}") '
            f'@{KERNEL_NAME}(%tokens: index) {{')


def parse_adapt(text):
    text = (text or "all").strip()
    if text.lower() == "all":
        return set(ADAPT)
    if text.lower() == "none":
        return set()
    out = set()
    for part in text.split(","):
        part = part.strip()
        if part:
            if part not in ADAPT:
                raise ValueError(f"unknown --adapt gate {part!r}; allowed: "
                                 f"all|none|{','.join(ADAPT)}")
            out.add(part)
    if not out:
        raise ValueError("--adapt parsed to nothing")
    return out


def check_combination(target, adapt, src):
    """Validate the --target/--adapt pair and return the `kernel.def` line to write.

    `--target rdna3` can only mean one thing for this kernel: our declaration, which IS
    the fp8 pool64 kernel with no far args and `scf.if %mine`-guarded stores — so it
    requires `--adapt all`, or the body would view fp8 bytes through the donor's f16
    `@g_kv_offset`.  `--target generic` takes the donor's declaration verbatim and makes
    each gate optional; `--adapt` without fp8 additionally requires a source that
    defines the f16 offset helper.
    """
    if target not in ("rdna3", "generic"):
        raise ValueError(f"--target must be rdna3 or generic, got {target}")
    if target == "rdna3" and set(adapt) != set(ADAPT):
        raise ValueError("--target rdna3 needs --adapt all: our rdna3 section IS the fp8 "
                         "pool64 kernel with no far args and `scf.if %mine`-guarded "
                         "stores, so a subset would leave the body reading the donor's "
                         "f16 arena (`@g_kv_offset`) for fp8 data.  Use --target generic "
                         "for single-adaptation arms.")
    header = header_variant(target)
    src_text = open(src, errors="strict").read()
    if "nofar" not in adapt and REF_LAUNCH not in src_text:
        raise ValueError(f"{src} cannot keep the far path: its ts2 signature has no "
                         f"%far_m/%far_l/%far_end, so the driver's `kernel.launch` passes "
                         f"15 args to an 18-arg ABI "
                         f"(`error [STRUCTURE/013]: 'argument' has 15 values but "
                         f"'kernel ABI argument' has 18` — measured on r_plain.llm). "
                         f"Use --adapt with nofar, or a source that declares the far "
                         f"buffers.")
    if "fp8" not in adapt and "@g_kv_offset(" not in src_text:
        raise ValueError(f"--adapt without fp8 keeps the donor's f16 K/V reads "
                         f"(@g_kv_offset), which {src} does not define")
    if target == "rdna3" and header not in src_text:
        raise ValueError(f"{src} does not declare `{header[:70]}` — nothing to rewrite")
    return header


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--ref", default=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                   "ref.llm"))
    ap.add_argument("--target", default="rdna3", choices=["rdna3", "generic"])
    ap.add_argument("--adapt", default="all",
                    help="all|none|csv of fp8,nofar,epi (default: all)")
    ap.add_argument("--expect-sha256", default=None)
    ap.add_argument("--expect-ref-sha256", default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    here = os.path.dirname(os.path.abspath(__file__))
    for p in (args.src, args.ref):
        if not os.path.isfile(p):
            return refuse(f"no such file: {p}")
    try:
        adapt = parse_adapt(args.adapt)
        header = check_combination(args.target, adapt, args.src)
    except ValueError as exc:
        return refuse(str(exc))
    adapt_label = ("all" if set(adapt) == set(ADAPT)
                   else ",".join(a for a in ADAPT if a in adapt) or "none")
    src_sha = sha256(args.src)
    if args.expect_sha256 and src_sha != args.expect_sha256:
        return refuse(f"{args.src} sha256 {src_sha} != expected {args.expect_sha256}")
    ref_sha = sha256(args.ref)
    if args.expect_ref_sha256 and ref_sha != args.expect_ref_sha256:
        return refuse(f"{args.ref} sha256 {ref_sha} != expected {args.expect_ref_sha256}")

    src_lines = read(args.src)
    try:
        s0, s1 = region(src_lines, KERNEL_NAME, args.src)
    except ValueError as exc:
        return refuse(str(exc))
    cur = src_lines[s0:s1 + 1]
    marks = [n for n, l in enumerate(cur) if MARKER_RE.match(l)]
    if marks:
        return refuse(f"{args.src} is already an arm D build (marker at line "
                      f"{s0 + marks[0] + 1}); refusing to patch twice")
    cur_sha = hashlib.sha256("\n".join(cur).encode()).hexdigest()
    known_path = os.path.join(here, "known.json")
    if os.path.isfile(known_path):
        want = json.load(open(known_path)).get("arm_a_ts2_region_sha256")
        if want and cur_sha != want:
            return refuse(f"the ts2 region of {args.src} hashes to {cur_sha}, which is "
                          f"neither arm A ({want}) nor an arm D build: refusing to patch "
                          f"an unrecognised kernel")
    if cur.count(REF_LAUNCH_NOFAR) != 1:
        return refuse(f"{args.src}: its launch signature is not the donor's minus the "
                      f"three far buffers — the two programs disagree about ts2's args")
    if cur.count(OURS_POS_BYTES) != 1 or cur.count(OURS_KEY_LOW) != 1:
        return refuse(f"{args.src}: %pos_bytes / %key_low are not the expected fp8 text")

    donor = read(args.ref)
    try:
        d0, d1 = region(donor, KERNEL_NAME, args.ref)
        marker = MARKER_TMPL.format(ref=os.path.basename(args.ref), target=args.target,
                                    adapt=adapt_label)
        body, edits = build_d_body(donor[d0:d1 + 1], header, marker, adapt)
    except ValueError as exc:
        return refuse(str(exc))

    if body[2:8] != src_lines[s0 + 1:s0 + 7]:
        return refuse("the arm D body's header block (constants + kernel.launch.config) "
                      "differs from the source program's — refusing")
    out_lines = src_lines[:s0] + body + src_lines[s1 + 1:]
    if out_lines[:s0] != src_lines[:s0] or out_lines[s0 + len(body):] != src_lines[s1 + 1:]:
        return refuse("lines outside the g_ink_attention_flash2_ts2 region would change")

    text = "\n".join(out_lines)
    if not args.dry_run:
        with open(args.dst, "w") as fh:
            fh.write(text)

    print(f"# src   {args.src}  sha256 {src_sha}  ({len(src_lines)} lines)")
    print(f"# ref   {args.ref}  sha256 {ref_sha}  ({len(donor)} lines)")
    print(f"# src ts2 region L{s0 + 1}..L{s1 + 1}  ({len(cur)} lines)  sha256 {cur_sha}")
    print(f"# dst target={args.target} adapt={adapt_label}  region {len(body)} lines")
    for line, old_n, new_n, what in edits:
        print(f"  L{line}: {old_n} -> {new_n}  {what}")
    if args.dry_run:
        print(f"# {args.dst}  (dry run, not written)")
    else:
        print(f"# {args.dst}  sha256 {sha256(args.dst)}  ({len(out_lines)} lines, "
              f"{os.path.getsize(args.dst)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
