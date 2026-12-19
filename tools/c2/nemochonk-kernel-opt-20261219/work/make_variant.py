#!/usr/bin/env python3
"""C1 variant generator: f16 wide-residual streams in the 4 hc write_read_norm family kernels.

Fail-closed: aborts with a named error if any expected site count, name-uniqueness or
line-multiset invariant does not hold. Writes variants/nc_hc_fused.c1-f16streams.loom.

Edit per family kernel (19 sites each):
  1 view line   view<[%n_tokens]x3x3072xf32>  ->  view<[%n_tokens]x3x3072xf16>
  9 load lines  %sX_cY = vector.load ... -> vector<4xf32>
             becomes  %sX_h_cY = vector.load ... -> vector<4xf16>
                      %sX_cY   = vector.extf  %sX_h_cY : vector<4xf16> to vector<4xf32>
  9 store lines vector.store %nsX_cY ... : vector<4xf32>, view<...xf32>
             becomes  %nsX_h_cY = vector.fptrunc %nsX_cY : vector<4xf32> to vector<4xf16>
                      vector.store %nsX_h_cY ... : vector<4xf16>, view<...xf16>
All arithmetic (nc_hc_update3_v4 / nc_hc_mix3_v4 / nc_hc_dot4 / rmsnorm) stays f32:
the ONLY numeric change is that the persistent state is stored as f16 each visit.
"""
import hashlib
import re
import sys
import pathlib
from collections import Counter

BASE = pathlib.Path("/home/user/projects/loom-optimized/tools/c2/nemochonk-kernel-opt-20261219")
SRC = BASE / "sources" / "nc_hc_fused.loom"
OUT = BASE / "variants" / "nc_hc_fused.c1-f16streams.loom"
BASE_SHA = "8710b27216e00e5a9f90011cd7c204744d5b58ddf2dc1845a2a12cb1c3f251a8"

FAMILY = [
    "nc_hc_write_read_norm_f16_pad128_u16",
    "nc_hc_write_read_norm_f16_panel_k64_u16",
    "nc_hc_write_read_norm_dual_f16_panel_k64_u16",
    "nc_hc_write_read_norm_dual_dsa_f16_panel_k64_u16",
]

RE_VIEW = re.compile(
    r"^(\s*)%s_v = buffer\.view %streams\[%o0\w*\] : buffer -> view<\[%n_tokens\]x3x3072xf32>\s*$")
RE_LOAD = re.compile(
    r"^(\s*)%(s[012])_c(\d) = vector\.load %s_v\[%tok, %c(\d), %d(\d)\] : "
    r"view<\[%n_tokens\]x3x3072xf32> -> vector<4xf32>\s*$")
RE_STORE = re.compile(
    r"^(\s*)vector\.store %(ns[012])_c(\d), %s_v\[%tok, %c(\d), %d(\d)\] : "
    r"vector<4xf32>, view<\[%n_tokens\]x3x3072xf32>\s*$")

HEADER = [
    "// C1-VARIANT nemochonk-kernel-opt-20261219: streams viewed as F16 in the 4 family\n",
    "// kernels below (76 sites); all arithmetic stays f32; base sha256 " + BASE_SHA + "\n",
]


def die(msg):
    print("FATAL: " + msg, file=sys.stderr)
    sys.exit(1)


def rewrite_body(body, name):
    """Return (new_body, counts). Fail-closed on site counts."""
    n_view = n_load = n_store = 0
    new_body = []
    for ln in body:
        m = RE_VIEW.match(ln)
        if m:
            new_body.append(m.group(1) + "%s_v = buffer.view %streams[%o0] : buffer -> "
                                 "view<[%n_tokens]x3x3072xf16>\n")
            n_view += 1
            continue
        m = RE_LOAD.match(ln)
        if m:
            ind, s, cy, c, d = m.groups()
            new_body.append(
                f"{ind}%{s}_h_c{cy} = vector.load %s_v[%tok, %c{c}, %d{d}] : "
                f"view<[%n_tokens]x3x3072xf16> -> vector<4xf16>\n")
            new_body.append(
                f"{ind}%{s}_c{cy} = vector.extf %{s}_h_c{cy} : vector<4xf16> "
                f"to vector<4xf32>\n")
            n_load += 1
            continue
        m = RE_STORE.match(ln)
        if m:
            ind, ns, cy, c, d = m.groups()
            new_body.append(
                f"{ind}%{ns}_h_c{cy} = vector.fptrunc %{ns}_c{cy} : vector<4xf32> "
                f"to vector<4xf16>\n")
            new_body.append(
                f"{ind}vector.store %{ns}_h_c{cy}, %s_v[%tok, %c{c}, %d{d}] : "
                f"vector<4xf16>, view<[%n_tokens]x3x3072xf16>\n")
            n_store += 1
            continue
        new_body.append(ln)
    if (n_view, n_load, n_store) != (1, 9, 9):
        die(f"{name}: site counts ({n_view} view, {n_load} load, {n_store} store) != (1, 9, 9)")
    if "x3x3072xf32" in "".join(new_body):
        die(f"{name}: residual x3x3072xf32 sites remain after edit")
    return new_body, (n_view, n_load, n_store)


def main():
    sha = hashlib.sha256(SRC.read_bytes()).hexdigest()
    if sha != BASE_SHA:
        die(f"source sha mismatch: {sha} != {BASE_SHA}")

    lines = SRC.read_text().splitlines(keepends=True)
    starts = [(i, l) for i, l in enumerate(lines) if l.startswith("kernel.def")]
    bodies = {}
    for idx, (i, l) in enumerate(starts):
        end = starts[idx + 1][0] if idx + 1 < len(starts) else len(lines)
        name = re.search(r"@(\w+)\(", l).group(1)
        bodies[name] = (i, end)

    result = list(HEADER)
    pos = 0
    for name in FAMILY:
        if name not in bodies:
            die(f"kernel not found: {name}")
        i, end = bodies[name]
        body = lines[i:end]
        if sum(x.count("x3x3072xf32") for x in body) != 19:
            die(f"{name}: base body x3x3072xf32 count != 19")
        for pat in (r"%s[012]_h_c\d", r"%ns[012]_h_c\d"):
            if re.search(pat, "".join(body)):
                die(f"{name}: _h_ name collision pre-existing in base body")
        new_body, counts = rewrite_body(body, name)
        result.extend(lines[pos:i])
        result.extend(new_body)
        pos = end
        print(f"  {name}: {counts[0]} view + {counts[1]} load + {counts[2]} store rewritten")
    result.extend(lines[pos:])

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("".join(result))

    # ---- post-checks on the written file ----
    vlines = OUT.read_text().splitlines(keepends=True)
    total_f32 = sum(x.count("x3x3072xf32") for x in vlines)
    total_f16 = sum(x.count("x3x3072xf16") for x in vlines)
    if total_f32 != 372 - 76:
        die(f"variant file: residual x3x3072xf32 = {total_f32}, expected {372 - 76}")
    if total_f16 != 76:
        die(f"variant file: x3x3072xf16 = {total_f16}, expected 76")

    # strict line-multiset check: variant == base + HEADER + per-kernel line swaps
    cb, cv = Counter(lines), Counter(vlines)
    expected_delta = Counter()
    expected_delta[HEADER[0]] = 1
    expected_delta[HEADER[1]] = 1
    for name in FAMILY:
        i, end = bodies[name]
        for ln in lines[i:end]:
            if RE_VIEW.match(ln) or RE_LOAD.match(ln) or RE_STORE.match(ln):
                expected_delta[ln] -= 1
        new_body, _ = rewrite_body(lines[i:end], name)
        for ln in new_body:
            if RE_VIEW.match(ln) or "_h_c" in ln or "x3x3072xf16" in ln:
                expected_delta[ln] += 1
    # collapse: delta lines that appear in both removed and added sets cancel per line text
    diff = cv - cb
    neg = cb - cv
    for k, v in diff.items():
        if expected_delta.get(k, 0) != v:
            die(f"variant file: unexpected added/changed line {k.strip()[:90]!r}: {v} != "
                f"expected {expected_delta.get(k, 0)}")
    for k, v in neg.items():
        if -expected_delta.get(k, 0) != v:
            die(f"variant file: unexpected removed line {k.strip()[:90]!r}: {v} != "
                f"expected {-expected_delta.get(k, 0)}")
    # every expected positive delta must be present
    for k, v in expected_delta.items():
        if v > 0 and cv[k] - cb[k] != v:
            die(f"variant file: expected +{v} of {k.strip()[:90]!r}")

    print(f"OK: wrote {OUT}")
    print(f"    x3x3072xf32 remaining (other 17 kernels): {total_f32}")
    print(f"    x3x3072xf16 sites (variant kernels): {total_f16}")
    print(f"    variant sha256: {hashlib.sha256(OUT.read_bytes()).hexdigest()}")
    print(f"    variant bytes: {OUT.stat().st_size}")


if __name__ == "__main__":
    main()