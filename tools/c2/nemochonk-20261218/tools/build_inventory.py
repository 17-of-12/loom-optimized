#!/usr/bin/env python3
"""Build records/model-inventory.json for nemochonk-20261218.

Inputs (all hash-verified or parsed from actual file headers):
  docs/consolidated.safetensors.index.json  (sha1 matches HF blob d87754a3...)
  records/headers/.hdr{1..4}.json           (parsed from safetensors headers on strix)
  records/sha256.txt                        (sha256sum output on strix, post-download)
  records/hf_etags.txt                      (curl -sI x-linked-etag per file)
Output: records/model-inventory.json
"""
import json, collections, re, os, sys, datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
idx = json.load(open(f"{BASE}/docs/consolidated.safetensors.index.json"))
wm = idx["weight_map"]
hdrs = [json.load(open(f"{BASE}/records/headers/.hdr{i}.json")) for i in (1, 2, 3, 4)]

# ---- sha256 + etag tables -------------------------------------------------
sha = {}
for line in open(f"{BASE}/records/sha256.txt"):
    h, _, f = line.strip().partition("  ")
    sha[f.lstrip("*")] = h
etag = {}
for line in open(f"{BASE}/records/hf_etags.txt"):
    f, _, rest = line.strip().partition(" | ")
    size, _, et = rest.partition(" | ")
    etag[f] = (int(size), et)
gitsha1 = {}
for line in open(f"{BASE}/records/git_blob_sha1.txt"):
    f, _, h = line.strip().partition(" ")
    gitsha1[f] = h

EXPECTED = {  # from HF API ?blobs=true (FACTS.md)
    "consolidated-00001-of-00004.safetensors": 19998636842,
    "consolidated-00002-of-00004.safetensors": 19978548978,
    "consolidated-00003-of-00004.safetensors": 19998712196,
    "consolidated-00004-of-00004.safetensors": 3314684526,
    "consolidated.safetensors.index.json": 5169469,
    "tekken.json": 33528416,
    "params.json": 3908,
    "README.md": 15278,
    "LICENSE.md": 3010,
    ".gitattributes": 1567,
}
files = []
all_ok = True
for name, exp_size in sorted(EXPECTED.items()):
    et_size, et = etag.get(name, (None, None))
    rec = {
        "name": name,
        "hf_api_size": exp_size,
        "head_content_length": et_size,
        "sha256_computed_on_strix": sha.get(name),
    }
    if len(et or "") == 64:
        rec["expected_sha256_x_linked_etag"] = et
        rec["sha256_match"] = (sha.get(name) == et)
    else:
        rec["expected_sha1_git_blob_x_linked_etag"] = et
        rec["git_blob_sha1_computed_on_strix"] = gitsha1.get(name)
        rec["git_blob_sha1_match"] = gitsha1.get(name) == et
        rec["sha256_match"] = None  # xet etag is sha1 for non-xet files; verified via git blob sha1
    ok = rec["hf_api_size"] == et_size and (rec["sha256_match"] is not False) \
        and (rec.get("git_blob_sha1_match", True) is not False)
    rec["size_match"] = exp_size == et_size
    rec["verified"] = ok
    all_ok = all_ok and ok
    files.append(rec)

# ---- dtype / byte histograms from headers ---------------------------------
dtype_hist = collections.Counter()
bytes_by_dtype = collections.Counter()
for h in hdrs:
    dtype_hist.update(h["dtype_histogram"])
    for dt, b in h["bytes_by_dtype"].items():
        bytes_by_dtype[dt] += b
n_tensors_total = sum(h["n_tensors"] for h in hdrs)

# merge shape hists
shape_hist = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
for h in hdrs:
    for skel, dts in h["skeleton_shape_hist"].items():
        for dt, shapes in dts.items():
            for sh, c in shapes.items():
                shape_hist[skel][dt][sh] += c
skeleton_table = {}
for skel in sorted(shape_hist):
    rows = []
    for dt in sorted(shape_hist[skel]):
        for sh, c in sorted(shape_hist[skel][dt].items()):
            rows.append({"dtype": dt, "shape": json.loads(sh), "count": c})
    skeleton_table[skel] = rows

# ---- layer mapping from hybrid pattern ------------------------------------
params = json.load(open(f"{BASE}/docs/params.json"))
pat = params["hybrid_layer_pattern"]
sharing = params["dsa"]["sharing"].split(",")
present = sorted({int(m.group(1)) for k in wm for m in [re.match(r"layers\.(\d+)\.", k)] if m})
layers = collections.defaultdict(set)
for k in wm:
    m = re.match(r"layers\.(\d+)\.(.+)", k)
    if m:
        layers[int(m.group(1))].add(m.group(2))
gdn = [i for i in sorted(layers) if any("conv1d" in x for x in layers[i])]
dsa = [i for i in sorted(layers) if any("indexer" in x for x in layers[i])]
moe = [i for i in sorted(layers) if "gate.weight" in layers[i]]
dense_ffn = [i for i in sorted(layers) if not any(x.startswith("attention.") for x in layers[i])]
m_pos = [i for i, c in enumerate(pat) if c == "M"]
star_pos = [i for i, c in enumerate(pat) if c == "*"]
e_pos = [i for i, c in enumerate(pat) if c == "E"]
dash_pos = [i for i, c in enumerate(pat) if c == "-"]
full_pos = [i for i, s in enumerate(sharing) if s == "full"]

mapping_ok = (gdn == m_pos) and (dsa == star_pos) and (dense_ffn == dash_pos) \
    and (star_pos == full_pos) and len(present) == 44

# ---- expert size math -------------------------------------------------------
# per expert: w1 4096x384 U8 + w1_scale 4096x24 U8 + w2 768x2048 U8 + w2_scale 768x128 U8
per_expert = 4096*384 + 4096*24 + 768*2048 + 768*128
n_expert_tensors_main = sum(1 for k in wm if re.match(r"layers\.\d+\.experts\.", k))
n_experts_main = n_expert_tensors_main // 4
n_expert_tensors_mtp = sum(1 for k in wm if re.match(r"mtp_layers\.\d+\.experts\.", k))
n_experts_mtp = n_expert_tensors_mtp // 4
expert_bytes = per_expert * (n_experts_main + n_experts_mtp)

inv = {
    "task": "nemochonk-20261218",
    "generated_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
    "model": "mistralai/NemoChonk-Nano-95B-A7B-Preview",
    "host": "strix-play (192.168.6.143)",
    "path": "/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview/",
    "hf_lastModified": "2026-12-17T22:03:08Z",
    "storage_backend": "xet (Hash-Algorithm=SHA256 on CDN redirect)",
    "all_files_verified": all_ok,
    "files": files,
    "tensor_counts": {
        "index_weight_map_entries": len(wm),
        "safetensors_header_tensors": n_tensors_total,
        "index_metadata_total_size": idx["metadata"]["total_size"],
        "shard_tensor_counts": {h["file"].split("/")[-1]: h["n_tensors"] for h in hdrs},
        "index_shard_counts": dict(collections.Counter(wm.values())),
    },
    "dtypes": {
        "histogram": dict(dtype_hist),
        "bytes_by_dtype": dict(bytes_by_dtype),
        "note": "No FP8/F16/F8E4M3 dtype keys anywhere; quantized info lives in sidecar scale tensors.",
    },
    "architecture": {
        "params_n_layers": params["n_layers"],
        "checkpoint_layer_indices_present": present,
        "n_checkpoint_layer_indices": len(present),
        "hybrid_layer_pattern": pat,
        "pattern_char_counts": dict(collections.Counter(pat)),
        "pattern_positions": {"M_gdn": m_pos, "*_dsa_full_attn": star_pos,
                              "E_moe": e_pos, "-_dense_ffn": dash_pos},
        "dsa_sharing_full_positions": full_pos,
        "layer_mapping_rule": ("checkpoint layer index == sublayer position in hybrid_layer_pattern; "
                               "E (MoE) sublayers are folded into the preceding attention layer's index; "
                               "- (dense FFN) sublayers own an index; verified: present-set == M∪*∪- positions"),
        "layer_mapping_consistent": mapping_ok,
        "gdn_layers": gdn,
        "dsa_indexer_layers": dsa,
        "moe_layers": moe,
        "dense_ffn_layers": dense_ffn,
        "mtp_layers": "mtp_layers.0 (single MTP layer, 512 experts, DSA indexer, MoE + shortcut)",
        "gdp_shapes_note": ("q_conv1d [3072,4] = 24 qk heads x 128; k_conv1d [9216,4] = 3x3072; "
                            "v_conv1d [4608,4] = 3x(24 v heads x 64); w_beta [72,3072] = 24 heads x 3 householder; "
                            "w_decay [24,3072], A_log/dt_bias [24] per head; o_norm/wo_gate 1536 = 24x64"),
    },
    "quantization": {
        "stored_weight_dtypes": {"routed_experts": "U8 (packed MXFP4 E2M1, 2 values/byte along K, even=low nibble)",
                                  "everything_else": "BF16"},
        "routed_experts": {
            "w1": {"stored": "U8 [4096, 384] = logical [4096, 768] packed 2:1 along K=expert_latent_dim",
                    "scale": "U8 [4096, 24] = UE8M0 (bias 127), one per 32-element K-block"},
            "w2": {"stored": "U8 [768, 2048] = logical [768, 4096] packed along K=expert_hidden_dim",
                    "scale": "U8 [768, 128] = UE8M0 per 32-block"},
            "count_main": n_experts_main, "count_mtp": n_experts_mtp,
            "bytes_per_expert": per_expert, "total_expert_bytes": expert_bytes,
            "empirical_check": ("shard4 mtp_layers.0.experts.103.w1: scale bytes in {120..123} = 2^-7..2^-4, "
                                 "pure powers of two; dequant row stats mean~1e-4 stdev~0.036 (plausible)"),
        },
        "fp8_sidecar_layers": {
            "description": ("BF16 weight + F32 qscale_weight [out, in/32] (block_size_out=1, block_size_in=32). "
                            "Reference vLLM loader requantizes to MXFP8+E4M3 at load (quantize_weight_to_mxfp8); "
                            "checkpoint itself stores dequantized BF16."),
            "tensors": ["attention.wq/wk/wv/wo (8 DSA layers + MTP)",
                         "attention.indexer.wq_b (fp8_indexer)",
                         "ffn.ffn.w1/w2 (4 dense layers)",
                         "shared_experts.w1/w2 (28 MoE + MTP)",
                         "mtp_linear"],
        },
        "bf16_native_no_scales": ["GDN projections wq/wk/wv/wo/wo_gate/w_beta/w_decay/conv1d/decay",
                                   "routed_expert_up_proj/down_proj (latent shortcut)",
                                   "gate (router), norms, embeddings, output head, vision encoder, adapters"],
        "size_math": {
            "expert_total_bytes": expert_bytes,
            "expert_total_gib": round(expert_bytes / 2**30, 2),
            "embeddings_and_head_bytes": 2 * 262144 * 3072 * 2,
        },
    },
    "tokenizer": {
        "file": "tekken.json", "format": "Tekken v15 BPE (token_bytes base64), GPT-4-style regex pre-tokenizer",
        "num_vocab_tokens": 262144, "bpe_vocab": 261144, "special_tokens": 1000,
        "key_specials": {"<unk>": 0, "<s>": 1, "</s>": 2, "[INST]": 3, "[/INST]": 4,
                          "[IMG]": 10, "<pad>": 11, "[IMG_BREAK]": 12, "[IMG_END]": 13},
        "model_settings_builder": "reasoning_effort enum low/high/max default high; json_schema tool",
        "recommended_sampling": "temperature=1.0 top_p=1.0 min_p=0.005 (README)",
    },
    "vision": {
        "encoder_layers": 30, "hidden": 2048, "intermediate": 6144, "heads": 16,
        "patch_conv": "[2048, 3, 14, 14]", "patch_size": 14, "image_size": 1540,
        "patch_merger": "merging_layer [2048, 8192] (spatial_merge 2)",
        "adapter": "vision_language_adapter.w_in [3072,2048], w_out [3072,3072]",
        "all_bf16": True,
    },
    "skeleton_table": skeleton_table,
}
out = f"{BASE}/records/model-inventory.json"
json.dump(inv, open(out, "w"), indent=1)
print("wrote", out, os.path.getsize(out), "bytes")
print("all_files_verified:", all_ok)
print("mapping_consistent:", mapping_ok)
print("dtype_hist:", dict(dtype_hist))
print("bytes_by_dtype:", dict(bytes_by_dtype))
print("expert bytes:", expert_bytes, f"({expert_bytes/2**30:.2f} GiB), experts:", n_experts_main, "+", n_experts_mtp)
