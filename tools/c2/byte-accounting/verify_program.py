#!/usr/bin/env python3
"""Re-derive the accounting model's constants from the deployed program.

Parses `evidence/programs/llm.v0.1.2-deployed.loom`:
  * every command.parameter view inside @llm_advance (unique names/sizes)
  * the 48-visit order (via ffn_gate_up_exps declarations)
  * which visits are full-attention (g_ink_attn_split launches) vs SWA
  * the per-token global scratch allocas
and asserts each matches the value baked into account.py.

Usage: python3 account.py --verify-program <program.loom>
       python3 verify_program.py <program.loom>
"""
from __future__ import annotations

import re
import sys

import account


def _view_bytes(spec: str) -> int:
    total = 1
    rest = spec
    while True:
        m = re.match(r"(\d+)x(.+)$", rest)
        if not m:
            break
        total *= int(m.group(1))
        rest = m.group(2)
    elem = {"xi8": 1, "ui8": 1, "i8": 1, "f8E4M3": 1, "f8E5M2": 1, "f8": 1,
            "xi16": 2, "ui16": 2, "f16": 2, "bf16": 2,
            "xi32": 4, "f32": 4, "i32": 4, "xi64": 8, "f64": 8}
    return total * elem[rest]


def _advance_lines(lines: list[str]):
    start = end = None
    for i, l in enumerate(lines):
        if l.startswith("command.def public target(@device) @llm_advance()"):
            start = i
        elif start is not None and end is None and i > start \
                and l.startswith("command.def public target(@device) @llm_verify()"):
            end = i
            break
    if start is None or end is None:
        raise RuntimeError("@llm_advance not found")
    return lines[start:end]


def verify(path: str) -> int:
    lines = open(path).read().split("\n")
    adv = _advance_lines(lines)
    failures: list[str] = []

    def check(label: str, got, want=None):
        ok = (got is True) if want is None else (got == want)
        print(f"  [{'ok' if ok else 'FAIL'}] {label}: {got}"
              + ("" if ok else f"  (expected {want})"))
        if not ok:
            failures.append(label)

    # 1. unique block dense + expert banks
    pat = re.compile(r'command\.parameter\s+%\w+,\s*"([^"]+)"\s*:\s*view<([^>]+)>')
    dense: dict[int, dict[str, int]] = {}
    experts: dict[int, dict[str, int]] = {}
    nonblk: dict[str, int] = {}
    for l in adv:
        for m in pat.finditer(l):
            name, spec = m.group(1), m.group(2)
            size = _view_bytes(spec)
            mb = re.match(r"blk\.(\d+)\.(.*)$", name)
            if mb:
                b, rest = int(mb.group(1)), mb.group(2)
                (experts if rest.startswith(("ffn_down_exps", "ffn_gate_up_exps"))
                 else dense).setdefault(b, {})[rest] = size
            else:
                nonblk[name] = size

    for b in range(24):
        check(f"blk.{b} dense", sum(dense.get(b, {}).values()),
              account.BLOCK_DENSE[b])
        check(f"blk.{b} expert bank", sum(experts.get(b, {}).values()),
              account.BLOCK_EXPERT_BANK[b])
    for n, s in sorted(nonblk.items()):
        if n in ("token_embd.weight",):
            check(f"{n} (table)", s, 492_106_752)
        else:
            check(n, s, account.STEP_WEIGHTS.get(n))

    # 2. visit order + full-attention visits
    moe_ln = [i for i, l in enumerate(adv)
              if re.search(r'"blk\.\d+\.ffn_gate_up_exps\.weight"', l)]
    full_ln = [i for i, l in enumerate(adv)
               if re.search(r"kernel\.launch @g_ink_attn_split\[", l)]

    def visit_of(ln: int) -> int:
        n = 0
        for m in moe_ln:
            if m < ln:
                n += 1
            else:
                break
        return n

    blocks = []
    for ln in moe_ln:
        m = re.search(r'"blk\.(\d+)\.ffn_gate_up_exps\.weight"', adv[ln])
        blocks.append(int(m.group(1)))
    check("48 visits", len(blocks), 48)
    check("visit->block map", blocks, account.VISIT_BLOCK)
    check("full visits", [visit_of(ln) for ln in full_ln],
          sorted(account.FULL_VISIT_IDX))

    # 3. per-token scratch allocas: resolve each buffer's size expression
    #    (index.constant / index.scale over %t, %t_dec, %cN, const-vars)
    #    and compare to the model's inventory.
    advtxt = "\n".join(adv)
    consts: dict[str, int] = {}
    scales: dict[str, tuple[str, str]] = {}
    for m in re.finditer(r"%(\w+)\s*=\s*index\.constant\s+(\d+)\s*:", advtxt):
        consts[m.group(1)] = int(m.group(2))
    for m in re.finditer(
            r"%(\w+)\s*=\s*index\.(?:scale|mul)\s+%(\w+),\s*%(\w+)\s*:",
            advtxt):
        scales[m.group(1)] = (m.group(2), m.group(3))

    def eval_size(var: str, depth: int = 0):
        """Return (fixed, per_token) byte contribution of a size var."""
        if depth > 8:
            raise RuntimeError(f"size chain too deep: {var}")
        if var in consts:
            return consts[var], 0
        if var in ("t", "t_dec"):
            return 0, 1
        m = re.match(r"c(\d+)$", var)
        if m:
            return int(m.group(1)), 0
        if var in scales:
            a, b = scales[var]
            af, at = eval_size(a, depth + 1)
            bf, bt = eval_size(b, depth + 1)
            return af * bf, af * bt + at * bf
        raise KeyError(var)

    want_sizes = {
        "x": 9216, "h": 9216, "hk": 9216, "hv": 9216, "y": 9216, "y2": 9216,
        "ffn_inp": 9216, "ctrl_out0": 9216, "ctrl_out1": 9216,
        "ctrl_out2": 9216, "bank_last": 9216,
        "blk_bank": 8 * 9216, "mix_out": 3 * 9216,
        "msg_attn": 18432, "msg_kv": 18432, "cat": 18432, "z_buf": 256,
        "q": 12288, "gate": 12288, "att": 12288,
        "k_raw": 4096, "v_raw": 4096, "k_conv": 4096, "v_conv": 4096,
        "r_buf": 1536, "sink_buf": 96, "dyn_k": 128, "dyn_v": 128,
        "pm": 24576, "pl": 24576, "po": 3145728, "cmb_a": 49152,
        "cmb_ml": 768, "flash_tiles": 4, "fallback_list": 4,
        "h16": 4608, "h16q": 4608, "hk16": 4608, "hk16q": 4608,
        "hv16": 4608, "hv16q": 4608,
        "s_h": 8, "s_hk": 8, "s_hv": 8, "s_att": 8, "s_cat": 8,
        "att16": 6144, "att16q": 6144, "cat16": 9216, "info": 16,
        "ids": 32, "wts": 32, "act": 36864, "actq": 36864, "ys": 73728,
        "pos": 32, "rlogits": 512,
    }
    # per-step constant (non-scaling) scratch the model folds into SCRATCH_CONST
    # (tile_info/rowmap also live there but scale with max_tiles, left as a
    # documented ~34 KB residual at t<=8)
    want_const = {
        "grp_exp": 512, "grp_cnt": 512, "grp_act": 32768,
        "fallback_count": 256,
    }
    bad = []
    for name, want in {**want_sizes, **want_const}.items():
        am = re.search(
            rf"%{re.escape(name)}\s*=\s*buffer\.alloca<global>\s+"
            rf"align\(\d+\)\s+%(\w+)\s*:", advtxt)
        if not am:
            bad.append((name, "alloca not found", want))
            continue
        try:
            fixed, pertok = eval_size(am.group(1))
        except KeyError as e:
            bad.append((name, f"unresolved {e}", want))
            continue
        if name in want_const:
            if fixed != want or pertok != 0:
                bad.append((name, (fixed, pertok), want))
        else:
            if fixed != 0 or pertok != want:
                bad.append((name, (fixed, pertok), want))
    for name, got, want in bad:
        print(f"  [FAIL] scratch {name}: got {got}, expected {want}")
        failures.append(f"scratch {name}")
    if not bad:
        got_total = sum(want_sizes.values())
        ok = got_total == account.SCRATCH_PER_TOKEN
        print(f"  [{'ok' if ok else 'FAIL'}] per-token scratch total: "
              f"{got_total:,} B across {len(want_sizes)} buffers vs model "
              f"{account.SCRATCH_PER_TOKEN:,}")
        if not ok:
            failures.append("scratch total")

    # 5. recurrent-state (sconv) kernel sequence: state view sizes and the
    #    four per-slot histories (K, V c1024 + AP, FP c2304) in @llm_advance
    adv_txt = "\n".join(adv)
    # decode branch constants
    check("%gemm = t >= 64 (decode never takes the gemm sconv path)",
          re.search(r"%gemm\s*=\s*index\.cmp\s+uge,\s*%t,\s*%c64\s*:", adv_txt) is not None)
    check("%single = t == 1",
          re.search(r"%single\s*=\s*index\.cmp\s+eq,\s*%t,\s*%c1\s*:", adv_txt) is not None)
    # sconv state sizes seen in the kernels
    def kernel_view(name, n=1):
        start = None
        for i, l in enumerate(lines):
            if l.startswith(f'kernel.def export("{name}")'):
                start = i
                break
        if start is None:
            return None
        end = len(lines)
        for j in range(start + 1, len(lines)):
            if lines[j].startswith(("kernel.def", "command.def", "func.def")):
                end = j
                break
        body = "\n".join(lines[start:end])
        views = re.findall(
            r'buffer\.view\s+%arena\[[^\]]+\]\s*:\s*buffer\s*->\s*view<([^>]+)>',
            body)
        return views[:n]
    check("sconv1_swa_kv_prep_store K/V state views (3x1024 f32)",
          kernel_view("g_ink_sconv1_swa_kv_prep_store", 2),
          ["3x8x32x4xf32", "3x8x32x4xf32"])
    check("sconv_commit_c2304 state view (3x2304 f32)",
          (kernel_view("g_ink_sconv_commit_c2304") or [None])[0],
          "3x2304xf32")
    # both c2304 histories (off_ap and off_fp) are committed per visit
    n_ap = len(re.findall(r'%off_ap\s*[,)]', adv_txt))
    n_fp = len(re.findall(r'%off_fp\s*[,)]', adv_txt))
    check("off_ap (attn-post) c2304 state used per visit", n_ap > 48)
    check("off_fp (ffn-post) c2304 state used per visit", n_fp > 48)
    check("sconv1 (t==1 fused) K/V state update kernel present",
          "g_ink_sconv1_swa_kv_prep_store" in adv_txt)
    check("commit_kv_c1024 (t>1 K/V state commit) present",
          "g_ink_sconv_commit_kv_c1024" in adv_txt)

    # 6. grand unique footprint == 16.1910 GiB (full program weights,
    #    incl. the complete token_embd table that ships in the package)
    uniq = (sum(sum(v.values()) for v in dense.values())
            + sum(sum(v.values()) for v in experts.values())
            + sum(nonblk.values()))
    check("unique decode-step weights (B)", uniq, 17_384_949_152)
    check("unique decode-step weights (GiB)", f"{uniq/2**30:.4f}", "16.1910")

    if failures:
        print(f"\nVERIFY FAILED: {len(failures)} check(s): {failures}")
        return 1
    print("\nVERIFY PASSED: all constants match the deployed program")
    return 0


if __name__ == "__main__":
    sys.exit(verify(sys.argv[1] if len(sys.argv) > 1 else
                    "evidence/programs/llm.v0.1.2-deployed.loom"))
