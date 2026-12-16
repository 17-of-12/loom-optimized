#!/usr/bin/env python3
"""Lane W15-C — L0 static arena-constant cross-check (fail-closed).

Question this gate answers: does every arena/layout constant literal in
hooks_attn / hooks_mix / hooks_experts / config / storage agree with the
@inkling.* geometry of record in config.loom?  This is the cross-file check
W2-D's A4 lacked (W14-A REPORT: "L0 should add a cross-file arena-layout
check (hooks_mix / hooks_experts / hooks_attn)"); the W14-A bug was exactly a
mismatch of this class: config.loom said conv_origin = 83886080 (fp8) while
five reader-side literals in hooks_mix/hooks_experts still said 167772160
(the f16 ring_bytes).

Rules (any failure -> exit 1, every failing site named):
  C  config identities: conv_bytes == visits*conv_visit_bytes;
     slot_bytes == ring_bytes + conv_bytes; conv_origin == ring_bytes
     (the storage.loom:12 comment defines the layout as "conv state of 48
     visits at ring_bytes + visit * 79872", i.e. conv region starts at
     ring_bytes; both trees of record satisfy conv_origin == ring_bytes).
  G  geometry pin: the tree must carry the W2-D fp8 arena geometry of record
     (CHANGES.md: kv_token_bytes 2048, conv_origin/ring_bytes 83886080,
     slot_bytes 87719936).  A tree with f16 geometry fails here -- the gate
     is for the fp8 reference tree, not for any internally-consistent tree.
  K  per-file literal table: every integer literal >= 256 on a
     `<index|scalar>.constant` line of the four consumer files must be
     classified in TABLE with the exact occurrence count, and every arena
     family occurrence must equal the config-derived expected value.
  L  legacy absence: no f16-geometry literal (167772160, 171606016, 4194304,
     262144, 32768) may appear in any consumer file.
  V  coverage: an unclassified literal >= 256 fails closed (a new or altered
     constant without a table entry breaks the gate).

Negative control (expected FAIL): the unpatched fp8 tree -- hooks_mix has
167772160 x4 and hooks_experts x1 instead of conv_origin.
Positive control (expected PASS): the W15-C fixed tree (5-line fix applied;
hooks files byte-identical to the W14-A device-verified patch).

Usage: l0_arena_constants.py [--tree DIR] [--json]
"""
import argparse
import json
import re
import sys

CFG_DEF = re.compile(r"config\.def\s+@inkling\.(\w+)\s*=\s*(\d+)\s*:\s*index")
CONST_DEF = re.compile(r"(?:index|scalar)\.constant\s+(\d+)\s*:\s*(\w+)")
THRESHOLD = 256

# f16-geometry literals that must never appear in an fp8 tree (W2-D CHANGES.md
# before-column). 4096 is deliberately absent: it collides with weight view
# sizes and is caught per-family instead (kv stride family expects 2048).
LEGACY = {167772160: "f16 ring_bytes / conv_origin",
          171606016: "f16 slot_bytes",
          4194304: "f16 local-ring stride (4096*1024)",
          262144: "f16 page_bytes (4096*64)",
          32768: "f16 pool token stride (4096*8)"}

# Geometry pin of record (W2-D CHANGES.md after-column, fp8 e4m3 KV).
GEOM_PIN = {"kv_token_bytes": 2048, "conv_origin": 83886080,
            "ring_bytes": 83886080, "slot_bytes": 87719936}

# Per-file table: literal -> (expected_count, derivation).
# "family" literals name the f16 value they replace; the occurrence must equal
# the config-derived value, so a stale f16 literal fails both K and L.
TABLE = {
    "program/dispatch/hooks_attn.loom": {
        2048: (2, "kv global plane stride = @inkling.kv_token_bytes (f16 was 4096)"),
        2097152: (2, "local-ring stride = @inkling.window * @inkling.kv_token_bytes (f16 was 4194304)"),
        79872: (2, "= @inkling.conv_visit_bytes"),
        83886080: (2, "= @inkling.conv_origin (f16 was 167772160)"),
        13056: (1, "split-partial scratch stride = @inkling.heads * 136 * 4 B; 136 = per-split-head "
                   "partial words (attn_merge.loom:15 c136, attn_tile.loom:228); scratch, not arena; "
                   "invariant across the fp8 port"),
    },
    "program/dispatch/hooks_mix.loom": {
        79872: (4, "= @inkling.conv_visit_bytes"),
        83886080: (4, "= @inkling.conv_origin (f16 was 167772160) -- W14-A fix sites 67,132,150,189"),
        2304: (6, "= @inkling.hidden"),
        4352: (2, "conv_res site (ffn); = 2048 + @inkling.hidden; port-invariant "
                  "(hooks_mix.loom is not a W2-D port file; identical bytes f16/fp8)"),
        2048: (2, "conv_res site (attn); port-invariant"),
        36864: (2, "= 16 * @inkling.hidden (loop-ctrl msg scratch)"),
        4608: (2, "= 2 * @inkling.hidden (loop-ctrl state width)"),
        256: (2, "ctrl part/z scratch stride (structural)"),
    },
    "program/dispatch/hooks_experts.loom": {
        2304: (2, "= @inkling.hidden"),
        9216: (1, "= @inkling.experts_used * @inkling.expert_hidden (8*1152, expert act bytes)"),
        4352: (1, "conv_res_combine site (ffn); = 2048 + @inkling.hidden; port-invariant"),
        79872: (1, "= @inkling.conv_visit_bytes"),
        83886080: (1, "= @inkling.conv_origin (f16 was 167772160) -- W14-A fix site 100"),
        264: (1, "allocation struct bytes (storage.loom allocation_bytes; 11 slots * 24 B)"),
    },
    "program/storage.loom": {
        16384: (1, "pool token stride = planes * plane_token_bytes, planes == @inkling.kv_heads "
                   "(f16 was 32768)"),
        131072: (1, "= @inkling.page_tokens * @inkling.kv_token_bytes (f16 was 262144)"),
        2048: (2, "= @inkling.kv_token_bytes (plane_token_bytes, token_bytes; f16 was 4096)"),
        87719936: (1, "= @inkling.slot_bytes (recurrent region per row; f16 was 171606016)"),
        264: (1, "allocation struct bytes"),
        256: (2, "recurrent_origin / progress_extent (structural)"),
    },
}
# literals whose f16 legacy value belongs to a table family (for the L rule context)
FAMILY_LEGACY = {83886080: 167772160, 2048: 4096, 2097152: 4194304,
                 16384: 32768, 131072: 262144, 87719936: 171606016}


def read_lines(path):
    out = []
    for raw in open(path):
        out.append(raw.split("//", 1)[0])  # strip comments (no // inside strings in these files)
    return out


def scan_constants(path):
    """[(line_no, value)] for every <index|scalar>.constant integer def."""
    found = []
    for i, line in enumerate(read_lines(path), 1):
        for m in CONST_DEF.finditer(line):
            found.append((i, int(m.group(1))))
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree", default=".")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    tree = args.tree.rstrip("/")
    errors = []
    notes = []
    result = {"tree": tree, "rules": {}}

    # ---- config.loom: parse @inkling.* defs --------------------------------
    cfg = {}
    for i, line in enumerate(read_lines(f"{tree}/program/config.loom"), 1):
        m = CFG_DEF.search(line)
        if m:
            cfg[m.group(1)] = int(m.group(2))
    need = {"visits", "hidden", "heads", "kv_heads", "experts_used", "expert_hidden",
            "window", "page_tokens", "kv_token_bytes", "conv_visit_bytes", "conv_bytes",
            "conv_origin", "ring_bytes", "slot_bytes"}
    missing = need - set(cfg)
    if missing:
        errors.append(f"C: config.loom missing @inkling defs: {sorted(missing)}")

    # ---- rule C: identities --------------------------------------------------
    c_checks = []
    if "conv_bytes" in cfg and "visits" in cfg and "conv_visit_bytes" in cfg:
        ok = cfg["conv_bytes"] == cfg["visits"] * cfg["conv_visit_bytes"]
        c_checks.append(("conv_bytes == visits*conv_visit_bytes",
                         f"{cfg['conv_bytes']} == {cfg['visits']}*{cfg['conv_visit_bytes']}", ok))
    if "slot_bytes" in cfg and "ring_bytes" in cfg and "conv_bytes" in cfg:
        ok = cfg["slot_bytes"] == cfg["ring_bytes"] + cfg["conv_bytes"]
        c_checks.append(("slot_bytes == ring_bytes+conv_bytes",
                         f"{cfg['slot_bytes']} == {cfg['ring_bytes']}+{cfg['conv_bytes']}", ok))
    if "conv_origin" in cfg and "ring_bytes" in cfg:
        ok = cfg["conv_origin"] == cfg["ring_bytes"]
        c_checks.append(("conv_origin == ring_bytes (conv region starts at ring_bytes)",
                         f"{cfg['conv_origin']} == {cfg['ring_bytes']}", ok))
    for name, detail, ok in c_checks:
        if not ok:
            errors.append(f"C: identity FAILED: {name}: {detail}")
        else:
            notes.append(f"C: {name}: {detail} OK")
    result["rules"]["C_identities"] = {"checks": c_checks,
                                       "pass": all(ok for _, _, ok in c_checks)}

    # ---- rule G: fp8 geometry pin --------------------------------------------
    g_bad = {k: (cfg.get(k), v) for k, v in GEOM_PIN.items() if cfg.get(k) != v}
    if g_bad:
        errors.append("G: tree does not carry the fp8 arena geometry of record: " +
                      ", ".join(f"{k}={got} (want {want})" for k, (got, want) in g_bad.items()))
    result["rules"]["G_geometry_pin"] = {"pass": not g_bad, "mismatch": g_bad}

    # ---- rules K/L/V: consumer files ------------------------------------------
    # Per-file config-derivation map: literal -> expected value (None = no derivation).
    # NOTE the 2048 disambiguation: in hooks_attn it is the kv plane stride (tracks
    # @inkling.kv_token_bytes); in hooks_mix/hooks_experts it is the conv_res *site*
    # element offset (port-invariant, NOT tied to kv_token_bytes).
    def fam_for(rel, cfg):
        g = cfg.get
        if rel == "program/dispatch/hooks_attn.loom":
            return {83886080: g("conv_origin"), 79872: g("conv_visit_bytes"),
                    2048: g("kv_token_bytes"),
                    2097152: g("window", 0) * g("kv_token_bytes", 0),
                    13056: g("heads", 0) * 136 * 4}
        if rel == "program/dispatch/hooks_mix.loom":
            return {83886080: g("conv_origin"), 79872: g("conv_visit_bytes"),
                    2304: g("hidden"), 36864: 16 * g("hidden", 0), 4608: 2 * g("hidden", 0)}
        if rel == "program/dispatch/hooks_experts.loom":
            return {83886080: g("conv_origin"), 79872: g("conv_visit_bytes"),
                    2304: g("hidden"),
                    9216: g("experts_used", 0) * g("expert_hidden", 0)}
        if rel == "program/storage.loom":
            return {16384: g("kv_heads", 0) * g("kv_token_bytes", 0),
                    131072: g("page_tokens", 0) * g("kv_token_bytes", 0),
                    2048: g("kv_token_bytes"), 87719936: g("slot_bytes")}
        return {}

    per_file = {}
    for rel, table in TABLE.items():
        path = f"{tree}/{rel}"
        consts = scan_constants(path)
        counts = {}
        for _, v in consts:
            if v >= THRESHOLD:
                counts[v] = counts.get(v, 0) + 1
        f_err, f_notes = [], []
        # K: table coverage + counts
        for val, (want_n, deriv) in sorted(table.items()):
            got_n = counts.get(val, 0)
            if got_n != want_n:
                f_err.append(f"K: {rel}: literal {val} occurs {got_n}x, table expects {want_n}x ({deriv})")
        # V: no unclassified literals >= threshold
        for val in sorted(counts):
            if val not in table:
                f_err.append(f"V: {rel}: unclassified arena/layout literal {val} "
                             f"({counts[val]}x) >= {THRESHOLD} -- fail closed, add a justified table entry")
        # K: arena-family values must equal the config-derived expectation
        if cfg:
            for val, want_v in fam_for(rel, cfg).items():
                if val in counts:
                    if want_v is None:
                        f_err.append(f"K: {rel}: literal {val} has no config derivation available")
                    elif val != want_v:
                        f_err.append(f"K: {rel}: literal {val} != config-derived {want_v}")
        # L: legacy absence
        for _, v in consts:
            if v in LEGACY:
                f_err.append(f"L: {rel}: f16-geometry literal {v} present ({LEGACY[v]}) -- stale fp8-port constant")
        # storage-specific cross-values (planes literal, site arithmetic)
        if rel == "program/storage.loom":
            planes = None
            for line in read_lines(path):
                m = re.search(r"%planes\s*=\s*scalar\.constant\s+(\d+)", line)
                if m:
                    planes = int(m.group(1))
            if planes is None:
                f_err.append("K: storage.loom: %planes literal not found")
            elif cfg and planes != cfg.get("kv_heads"):
                f_err.append(f"K: storage.loom: planes={planes} != @inkling.kv_heads={cfg.get('kv_heads')}")
            else:
                f_notes.append(f"K: storage.loom: planes {planes} == @inkling.kv_heads OK")
            if 4352 in counts and cfg and 4352 != 2048 + cfg.get("hidden", 0):
                f_err.append(f"K: {rel}: site 4352 != 2048 + hidden")
        if rel in ("program/dispatch/hooks_mix.loom", "program/dispatch/hooks_experts.loom"):
            if 4352 in counts and cfg and 4352 != 2048 + cfg.get("hidden", 0):
                f_err.append(f"K: {rel}: site 4352 != 2048 + hidden ({2048 + cfg.get('hidden', 0)})")
        per_file[rel] = {"counts_ge_threshold": counts, "errors": f_err, "notes": f_notes}
        errors.extend(f_err)
        notes.extend(f_notes)
    result["rules"]["K_consistency"] = {"pass": not any(p["errors"] for p in per_file.values())}
    result["rules"]["L_legacy"] = {"pass": not any("L:" in e for p in per_file.values() for e in p["errors"])}
    result["rules"]["V_coverage"] = {"pass": not any("V:" in e for p in per_file.values() for e in p["errors"])}
    result["files"] = per_file

    verdict = "PASS" if not errors else "FAIL"
    result["verdict"] = verdict
    result["errors"] = errors
    if args.json:
        print(json.dumps(result, indent=1))
    else:
        for n in notes:
            print(f"  ok  {n}")
        for e in errors:
            print(f"  ERR {e}")
        print(f"L0 arena-constant cross-check [{tree}]: {verdict}"
              f" ({len(errors)} error(s), {len(notes)} ok)")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()