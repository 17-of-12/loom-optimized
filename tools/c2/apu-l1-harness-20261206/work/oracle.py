#!/usr/bin/env python3
"""oracle.py -- host-side reference for the reduced-shape far chain (arm F).

    ./oracle.py inputs            --print the derived shape table
    ./oracle.py gen DIR           --write the fixture arrays + expected.npz
    ./oracle.py check RUNDIR KIND --compare RUNDIR's written buffers against the
                                    reference (KIND = far_zero | far | ts2)

The reference semantics are not invented here; they are the documented kernel semantics
of the Flash2 family, taken from `tools/c2/fixtures.py` (the C2 fixture generator, whose
`reference()` this mirrors) and `tools/c2/gen_checks.py` (the C2 instrument):

  out[t,h,d]   = sigmoid(gate[t,h,d]) * o_h(t) / l(t,h)
  o, l         online-softmax accumulators over keys 0..pos_t, initialised
                 m = sinks[t,h], l = 1.0 (the sink's own contribution), o = 0
  scores       (f16(q[t,h]) . K[p,kv]) / sqrt(128),  kv = h // 3        (GQA 3:1)
  bias         dot(r[t,h], rel_bias[pos_t - p]) for 0 <= pos_t - p < 1024, else 0
  masked keys  -3.0e38 (the kernel's `%neg_big`, arm_f.llm:25236); softmax in f32 on
                 device, evaluated here in float64

Two arm-F specifics are mirrored on top of it:

  * fp8 KV. arm F stores K/V as `view<8x128xf8E4M3>` per token per plane (the far port's
    fp8 adaptation) and the kernel loads those bytes and extends them to f16
    (`%nr0_8 = vector.load %lv0_nxt : view<8xf8E4M3> -> vector<8xf8E4M3>` +
    `vector.extf ... to vector<8xf16>`, arm_f.llm:25609-25612). The fixture is built in
    fp8, so the f16 values the reference uses are exactly the values the device reads.
  * the operand sizes come from the program (gen_inputs.py), and check() validates every
    file it reads against the spec's declared `size_bytes` before comparing.

The known-unemulated device roundings are the ones fixtures.py lists (the P->f16
truncation before the PV mma, bounded ~5e-4*||V||, and fast expf <= 2 ulp), so results
are reported as max-abs / max-rel / element counts rather than pass-fail at an invented
tolerance; `n_exact` counts bit-identical elements.
"""

import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gen_inputs as gi                                              # noqa: E402

D, QH, KVH = 128, 24, 8
SCALE = 1.0 / np.sqrt(D)
NEG_BIG = -3.0e38


def att_reference(q, r, rb, sinks, gate, k_f16, v_f16, t):
    """float64 online softmax over keys 0..pos_t -> (t, QH, D) f32.

    `t` (the token count) comes from the shape table, not from q's shape: q is a flat
    buffer whose element count is t*QH*D, and every operand's size is derived by
    gen_inputs, so the reference takes t as an input and reshapes to match."""
    ctx = k_f16.shape[0]
    qd = q.reshape(t, QH, D).astype(np.float16).astype(np.float64)
    rd = r.reshape(t, QH, 16).astype(np.float64)
    sk = sinks.reshape(t, QH).astype(np.float64)
    gd = gate.reshape(t, QH, D).astype(np.float64)
    kk = k_f16.reshape(ctx, KVH, D).astype(np.float64)
    vv = v_f16.reshape(ctx, KVH, D).astype(np.float64)
    out = np.zeros((t, QH, D), np.float64)
    ckey = 4096
    for h in range(QH):
        kv = h // 3
        kk_h, vv_h = kk[:, kv], vv[:, kv]
        p = np.arange(t)[:, None]                     # token i sits at position i
        m = sk[:, h].copy()[:, None]
        l = np.ones((t, 1))
        o = np.zeros((t, D))
        for kc in range(0, ctx, ckey):
            je = min(kc + ckey, ctx)
            jc = np.arange(kc, je)
            sc = (qd[:, h] @ kk_h[kc:je].T) * SCALE
            dist = p - jc
            sel = (dist >= 0) & (dist < 1024)
            if sel.any():
                rbi = np.where(sel, dist, 0)
                sc = sc + np.where(sel, np.einsum("cd,ckd->ck", rd[:, h], rb[rbi]), 0.0)
            sc = np.where(jc[None, :] <= p, sc, NEG_BIG)
            m_new = np.maximum(m, sc.max(axis=1, keepdims=True))
            alpha = np.exp(m - m_new)
            ec = np.exp(sc - m_new)
            l = l * alpha + ec.sum(axis=1, keepdims=True)
            o = o * alpha + ec @ vv_h[kc:je]
            m = m_new
        out[:, h] = (o / l) * (1.0 / (1.0 + np.exp(-gd[:, h])))
    return out.astype(np.float32)


def ml_reference(q, r, rb, sinks, k_f16, t):
    """far's own outputs (m, l) per (token, head) -- the same recurrence, no V/gate."""
    ctx = k_f16.shape[0]
    qd = q.reshape(t, QH, D).astype(np.float16).astype(np.float64)
    rd = r.reshape(t, QH, 16).astype(np.float64)
    sk = sinks.reshape(t, QH).astype(np.float64)
    kk = k_f16.reshape(ctx, KVH, D).astype(np.float64)
    far_m = np.zeros((t, QH), np.float32)
    far_l = np.zeros((t, QH), np.float32)
    ckey = 4096
    for h in range(QH):
        kk_h = kk[:, h // 3]
        p = np.arange(t)[:, None]
        m = sk[:, h].copy()[:, None]
        l = np.ones((t, 1))
        for kc in range(0, ctx, ckey):
            je = min(kc + ckey, ctx)
            jc = np.arange(kc, je)
            sc = (qd[:, h] @ kk_h[kc:je].T) * SCALE
            dist = p - jc
            sel = (dist >= 0) & (dist < 1024)
            if sel.any():
                rbi = np.where(sel, dist, 0)
                sc = sc + np.where(sel, np.einsum("cd,ckd->ck", rd[:, h], rb[rbi]), 0.0)
            sc = np.where(jc[None, :] <= p, sc, NEG_BIG)
            m_new = np.maximum(m, sc.max(axis=1, keepdims=True))
            l = l * np.exp(m - m_new) + np.exp(sc - m_new).sum(axis=1, keepdims=True)
            m = m_new
        far_m[:, h] = m[:, 0].astype(np.float32)
        far_l[:, h] = l[:, 0].astype(np.float32)
    return far_m, far_l


def expectations(sh=None, arrays=None, kinds=None):
    """{(kind, buffer): array} -- what each kernel must have written after a run.

    The shapes come from the shape table (gen_inputs derives them from the program), and
    only the kernels in `kinds` (default: every kernel the program defines) are scored.
    A kernel whose inputs the reference cannot use is skipped rather than guessed."""
    sh = sh or gi.shape_table()
    arrays = arrays if arrays is not None else gi.make_arrays(sh)
    kinds = tuple(kinds) if kinds else tuple(sh["kernels"])
    t = sh["tokens"]
    out = {}

    def shaped(name, shape):
        a = arrays.get(name)
        if a is None or a.size != int(np.prod(shape)):
            return None
        return np.asarray(a).reshape(shape)

    if "far_zero" in kinds and "far_end" in arrays:
        # far_zero's contract: far_end[t] = 0 for every token (arm_f_small.llm:25800);
        # the fixture poisons it with 0xff and the run must overwrite every entry.
        out[("far_zero", "far_end")] = np.zeros(t, np.int32)

    q = shaped("q", (t, QH, D))
    r = shaped("r", (t, QH, 16))
    rb = shaped("rel_bias", (1024, 16))
    sinks = shaped("sinks", (t, QH))
    gate = shaped("gate", (t, QH, D))
    k_f16 = arrays.get("k_plane")
    v_f16 = arrays.get("v_plane")
    if k_f16 is None or v_f16 is None:
        return out
    can_att = all(x is not None for x in (q, r, rb, sinks, gate))
    if can_att and ("far" in kinds or "ts2" in kinds):
        att = att_reference(q, r, rb, sinks, gate, k_f16, v_f16, t)
        att_flat = att.reshape(t, QH * D)
        if "far" in kinds:
            # far publishes the online-softmax state and the attention output tile
            far_m, far_l = ml_reference(q, r, rb, sinks, k_f16, t)
            out[("far", "far_m")] = far_m
            out[("far", "far_l")] = far_l
            if ("far", "far_end") in arrays or True:
                out[("far", "far_end")] = np.full(
                    arrays["far_end"].size if "far_end" in arrays else t,
                    sh["context"] - sh["tokens"], np.int32)                     if arrays.get("far_end") is not None and \
                    arrays["far_end"].size == t else np.zeros(0, np.int32)
            out[("far", "out")] = att_flat
        if "ts2" in kinds:
            # ts2 merges the far state into att; with only far keys in play the merged
            # value is the same att -- reproducing it IS the far -> ts2 link under test.
            out[("ts2", "out")] = att_flat
    return out


def compare(actual, expected):
    a = np.asarray(actual, np.float64).ravel()
    e = np.asarray(expected, np.float64).ravel()
    if a.shape != e.shape:
        raise SystemExit("oracle: REFUSE shape %s != expected %s" % (a.shape, e.shape))
    abs_err = np.abs(a - e)
    denom = np.maximum(np.abs(e), 1e-6)
    return {"n": int(a.size),
            "n_exact": int((a == e).sum()),
            "max_abs": float(abs_err.max()),
            "mean_abs": float(abs_err.mean()),
            "max_rel": float((abs_err / denom).max()),
            "n_over_1e-3": int((abs_err > 1e-3).sum()),
            "n_over_1e-2": int((abs_err > 1e-2).sum())}


def check(rundir, kind):
    """Compare the buffers `rundir` holds for step `kind` against the reference."""
    spec_p = os.path.join(rundir, "spec.json")
    if not os.path.exists(spec_p):
        raise SystemExit("oracle: no spec.json in %s" % rundir)
    spec = json.load(open(spec_p))
    meta = spec["_meta"]
    sh = gi.shape_table(meta["program"],
                        tokens=meta["shape"]["tokens"],
                        context=meta["shape"]["context"],
                        pool=meta["shape"]["pool"],
                        expect_sha=meta["program_sha256"],
                        command=meta["shape"].get("command", "llm_advance"))
    arrays = gi.make_arrays(sh)
    exp = expectations(sh, arrays, kinds=(kind,))
    rows = []
    for a in spec["args"]:
        if a["type"] != "buffer" or a["role"] not in ("output", "rw"):
            continue
        p = os.path.join(rundir, os.path.basename(a["file"]))
        if not os.path.exists(p):
            rows.append({"buffer": a["name"], "error": "missing %s" % p})
            continue
        raw = open(p, "rb").read()
        if len(raw) != a["size_bytes"]:
            rows.append({"buffer": a["name"],
                         "error": "size %d != spec %d" % (len(raw), a["size_bytes"])})
            continue
        key = (kind, a["name"])
        if key not in exp:
            rows.append({"buffer": a["name"],
                         "error": "no expectation for %s:%s" % key})
            continue
        e = np.asarray(exp[key])
        dt = np.dtype(e.dtype)
        got = np.frombuffer(raw, dtype=dt, count=e.size)
        rows.append(dict({"buffer": a["name"], "dtype": dt.name,
                          "sha256": gi.sha256_file(p)}, **compare(got, e)))
    if not rows:
        raise SystemExit("oracle: no written buffers found in %s" % rundir)
    print(json.dumps({"rundir": os.path.abspath(rundir), "kind": kind,
                      "kernel": spec["kernel"], "rows": rows}, indent=2))
    return rows


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "inputs"
    if cmd == "inputs":
        print(json.dumps(gi.shape_table(), indent=2))
        return 0
    if cmd == "gen":
        out = argv[2]
        os.makedirs(out, exist_ok=True)
        sh = gi.shape_table()
        arrays = gi.make_arrays(sh)
        exp = expectations(sh, arrays)
        np.savez_compressed(os.path.join(out, "expected.npz"),
                            **{k.replace(":", "_"): np.asarray(v) for k, v in exp.items()})
        np.savez_compressed(os.path.join(out, "inputs.npz"),
                            **{k: np.asarray(v) for k, v in arrays.items()})
        with open(os.path.join(out, "shape.json"), "w") as f:
            json.dump(sh, f, indent=2)
            f.write("\n")
        print("wrote %s (%d input arrays, %d expectations)"
              % (out, len(arrays), len(exp)))
        return 0
    if cmd == "check":
        return 0 if check(argv[2], argv[3]) is not None else 1
    raise SystemExit("usage: oracle.py {inputs|gen DIR|check RUNDIR KIND}")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
