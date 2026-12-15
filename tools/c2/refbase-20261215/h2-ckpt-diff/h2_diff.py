#!/usr/bin/env python3
"""h2_diff.py — lane H2 checkpoint diff: Old_Support (deployed) vs Mainline_Support gguf.

Runs ON CASPER (the two 17.6 GB ggufs are local there; nothing is copied). It
  1. parses both GGUF v3 headers (metadata kv keys+values, tensor name/dims/type/offset)
     and writes <out>/old_head.json, <out>/new_head.json  (header-only reader, see gguf_head.py);
  2. derives every tensor's byte span: absolute file range = [data_start+offset, data_start+next_offset),
     last tensor ends at the file size, and checks it against the size implied by dtype+dims
     (no block-size guessing: the check reports exactly which dtypes it can and cannot verify);
  3. diffs the two files:
       - metadata kv keys only in one file (and their values), plus value changes on shared keys,
         plus the namespace mapping inkling2.* -> inkling2_loop.* (the old file names its
         architecture keys with the `inkling2.` prefix, the new one with `inkling2_loop.`);
       - tensor name sets (old-only / new-only / common);
       - for common names: identical dtype and dims?
       - pairs the old-only loop tensors with the new-only loop tensors by (block index, shape,
         offset order inside the block) — this is the rename map (loop_attn_* -> loop_q_ctrl_* ...);
  4. hashes the actual bytes: one sequential pass per file (8 MiB chunks) feeding one sha256 per
     tensor range, plus a whole-file sha256 that is checked against the controller-published value;
  5. writes <out>/spans.json, <out>/hashes.json, <out>/diff.json and prints a summary.

  (6. companion h2_bytes.py: re-reads the loop-tensor bytes only and proves the rename mapping and
      the res-query -> per-block-message-query split column by column; see DIFF.md §7.)

usage (on casper):  h2_diff.py <old.gguf> <new.gguf> <out_dir>
Read-only on both ggufs. Only JSON comes back off the card (a few hundred KB).
"""
import collections
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gguf_head import parse as parse_gguf, TYPE_TABLE  # noqa: E402

CHUNK = 8 * 1024 * 1024

# Published by the controller; re-derived here from the single read pass (no trust, no re-read).
PUBLISHED_SHA = {
    "old": "e62d463c135ffe283df8d94b279a96ca145ac128b52ce854478613045bf4de15",
    "new": "e64276656f072e9b2197a61723667cbdb71da66a716ffd966e572c21088f3cd3",
}


# ------------------------------------------------------------------ header / span derivation
def data_start(head):
    """First byte of the tensor data section: header length rounded up to general.alignment (32)."""
    align = head["metadata"].get("general.alignment", {}).get("value", 32)
    if not isinstance(align, int) or align <= 0:
        align = 32
    hb = head["header_bytes"]
    return ((hb + align - 1) // align) * align


def tensor_spans(head):
    """[{name, dims, dtype_id, dtype_name, offset, span, table_size, size_ok}] + accounting.

    span comes from the NEXT tensor's offset (last one: end of file), never from a guessed block
    size. The dtype/dims-implied size is checked separately and reported per dtype.
    """
    ds = data_start(head)
    tensors = sorted(head["tensors"], key=lambda t: t["offset"])
    rows = []
    for i, t in enumerate(tensors):
        start = ds + t["offset"]
        end = ds + tensors[i + 1]["offset"] if i + 1 < len(tensors) else head["bytes"]
        span = end - start
        elems = 1
        for d in t["dims"]:
            elems *= d
        known = t["dtype_id"] in TYPE_TABLE
        table_size = None
        size_ok = None
        if known and t["dims"]:
            _name, per_block, block_bytes = TYPE_TABLE[t["dtype_id"]]
            table_size = (elems + per_block - 1) // per_block * block_bytes
            size_ok = (table_size == span)
        rows.append({"name": t["name"], "dims": t["dims"], "dtype_id": t["dtype_id"],
                     "dtype_name": t["dtype_name"], "offset": t["offset"], "abs_start": start,
                     "span": span, "elems": elems, "table_size": table_size, "size_ok": size_ok})
    acct = {"file_bytes": head["bytes"], "header_bytes": head["header_bytes"],
            "data_start": ds, "sum_spans": sum(r["span"] for r in rows),
            "data_bytes": head["bytes"] - ds,
            "spans_cover_file": sum(r["span"] for r in rows) == head["bytes"] - ds}
    return rows, acct


def dtype_report(rows):
    """Per dtype: tensor count, whether the table size matched the offset-derived span, and for
    dtypes with no table entry the exact observed bytes/element (and the block geometry it implies)."""
    out = {}
    for r in rows:
        d = out.setdefault(str(r["dtype_id"]), {
            "name": r["dtype_name"], "count": 0, "span_matches_table": 0,
            "span_differs_from_table": 0, "no_table_entry": 0, "shapes": set()})
        d["count"] += 1
        if r["size_ok"] is None:
            d["no_table_entry"] += 1
            d["shapes"].add((r["elems"], r["span"]))
        elif r["size_ok"]:
            d["span_matches_table"] += 1
        else:
            d["span_differs_from_table"] += 1
    for k, d in out.items():
        if d["no_table_entry"]:
            pairs = sorted(d["shapes"])
            d["observed_bytes_per_element"] = sorted({round(sp / ne, 10) for ne, sp in pairs})
            d["shapes"] = [{"elems": ne, "span": sp} for ne, sp in pairs]
        else:
            d.pop("shapes", None)
    return out


# ------------------------------------------------------------------ hashing (one pass per file)
def hash_file(path, rows):
    """sha256 of every tensor range plus the whole file, from ONE sequential read.

    The ranges tile the file exactly (header + all tensor spans == file size, checked before
    hashing), so a single chunked read from byte 0 feeds every per-tensor hasher.
    """
    ordered = sorted(rows, key=lambda r: r["abs_start"])
    size = os.path.getsize(path)
    covered = ordered[-1]["abs_start"] + ordered[-1]["span"] if ordered else 0
    if covered != size:
        raise SystemExit("%s: tensor ranges end at %d but file is %d" % (path, covered, size))
    digests = [hashlib.sha256() for _ in ordered]
    whole = hashlib.sha256()
    pos = 0                      # absolute position of the next byte of buf inside the file
    hdr_digest = None
    hdr_len = ordered[0]["abs_start"]
    with open(path, "rb") as f:
        head_bytes = f.read(hdr_len)
        if len(head_bytes) != hdr_len:
            raise SystemExit("%s: short header read" % path)
        hdr_digest = hashlib.sha256(head_bytes).hexdigest()
        whole.update(head_bytes)
        pos = hdr_len
        idx = 0                  # index of the range currently being filled
        filled = 0               # bytes already fed to digests[idx]
        while True:
            buf = f.read(CHUNK)
            if not buf:
                break
            whole.update(buf)
            buf_start = pos      # file offset of buf[0]
            buf_end = pos + len(buf)
            pos = buf_end
            # feed every range that overlaps [buf_start, buf_end)
            while idx < len(ordered):
                r0 = ordered[idx]["abs_start"]
                r1 = r0 + ordered[idx]["span"]
                if r1 <= buf_start:
                    idx += 1
                    filled = 0
                    continue
                if r0 >= buf_end:
                    break
                lo = max(r0, buf_start) - buf_start
                hi = min(r1, buf_end) - buf_start
                digests[idx].update(buf[lo:hi])
                if r1 <= buf_end:
                    idx += 1
                    filled = 0
                else:
                    break
    return {"path": path, "size": size, "sha256_file": whole.hexdigest(),
            "sha256_header": hdr_digest,
            "tensors": {ordered[i]["name"]: digests[i].hexdigest() for i in range(len(ordered))}}


# ------------------------------------------------------------------ name sets + rename mapping
def name_views(rows):
    return {r["name"]: r for r in rows}


def block_of(name):
    m = re.match(r"^blk\.(\d+)\.", name)
    return int(m.group(1)) if m else None


def rename_map(old_rows, new_rows):
    """Pair old-only with new-only tensors by (block, dims, dtype), zipped in byte order.

    Inside one block and one shape class both files lay tensors out in the same order, so sorting
    each side by offset and zipping gives one unambiguous pairing per shape class. A nearest-offset
    rule does NOT: when the new file moves other bytes out of the same block, the nearest same-shape
    tensor is the *next* one, which paired `blk.6.loop_attn_forget` with `blk.6.loop_q_ctrl_gain`.
    The hashes settle it afterwards (byte_identity.renamed.pairs): with the zip rule every one of the
    144 pairs is byte-identical, which is the proof that the pairing -- not just the naming -- is
    right. Anything left over on either side is a replacement, not a rename (see `leftovers`).
    """
    old_all, new_all = name_views(old_rows), name_views(new_rows)
    only_old = sorted(set(old_all) - set(new_all))
    only_new = sorted(set(new_all) - set(old_all))

    def by_shape(names, rows):
        idx = collections.defaultdict(list)
        for n in names:
            r = rows[n]
            idx[(block_of(n), tuple(r["dims"]), r["dtype_id"])].append(n)
        for k in idx:
            idx[k].sort(key=lambda n: rows[n]["abs_start"])
        return idx

    oi, ni = by_shape(only_old, old_all), by_shape(only_new, new_all)
    pairs, unpaired_old, unpaired_new = [], [], []
    for key in sorted(set(oi) | set(ni),
                     key=lambda k: (k[0] if k[0] is not None else -1, k[1], k[2])):
        obs, nbs = oi.get(key, []), ni.get(key, [])
        for o, n in zip(obs, nbs):
            pairs.append({"block": key[0], "old": o, "new": n,
                          "dims": list(key[1]), "dtype_id": key[2],
                          "old_abs": old_all[o]["abs_start"], "new_abs": new_all[n]["abs_start"]})
        unpaired_old += obs[len(nbs):]
        unpaired_new += nbs[len(obs):]
    return pairs, unpaired_old, unpaired_new, only_old, only_new


def leftovers(unpaired_old, unpaired_new, old_all, new_all):
    """Tensors that were replaced rather than renamed, with the two sides' byte totals compared.

    In these two files the only such tensors are the old top-level f32 matrices
    loop_res_query.weight + loop_kv_res_query.weight (both [2304,24]) and the new
    blk.6..17.loop_msg_query.weight (twelve [2304,4]). Both sides hold 48 f32 columns of 2304
    elements and 442,368 B, which is what makes "split in two, one part per loop block" checkable;
    h2_bytes.py then hashes every column and finds each new column byte-identical to an old one.
    """
    def side(names, rows):
        return [{"name": n, "dims": rows[n]["dims"], "dtype": rows[n]["dtype_name"],
                 "elements": rows[n]["elems"], "bytes": rows[n]["span"]}
                for n in sorted(names,
                                key=lambda x: (block_of(x) if block_of(x) is not None else -1, x))]
    o, n = side(unpaired_old, old_all), side(unpaired_new, new_all)
    return {"old": o, "new": n, "old_bytes": sum(x["bytes"] for x in o),
            "new_bytes": sum(x["bytes"] for x in n),
            "byte_totals_equal": sum(x["bytes"] for x in o) == sum(x["bytes"] for x in n),
            "old_elements": sum(x["elements"] for x in o),
            "new_elements": sum(x["elements"] for x in n)}


# ------------------------------------------------------------------ metadata diff
# The old file keeps its architecture keys under `inkling2.`, the new one under `inkling2_loop.`,
# and three keys are renamed inside that namespace (verified by value, see `value_note`).
ARCH_PREFIXES = ("inkling2_loop.", "inkling2.")          # longest first
# Three keys are renamed INSIDE the architecture namespace; each pair is checked by value below, so
# the alias table is verified against the files rather than asserted from prose.
ARCH_ALIASES = {"num_loops": "loop.count",
                "loop.core_start": "loop.start",
                "loop.core_end": "loop.end"}


def arch_namespaces(meta):
    """{prefix: [keys]} for every architecture namespace a file uses (plus 'general.')."""
    out = collections.defaultdict(list)
    for k in meta:
        prefix = next((p for p in ARCH_PREFIXES if k.startswith(p)), "general.")
        out[prefix].append(k)
    return {p: sorted(v) for p, v in out.items()}


def value_note(ov, nv):
    """How an old value relates to a new one, or None if there is nothing exact to say.

    The old file enumerated its per-layer arrays once per VISIT (block_count 48 = 6 pre-loop layers
    + 12 core layers x 3 loops + 6 post-loop layers), the new one once per PHYSICAL layer
    (block_count 24). For these files the 48-entry list is literally the 24-entry list twice, which
    is a computed fact rather than a reading of the numbers, so it is checked here.
    """
    if isinstance(ov, list) and isinstance(nv, list) and len(ov) == 2 * len(nv) and ov == list(nv) * 2:
        return ("old is exactly the new list repeated twice (%d entries, one per visit, vs %d, one "
                "per physical layer)" % (len(ov), len(nv)))
    return None


def metadata_diff(ometa, nmeta):
    ok, nk = set(ometa), set(nmeta)
    common = sorted(ok & nk)
    changed = [k for k in common if json.dumps(ometa[k], sort_keys=True)
               != json.dumps(nmeta[k], sort_keys=True)]
    # Every old arch key -> its counterpart in the new file: same suffix in the other namespace,
    # or the suffix renamed through ARCH_ALIASES. Same for the new side, so nothing can hide.
    renames, only_old, only_new = [], [], []
    for k in sorted(ok):
        if not k.startswith(ARCH_PREFIXES):
            continue
        suffix = k[len("inkling2."):] if k.startswith("inkling2.") else k[len("inkling2_loop.")]
        cands = {"inkling2." + suffix, "inkling2." + ARCH_ALIASES.get(suffix, suffix),
                 "inkling2_loop." + suffix, "inkling2_loop." + ARCH_ALIASES.get(suffix, suffix)}
        hits = sorted(cands - {k} & nk)
        if hits:
            for tgt in hits:
                same = json.dumps(ometa[k], sort_keys=True) == json.dumps(nmeta[tgt], sort_keys=True)
                renames.append({"old": k, "new": tgt, "value_same": same,
                                "old_value": ometa[k]["value"], "new_value": nmeta[tgt]["value"],
                                "value_note": value_note(ometa[k]["value"], nmeta[tgt]["value"])})
        else:
            only_old.append(k)
    for k in sorted(nk):
        if not k.startswith(ARCH_PREFIXES):
            continue
        suffix = k[len("inkling2_loop."):] if k.startswith("inkling2_loop.") else k[len("inkling2.")]
        cands = {"inkling2." + suffix, "inkling2." + ARCH_ALIASES.get(suffix, suffix),
                 "inkling2_loop." + suffix,
                 "inkling2." + {v: kk for kk, v in ARCH_ALIASES.items()}.get(suffix, suffix)}
        if not (cands - {k} & ok):
            only_new.append(k)
    return {"namespaces": arch_namespaces(nmeta), "old_total": len(ok), "new_total": len(nk),
            "common_keys": common, "common_changed_values": changed,
            "common_changed_detail": {k: {"old": ometa[k]["value"], "new": nmeta[k]["value"]}
                                      for k in changed},
            "arch_renames": renames,
            "old_only_unexplained": only_old, "new_only_unexplained": only_new}


# ------------------------------------------------------------------ main
def main():
    old_path, new_path, outdir = sys.argv[1], sys.argv[2], sys.argv[3]
    os.makedirs(outdir, exist_ok=True)

    old_head = parse_gguf(old_path)
    new_head = parse_gguf(new_path)
    json.dump(old_head, open(os.path.join(outdir, "old_head.json"), "w"))
    json.dump(new_head, open(os.path.join(outdir, "new_head.json"), "w"))

    old_rows, old_acct = tensor_spans(old_head)
    new_rows, new_acct = tensor_spans(new_head)
    json.dump({"old": {"file": old_path, "accounting": old_acct, "dtypes": dtype_report(old_rows),
                       "tensors": old_rows},
               "new": {"file": new_path, "accounting": new_acct, "dtypes": dtype_report(new_rows),
                       "tensors": new_rows}},
              open(os.path.join(outdir, "spans.json"), "w"))

    old_all, new_all = name_views(old_rows), name_views(new_rows)
    common = sorted(set(old_all) & set(new_all))
    common_same_td = [n for n in common if (old_all[n]["dtype_id"], old_all[n]["dims"],
                                            old_all[n]["span"])
                      == (new_all[n]["dtype_id"], new_all[n]["dims"], new_all[n]["span"])]
    pairs, unpaired_old, unpaired_new, only_old, only_new = rename_map(old_rows, new_rows)

    old_h = hash_file(old_path, old_rows)
    new_h = hash_file(new_path, new_rows)
    json.dump({"old": old_h, "new": new_h}, open(os.path.join(outdir, "hashes.json"), "w"))

    sha_check = {"old": {"published": PUBLISHED_SHA["old"], "computed": old_h["sha256_file"],
                         "match": old_h["sha256_file"] == PUBLISHED_SHA["old"]},
                 "new": {"published": PUBLISHED_SHA["new"], "computed": new_h["sha256_file"],
                         "match": new_h["sha256_file"] == PUBLISHED_SHA["new"]}}

    ident_common = [n for n in common if old_h["tensors"][n] == new_h["tensors"][n]]
    ident_pairs = [p for p in pairs if old_h["tensors"][p["old"]] == new_h["tensors"][p["new"]]]

    diff = {
        "files": {"old": {"path": old_path, "bytes": old_acct["file_bytes"],
                          "n_tensors": len(old_rows), "n_kv": old_head["n_kv"],
                          "sha256": old_h["sha256_file"], "sha256_matches_published":
                          sha_check["old"]["match"]},
                  "new": {"path": new_path, "bytes": new_acct["file_bytes"],
                          "n_tensors": len(new_rows), "n_kv": new_head["n_kv"],
                          "sha256": new_h["sha256_file"], "sha256_matches_published":
                          sha_check["new"]["match"]}},
        "sha256_check": sha_check,
        "span_accounting": {"old": old_acct, "new": new_acct},
        "dtypes": {"old": dtype_report(old_rows), "new": dtype_report(new_rows)},
        "metadata": metadata_diff(old_head["metadata"], new_head["metadata"]),
        "tensor_sets": {"common_count": len(common), "old_only_count": len(only_old),
                        "new_only_count": len(only_new),
                        "common_identical_dtype_and_dims": len(common_same_td),
                        "common_count_ab": len(common),
                        "old_only_sample": only_old[:6], "new_only_sample": only_new[:6]},
        "renamed_pairs": pairs,
        "renamed_unpaired": leftovers(unpaired_old, unpaired_new, old_all, new_all),
        "byte_identity": {
            "common": {"total": len(common), "identical": len(ident_common),
                       "differing": len(common) - len(ident_common),
                       "identical_names": ident_common},
            "renamed": {"total": len(pairs), "identical": len(ident_pairs),
                        "differing": len(pairs) - len(ident_pairs),
                        "identical_by_group": {k: v for k, v in sorted(
                            collections.Counter(p["old"].split(".")[-2] for p in ident_pairs).items())},
                        "identical_by_block": {str(k): v for k, v in sorted(
                            collections.Counter(p["block"] for p in ident_pairs).items())},
                        "pairs": [{"old": p["old"], "new": p["new"], "block": p["block"],
                                   "dims": p["dims"], "identical": old_h["tensors"][p["old"]]
                                   == new_h["tensors"][p["new"]],
                                   "sha256_old": old_h["tensors"][p["old"]],
                                   "sha256_new": new_h["tensors"][p["new"]]}
                                  for p in pairs]},
        },
    }
    json.dump(diff, open(os.path.join(outdir, "diff.json"), "w"), indent=1)

    # ---- console summary (pasted into DIFF.md)
    print("== files")
    for side in ("old", "new"):
        f = diff["files"][side]
        print("  %-3s %s" % (side, f["path"]))
        print("      bytes=%d tensors=%d kv=%d sha256=%s published_sha256_match=%s"
              % (f["bytes"], f["n_tensors"], f["n_kv"], f["sha256"],
                 f["sha256_matches_published"]))
    print("== span accounting")
    for side in ("old", "new"):
        a = diff["span_accounting"][side]
        print("  %s header=%d data_start=%d sum_spans=%d data_bytes=%d covers_file=%s"
              % (side, a["header_bytes"], a["data_start"], a["sum_spans"], a["data_bytes"],
                 a["spans_cover_file"]))
    print("== dtypes (old / new)")
    for side in ("old", "new"):
        for k, d in sorted(diff["dtypes"][side].items(), key=lambda kv: int(kv[0])):
            extra = ""
            if d["no_table_entry"]:
                extra = " no_table_entry=%d observed_bpe=%s" % (
                    d["no_table_entry"], d.get("observed_bytes_per_element"))
            print("  %s dtype %-2s %-10s n=%-4d table_match=%-4d differ=%-4d%s"
                  % (side, k, d["name"], d["count"], d["span_matches_table"],
                     d["span_differs_from_table"], extra))
    print("== metadata")
    m = diff["metadata"]
    print("  kv old=%d new=%d  shared keys=%d shared-changed=%d"
          % (m["old_total"], m["new_total"], len(m["common_keys"]), len(m["common_changed_values"])))
    for k in m["common_changed_values"]:
        print("  shared key %s: %r -> %r" % (k, m["common_changed_detail"][k]["old"],
                                             m["common_changed_detail"][k]["new"]))
    print("  architecture namespaces: old=%s new=%s"
          % (sorted(arch_namespaces(old_head["metadata"])),
             sorted(arch_namespaces(new_head["metadata"]))))
    print("  architecture key matches (prefix or alias): %d (%d with same value, %d changed)"
          % (len(m["arch_renames"]), sum(1 for x in m["arch_renames"] if x["value_same"]),
             sum(1 for x in m["arch_renames"] if not x["value_same"])))
    print("  old arch keys with no counterpart in new: %s" % m["old_only_unexplained"])
    print("  new arch keys with no counterpart in old: %s" % m["new_only_unexplained"])
    for x in m["arch_renames"]:
        if x["value_note"]:
            print("    %s -> %s: %s" % (x["old"], x["new"], x["value_note"]))
    print("== tensor sets")
    ts = diff["tensor_sets"]
    print("  common=%d (identical dtype+dims=%d) old-only=%d new-only=%d"
          % (ts["common_count"], ts["common_identical_dtype_and_dims"],
             ts["old_only_count"], ts["new_only_count"]))
    print("  renamed pairs=%d unpaired_old=%d unpaired_new=%d"
          % (len(pairs), len(unpaired_old), len(unpaired_new)))
    table = collections.defaultdict(set)
    for p in pairs:
        table[p["old"].split(".")[-2]].add(p["new"].split(".")[-2])
    print("== rename table (old tensor name -> new tensor name)")
    for k in sorted(table):
        print("  %-34s -> %s" % (k, ", ".join(sorted(table[k]))))
    print("== byte identity")
    bi = diff["byte_identity"]
    print("  common tensors: %d/%d byte-identical" % (bi["common"]["identical"], bi["common"]["total"]))
    print("  renamed pairs : %d/%d byte-identical" % (bi["renamed"]["identical"], bi["renamed"]["total"]))
    lu = diff["renamed_unpaired"]
    print("  replaced, not renamed: old %d tensors / %d B (%d elements) -> new %d tensors / %d B "
          "(%d elements), byte totals equal=%s"
          % (len(lu["old"]), lu["old_bytes"], lu["old_elements"],
             len(lu["new"]), lu["new_bytes"], lu["new_elements"], lu["byte_totals_equal"]))
    print("  -> %s" % os.path.join(outdir, "diff.json"))


if __name__ == "__main__":
    main()
