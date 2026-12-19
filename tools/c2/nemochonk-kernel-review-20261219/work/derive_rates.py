#!/usr/bin/env python3
"""Derive per-launch FLOPs / bytes / achieved rates for the NemoChonk hot chain.

Every shape below is *cited*, not guessed:
  * (K, N) per launch come from the weight-buffer byte sizes at the launch site in
    sources/nc_epoch.loom (a Q8_0 row of K elements is K/32*34 bytes, so N*rowbytes
    must equal the `view<...xi8>` size the epoch passes), cross-checked against
    params.json geometry in nemochonk-20261218/FACTS.md;
  * launch counts and per-launch durations come from the recorded profile exports
    nemochonk-profile-20261219/kernels-{32k,short}.json (4,3 decimals verbatim);
  * achieved rate = work / time. Two byte anchors are used and named where used:
    240 GB/s (measured GTT read anchor, docs/STRIX-HALO-DEPLOY.md:88-90 per the
    analysis record) and the model's own best Q8_0 GEMM rate (this script's output).

Nothing here is a counter measurement: a dispatch-events bundle carries none.
"""
import json
import pathlib

BASE = pathlib.Path("/home/user/projects/loom-optimized/tools/c2/nemochonk-kernel-review-20261219")
PROF = BASE.parent / "nemochonk-profile-20261219"
Q8_ROW = lambda k: (k // 32) * 34          # Q8_0 row bytes for K elements
T_CHUNK = 4096                             # prefill_capacity (model.json preset chat-1m)
N_CHUNKS = 12                              # 48016 = 11*4096 + 2960
TOK_TOTAL = 48016


def rows(name):
    d = json.load(open(PROF / name))
    return {r["name"]: r for r in d}


def rate(work_flop, work_bytes, total_ns, count):
    us = total_ns / count / 1e3
    t = total_ns / 1e9
    return {"launches": count, "us_per_launch": round(us, 1),
            "tflops": round(work_flop * count / t / 1e12, 1) if work_flop else None,
            "gbs": round(work_bytes * count / t / 1e9, 1) if work_bytes else None,
            "flop": work_flop, "bytes": work_bytes}


def main():
    k32 = rows("kernels-32k.json")
    ksh = rows("kernels-short.json")
    out = {"derives_from": {
        "profile": "tools/c2/nemochonk-profile-20261219/kernels-{32k,short}.json",
        "shapes": "sources/nc_epoch.loom launch sites (weight view<...xi8> sizes)",
        "q8_row_rule": "Q8_0 row = (K/32)*34 B",
        "tokens_per_chunk": T_CHUNK, "chunks": N_CHUNKS}, "prefill_32k": {}, "decode_short": {}}

    # ---- 32k prefill, per-launch work -------------------------------------
    def add(name, flop, byts, note):
        r = k32[name]
        d = rate(flop, byts, r["total"], r["count"])
        d["note"] = note
        d["share_of_32k_sum_pct"] = round(100 * r["total"] / sum(x["total"] for x in k32.values()), 1)
        out["prefill_32k"][name] = d

    # GDP qkvg: N = 3072(q)+9216(k)+4608(v)+1536(g) = 18432, K = 3072 (two panels of K64).
    # Weight views at nc_epoch.loom:1229: 10027008/30081024/15040512/5013504 = N_i*3264.
    N_QKVG, K_QKVG = 18432, 3072
    rt = T_CHUNK // 128                                   # 32 row tiles of 128 tokens
    add("nc_linear_q8_0_wmma_128x256_f16x_gdp_qkvg_f16_panelA_k64",
        T_CHUNK * N_QKVG * K_QKVG * 2, rt * N_QKVG * Q8_ROW(K_QKVG),
        "K/N from epoch :1229 weight views; weights re-read once per 128-row panel")

    # relu2: 32 launches/chunk = 28 shared-expert up (K=3072,N=4096) + 4 dense FFN up (N=12288)
    fl = T_CHUNK * (28 * 4096 + 4 * 12288) * 3072 * 2
    by = rt * (28 * 4096 + 4 * 12288) * Q8_ROW(3072)
    per = 32
    add("nc_linear_q8_0_wmma_128x256_f16x_relu2_f16_pad128_to_panel_k64",
        fl / per, by / per, "28x(K3072,N4096) + 4x(K3072,N12288) per chunk (epoch :1264...,:1351...)")

    # shdn_latup: one launch does both latent-up (K=768,N=3072) and shared-down (K=3072,N=4096)
    add("nc_linear_q8_0_wmma_128x256_f16x_shdn_latup_panelA_k64_f16out",
        T_CHUNK * (3072 * 768 + 4096 * 3072) * 2,
        rt * (3072 * Q8_ROW(768) + 4096 * Q8_ROW(3072)),
        "weight views 2506752 = 3072*816 (K768) and 13369344 = 4096*3264 (K3072), epoch :1772")

    # MoE prefill up/dn: rows = 4096 tokens x top-10 = 40,960 assignments;
    # w_up view 855638016 = 512 experts * 4096 * 408 (K=768); w_down = 512 * 768 * 2176 (K=4096)
    A = T_CHUNK * 10
    add("nc_moe_pf_up_tm128", A * 4096 * 768 * 2, 512 * 4096 * (768 // 32 * 17),
        "grid.y=max_tiles; rows packed per expert, 16-row sub-block guards (nc_moe_mxfp4_pf.loom:2530-2535)")
    add("nc_moe_pf_dn_tm128_f16ys", A * 768 * 4096 * 2, 512 * 768 * (4096 // 32 * 17),
        "MXFP4 block = 17 B / 32 values (nc_formats.loom:8)")

    # wide-residual fused norm: 3 streams f32 in+out, update f16 in, mix f16 out, per token
    # 3 streams f32 read + written, update f16 in; mix out is padded to 3136 f16
    # (nc_hc_fused.loom:2950 `view<[n_tokens]x3136xf16>`), so 86,144 B/token not 86,016.
    hc_bytes = 3072 * (3 * 4 * 2 + 2) + 3136 * 2
    print('hc bytes/token', hc_bytes, 'f16-stream variant', hc_bytes - 3*3072*4)
    add("nc_hc_write_read_norm_f16_pad128_u16", 0, T_CHUNK * hc_bytes,
        "streams view <[n]x3x3072xf32> read+written, update/mix f16 (nc_hc_fused.loom:2893-2905)")

    # ---- short decode, per-launch work ------------------------------------
    def adds(name, flop, byts, note):
        r = ksh[name]
        d = rate(flop, byts, r["total"], r["count"])
        d["note"] = note
        d["share_of_short_sum_pct"] = round(100 * r["total"] / sum(x["total"] for x in ksh.values()), 1)
        out["decode_short"][name] = d

    # decode MoE: one launch per layer, n_tokens in 1..4 (stage tags 101/104, nc_prepare.loom:671)
    # per token the up kernel reads top-10 experts' w_up in full: 10 * 4096 * 408 B.
    adds("nc_moe_mxfp4_up_act", None, 10 * 4096 * (768 // 32 * 17), "per token, 10 experts; n_tokens not recorded")
    adds("nc_moe_mxfp4_down_split", None, 10 * 768 * (4096 // 32 * 17), "per token, 10 experts")
    adds("nc_moe_mxfp4_down_split_r2", None, 10 * 768 * (4096 // 32 * 17), "same work, 2 channels/WG")

    print(json.dumps(out, indent=1))
    json.dump(out, open(BASE / "records" / "derived-rates.json", "w"), indent=1)

    # cross-check: the derived total GEMM work of the Q8_0 family vs its measured time
    q8 = ["nc_linear_q8_0_wmma_128x256_f16x_gdp_qkvg_f16_panelA_k64",
          "nc_linear_q8_0_wmma_128x256_f16x_relu2_f16_pad128_to_panel_k64",
          "nc_linear_q8_0_wmma_128x256_f16x_shdn_latup_panelA_k64_f16out"]
    f = sum(out["prefill_32k"][n]["flop"] * out["prefill_32k"][n]["launches"] for n in q8)
    t = sum(k32[n]["total"] for n in q8) / 1e9
    b = sum(out["prefill_32k"][n]["bytes"] * out["prefill_32k"][n]["launches"] for n in q8)
    print("\nQ8_0 GEMM family (qkvg+relu2+shdn_latup): %.1f TFLOP, %.1f GB, %.3f s -> %.1f TFLOP/s, %.1f GB/s"
          % (f / 1e12, b / 1e9, t, f / t / 1e12, b / t / 1e9))
    m = ["nc_moe_pf_up_tm128", "nc_moe_pf_dn_tm128_f16ys"]
    f2 = sum(out["prefill_32k"][n]["flop"] * out["prefill_32k"][n]["launches"] for n in m)
    t2 = sum(k32[n]["total"] for n in m) / 1e9
    b2 = sum(out["prefill_32k"][n]["bytes"] * out["prefill_32k"][n]["launches"] for n in m)
    print("MXFP4 MoE prefill pair: %.1f TFLOP, %.1f GB, %.3f s -> %.1f TFLOP/s, %.1f GB/s"
          % (f2 / 1e12, b2 / 1e9, t2, f2 / t2 / 1e12, b2 / t2 / 1e9))
    tot_t = sum(x["total"] for x in k32.values()) / 1e9
    print("32k recorded sum %.3f s; whole-capture GEMM work %.1f TFLOP" % (tot_t, (f + f2) / 1e12))


if __name__ == "__main__":
    main()