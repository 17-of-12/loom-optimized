#!/usr/bin/env python3
"""`apu-kv-fp4-deck-20261209` — the ONE home of the rule set.

The registration JSON block in PREREGISTRATION.md is the input; every threshold, the prompt
builder, the admissibility rules, the MDE rule, the verdict order and the render live here.
driver.py imports this module and carries no second copy of any of it (the d3-accounting
discipline: an ancestor window's gate table and its registered thresholds had drifted apart).

    python3 analyze.py --selftest    fixtures through decide(): one per verdict, incl. the
                                     negative controls; fails if any fixture misjudges
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys

SCHEMA = 1
HERE = os.path.dirname(os.path.abspath(__file__))
BEGIN = "<!-- REGISTRATION-JSON-BEGIN -->"
END = "<!-- REGISTRATION-JSON-END -->"

_SHA_CACHE = {}


# --------------------------------------------------------------------- registration

def doc_path():
    return os.path.join(HERE, "PREREGISTRATION.md")


def load_registration(path=None):
    """(registration dict, sha256 of the whole document). A summary records this sha in
    `prereg_sha256`, so a run produced against a different registration is detectable, not merely
    plausible (the d3-accounting pattern)."""
    path = path or doc_path()
    if not os.path.exists(path):
        raise ValueError("no registration at %s" % path)
    sha = hashlib.sha256(open(path, "rb").read()).hexdigest()
    raw = open(path).read()
    m = re.search(re.escape(BEGIN) + r"(.*?)" + re.escape(END), raw, re.S)
    if not m:
        raise ValueError("no registration JSON block in %s" % path)
    body = m.group(1).split("```json", 1)[1].rsplit("```", 1)[0]
    reg = json.loads(body)
    if int(reg.get("schema", -1)) != SCHEMA:
        raise ValueError("registration schema %r != %d" % (reg.get("schema"), SCHEMA))
    _SHA_CACHE[id(reg)] = sha
    return reg, sha


def sha_of(reg):
    return _SHA_CACHE.get(id(reg), "")


def results_dir(reg=None):
    reg = reg or load_registration()[0]
    return os.path.join(HERE, reg["artifact_paths"]["results_dir_rel"])


# --------------------------------------------------------------------- numbers

def gib(value):
    return None if value is None else value / 2 ** 30


def parse_status(doc):
    """The trimmed moment from a /v1/status document. A field the endpoint does not answer is
    None — a missing number is a measurement, not a zero (the d3 schema rule)."""
    out = {"retained_committed_bytes": None, "retained_cached_bytes": None,
           "retained_limit_bytes": None, "retained_reserved_bytes": None,
           "workspace_committed_bytes": None, "workspace_slab_count": None,
           "status_active_requests": None, "registration": None, "compile_errors": None,
           "models": [], "waiting_for_capacity": None}
    try:
        pools = doc["server"]["resources"]["pools"]
        mem = pools[0]["memory"]
        ret = mem["retained"]
        out["retained_committed_bytes"] = ret.get("committed_bytes")
        out["retained_cached_bytes"] = ret.get("cached_bytes")
        out["retained_limit_bytes"] = ret.get("limit_bytes")
        out["retained_reserved_bytes"] = ret.get("reserved_bytes")
        ws = mem.get("workspace") or {}
        out["workspace_committed_bytes"] = ws.get("committed_bytes")
        out["workspace_slab_count"] = ws.get("slab_count")
        listeners = doc["server"]["resources"].get("listeners") or []
        if listeners:
            out["waiting_for_capacity"] = bool(listeners[0].get("waiting_for_capacity"))
    except (KeyError, IndexError, TypeError, ValueError):
        pass
    try:
        m0 = doc["data"][0]
        out["models"] = [m.get("id") for m in doc["data"]]
        loom = m0.get("loom") or {}
        out["registration"] = loom.get("registration")
        out["status_active_requests"] = (loom.get("status") or {}).get("active_requests")
        comp = loom.get("compilation") or {}
        out["compile_errors"] = comp.get("errors")
    except (KeyError, IndexError, TypeError, ValueError):
        pass
    return out


# --------------------------------------------------------------------- prompts (the ONE builder)

FOX = "The quick brown fox jumps over the lazy dog. "
TAIL = "\n\nReply with a short sentence about the content above."


def salt_for(block, rnd):
    """Per-round salt, in FRONT of the content (the ggu v2 lesson: a trailing salt let the
    session-shared prefix cache match the body across rounds — 99.8 % cached on a scored round).
    Deterministic: no runid, so all 16 prompts of any run are these, printed by --selftest."""
    return "Fill marker %s r%d fp4deck qz7x4m. " % (block, rnd)


def prompt_for(block, rnd, n):
    return salt_for(block, rnd) + FOX * n + TAIL


def prompt_sha256(block, rnd, n):
    return hashlib.sha256(prompt_for(block, rnd, n).encode("utf-8")).hexdigest()


def fit_repeats(target, salt_tokens, tail_tokens, per_repeat, overhead):
    """The initial repeat count for the refprofile/ggu fitting method; the driver refines it
    with the arm's own tokenizer via refit() until the SERVED count lands in the band."""
    if per_repeat <= 0:
        raise ValueError("degenerate per-repeat token count %r" % (per_repeat,))
    return max(1, int(round((target - tail_tokens - salt_tokens - overhead) / per_repeat)))


def refit(target, served_est, per_repeat, tol, n):
    """One refinement step of the fit: returns the adjusted repeat count (0 = converged)."""
    if served_est is None or abs(served_est - target) <= tol:
        return 0
    if per_repeat <= 0:
        return 0
    adj = int(round((target - served_est) / per_repeat))
    return adj


# --------------------------------------------------------------------- admissibility

def round_admissible(rnd, reg):
    """A scored round is admissible iff: http 200, finish_reason in the registered set,
    cached_tokens == 0 (the salt leads, so the correct value is exactly 0 — d3-accounting's
    cold rule; any hit means the harness failed, fail closed), and the served prompt tokens
    are inside the registered band [band_lo, band_hi]. Returns (ok, reason)."""
    fill = reg["run"]["fill"]
    if rnd.get("settled") is False:
        return False, "settle failed (active sources never both read 0 within the poll max)"
    if not rnd.get("ok") or rnd.get("http_status") != 200:
        return False, "http %s / ok=%s: %s" % (rnd.get("http_status"), rnd.get("ok"),
                                               (rnd.get("error") or "")[:200])
    if rnd.get("finish_reason") not in fill["finish_reasons"]:
        return False, "finish_reason %r not in %s" % (rnd.get("finish_reason"), fill["finish_reasons"])
    usage = rnd.get("usage") or {}
    details = usage.get("prompt_tokens_details")
    cached = details.get("cached_tokens") if isinstance(details, dict) else usage.get("cached_tokens")
    if cached != 0:
        return False, "cached_tokens %r != 0 (salt-leading prompts must be cold; a hit is a " \
                      "harness defect)" % (cached,)
    served = (rnd.get("usage") or {}).get("prompt_tokens")
    lo, hi = fill["band_lo"], fill["band_hi"]
    if served is None or not (lo <= served <= hi):
        return False, "served prompt_tokens %r outside [%d, %d]" % (served, lo, hi)
    return True, ""


def block_admissible(block, reg):
    """A block's fill is admissible iff it completed 4/4 registered rounds, every round is
    admissible, the block was not aborted, and the fill reached the registered token floor."""
    if block.get("aborted"):
        return False, "block aborted: %s" % block["aborted"]
    rounds = block.get("rounds") or []
    if len(rounds) != int(reg["run"]["fill"]["rounds"]):
        return False, "block has %d rounds, registered %d" % (len(rounds), reg["run"]["fill"]["rounds"])
    for rnd in rounds:
        ok, why = round_admissible(rnd, reg)
        if not ok:
            return False, "round %s inadmissible: %s" % (rnd.get("round"), why)
    total = sum((r.get("usage") or {}).get("prompt_tokens") or 0 for r in rounds)
    if total < int(reg["run"]["fill"]["fill_floor_tokens"]):
        return False, "fill total %d tokens < floor %d" % (total, reg["run"]["fill"]["fill_floor_tokens"])
    return True, ""


# --------------------------------------------------------------------- the statistic (exact)

def marginal_rates(block, reg):
    """The exact per-round statistic. Rate(r) = (committed_after_settle(r) -
    committed_before(r)) / served_prompt_tokens(r), in B/token (the committed readings are
    already bytes), where before(1) is the
    block's baseline (post-warmup settle) and before(r>1) is committed_after_settle(r-1).
    No means of means: every number is a difference of two recorded readings divided by a
    recorded served count."""
    out = []
    prev = block.get("baseline_committed_bytes")
    for rnd in block.get("rounds") or []:
        after = rnd.get("committed_after_bytes")
        served = (rnd.get("usage") or {}).get("prompt_tokens")
        if prev is None or after is None or not served:
            out.append(None)
        else:
            out.append((after - prev) / served)   # bytes / tokens = B/token
        prev = after
    return out


def fill_rate(block, reg):
    """Block-level rate: (final - baseline) / total served tokens, B/token."""
    base = block.get("baseline_committed_bytes")
    final = block.get("final_committed_bytes")
    rounds = block.get("rounds") or []
    total = sum((r.get("usage") or {}).get("prompt_tokens") or 0 for r in rounds)
    if base is None or final is None or not total:
        return None
    return (final - base) / total   # bytes / tokens = B/token


def fill_total_tokens(block, reg):
    return sum((r.get("usage") or {}).get("prompt_tokens") or 0 for r in block.get("rounds") or [])


# --------------------------------------------------------------------- MDE

def mde_decision(summary, reg):
    """The one-time, raise-only MDE check after the first A block (the ggu bar pattern).
    Base MDE is registered; it may be RAISED once, before the first B block, by the observed
    within-fill round-rate scatter of the first A block: mad_ratio > raise_trigger ->
    MDE = min(cap, 2*mad_ratio), else the base stands. Never lowered. Returns the dict the
    driver writes to results/mde-decision.json before the first B block."""
    dec = {"base": reg["decision_rule"]["mde_base"], "cap": reg["decision_rule"]["mde_cap"],
           "trigger": reg["decision_rule"]["mde_raise_trigger"], "mad_ratio": None,
           "mde": reg["decision_rule"]["mde_base"], "raised": False, "note": ""}
    a1 = next((b for b in summary.get("blocks", []) if b.get("block") == "A1"), None)
    if a1 is None:
        dec["note"] = "A1 not present yet; base stands"
        return dec
    rates = [r for r in marginal_rates(a1, reg) if r is not None]
    if len(rates) < 3:
        dec["note"] = "fewer than 3 measurable round rates in A1; base stands"
        return dec
    s = sorted(rates)
    med = s[len(s) // 2] if len(s) % 2 else 0.5 * (s[len(s) // 2 - 1] + s[len(s) // 2])
    mad = sorted(abs(r - med) for r in rates)[len(rates) // 2]
    ratio = mad / med if med else None
    dec["mad_ratio"] = ratio
    if ratio is not None and ratio > dec["trigger"]:
        dec["mde"] = min(dec["cap"], 2 * ratio)
        dec["raised"] = True
        dec["note"] = "A1 within-fill scatter mad_ratio %.4f > %.4f -> MDE raised to %.4f" % (
            ratio, dec["trigger"], dec["mde"])
    else:
        dec["note"] = "A1 within-fill scatter mad_ratio %s <= %.4f -> base MDE stands" % (
            ("%.4f" % ratio) if ratio is not None else "unmeasurable", dec["trigger"])
    return dec


# --------------------------------------------------------------------- failure scan

FAILURE_SESSION_MARKERS = ("waiting for capacity",)


def failure_scan(summary, reg):
    """The registered failure signatures. First hit decides FAILURE; the run is withdrawn and
    the report names the signature and the block/round it appeared in."""
    for block in summary.get("blocks", []):
        bid = block.get("block")
        if block.get("serve_fail"):
            return "FAILURE", "serve failure in %s: %s" % (bid, block.get("serve_fail"))
        if block.get("hardware_fault"):
            return "FAILURE", "hardware fault in %s: %s" % (bid, block.get("hardware_fault"))
        if block.get("guard_restarts"):
            return "FAILURE", "guard restarted in %s (a supervised failure)" % bid
        if block.get("program_sha_mismatch"):
            return "FAILURE", "program sha mismatch in %s: box %s != pin %s" % (
                bid, block.get("program_sha_mismatch"), reg["subject"]["arm_b"]["program_sha256"])
        for rnd in block.get("rounds") or []:
            err = (rnd.get("error") or "")
            if rnd.get("http_status") == 503 or any(m in err for m in FAILURE_SESSION_MARKERS):
                return "FAILURE", "session refusal in %s round %s: http %s %s" % (
                    bid, rnd.get("round"), rnd.get("http_status"), err[:200])
    if summary.get("lease_held"):
        return "FAILURE", "a foreign peer held :8402 — %s" % summary["lease_held"]
    return None, ""


# --------------------------------------------------------------------- verdict

def decide(summary, reg):
    """The registered verdict order. FAILURE, then INCOMPLETE(deadline), then ABORTED_POOL,
    then INCOMPLETE(count), then PASS/REFUTED/INCONCLUSIVE. ABORTED_POOL sits above the count
    clause because a pool-aborted block is inadmissible by construction and each arm has two
    blocks — the count clause would otherwise make ABORTED_POOL unreachable. A value between
    thresholds is its own registered verdict, never a rounding decision."""
    verdict, why = failure_scan(summary, reg)
    if verdict:
        return {"verdict": verdict, "rule": why, "rates": {}}
    if summary.get("deadline_exceeded"):
        return {"verdict": "INCOMPLETE", "rule": "the wall exceeded the registered deadline",
                "rates": {}}
    blocks = {b.get("block"): b for b in summary.get("blocks", [])}
    adm = {}
    for bid, b in blocks.items():
        adm[bid] = block_admissible(b, reg)
    pool_aborts = [bid for bid, b in blocks.items() if (b.get("aborted") or "").startswith("pool")]
    if pool_aborts:
        arms = sorted({("A" if bid.startswith("A") else "B") for bid in pool_aborts})
        return {"verdict": "ABORTED_POOL",
                "rule": "pool abort (> %.1f GiB committed) in block(s) %s (arm(s) %s); the fill "
                        "did not complete inside the registered abort margin" % (
                            reg["run"]["pool_abort_gib"], ", ".join(sorted(pool_aborts)),
                            ",".join(arms)),
                "rates": _rates_table(summary, reg, adm)}
    arm_a = [bid for bid in ("A1", "A2") if bid in blocks]
    arm_b = [bid for bid in ("B1", "B2") if bid in blocks]
    a_ok = [bid for bid in arm_a if adm[bid][0]]
    b_ok = [bid for bid in arm_b if adm[bid][0]]
    if len(a_ok) < 2 or len(b_ok) < 2:
        detail = "; ".join("%s: %s" % (bid, why_b) for bid, (ok, why_b) in sorted(adm.items())
                           if not ok) or "no blocks recorded"
        return {"verdict": "INCOMPLETE",
                "rule": "fewer than 2 admissible blocks per arm (need >=2 each): %s" % detail,
                "rates": {}}
    rates = _rates_table(summary, reg, adm)
    med_a = _median([rates[bid]["fill_rate_b_per_token"] for bid in a_ok])
    med_b = _median([rates[bid]["fill_rate_b_per_token"] for bid in b_ok])
    mde = (summary.get("mde_decision") or {}).get("mde", reg["decision_rule"]["mde_base"])
    if med_a is None or med_b is None:
        return {"verdict": "INCOMPLETE", "rule": "fill rate unmeasurable", "rates": rates}
    if med_b <= med_a * (1.0 - mde):
        return {"verdict": "PASS",
                "rule": "median fill rate arm B %.1f B/token <= arm A %.1f B/token x (1 - %.3f)"
                        " = %.1f: the KV halving shows up in committed at 4x192K" % (
                            med_b, med_a, mde, med_a * (1 - mde)),
                "rates": rates}
    if med_b >= med_a:
        return {"verdict": "REFUTED",
                "rule": "median fill rate arm B %.1f B/token >= arm A %.1f B/token: the KV-byte "
                        "halving does not show up in committed growth (point estimate; the "
                        "window's power is 2 fills per arm)" % (med_b, med_a),
                "rates": rates}
    return {"verdict": "INCONCLUSIVE",
            "rule": "reduction %.1f%% is positive but below the MDE %.3f "
                    "(B %.1f vs A %.1f B/token); reported as such" % (
                        100 * (1 - med_b / med_a), mde, med_b, med_a),
            "rates": rates}


def _rates_table(summary, reg, adm):
    out = {}
    for b in summary.get("blocks", []):
        bid = b.get("block")
        out[bid] = {"admissible": adm.get(bid, (False, ""))[0],
                    "admissibility": adm.get(bid, (False, ""))[1],
                    "fill_rate_b_per_token": fill_rate(b, reg),
                    "fill_total_tokens": fill_total_tokens(b, reg),
                    "baseline_committed_gib": gib(b.get("baseline_committed_bytes")),
                    "final_committed_gib": gib(b.get("final_committed_bytes")),
                    "marginal_rates_b_per_token": marginal_rates(b, reg)}
    return out


def _median(xs):
    s = sorted(x for x in xs if x is not None)
    if not s:
        return None
    return s[len(s) // 2] if len(s) % 2 else 0.5 * (s[len(s) // 2 - 1] + s[len(s) // 2])


# --------------------------------------------------------------------- render / write

def render(summary, reg):
    d = decide(summary, reg)
    lines = ["apu-kv-fp4-deck-20261209 — analysis",
             "verdict: %s" % d["verdict"],
             "rule applied: %s" % d["rule"],
             "MDE: %s" % json.dumps(summary.get("mde_decision", {})),
             "",
             "per block (fill_rate = (final-baseline) / total served tokens, B/token):"]
    for bid in sorted(d["rates"]):
        r = d["rates"][bid]
        fill = r["fill_rate_b_per_token"]
        lines.append("  %s admissible=%s fill=%s B/token tokens=%s baseline=%s GiB final=%s GiB"
                     % (bid, r["admissible"],
                        ("%.1f" % fill) if fill is not None else "n/a (fill incomplete)",
                        r["fill_total_tokens"],
                        _f(r["baseline_committed_gib"]), _f(r["final_committed_gib"])))
        lines.append("      per-round marginal B/token: %s"
                     % ", ".join(_f(x, 1) for x in r["marginal_rates_b_per_token"]))
        if not r["admissible"]:
            lines.append("      INADMISSIBLE: %s" % r["admissibility"])
    lines.append("")
    am = reg["run"]["abort_margins"]
    lines.append("abort margin: limit %.1f GiB, abort %.1f GiB, headroom to limit %.1f GiB"
                 % (am["limit_gib"], reg["run"]["pool_abort_gib"], am["headroom_to_limit_gib"]))
    lines.append("  basis: %s" % am["basis"])
    lines.append("  vs fp8 pessimistic projection: %s" % am["vs_fp8_projection"])
    lines.append("  vs fp8 optimistic reading: %s" % am["vs_fp8_optimistic"])
    return "\n".join(lines)


def _f(x, nd=3):
    return "None" if x is None else ("%.*f" % (nd, x))


def write_summary(result_dir, name, doc):
    """The ONE write path: .tmp + fsync + rename (trap 36: never judge a file a run did not
    finish writing)."""
    os.makedirs(result_dir, exist_ok=True)
    final = os.path.join(result_dir, name)
    tmp = final + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(doc, fh, indent=1, sort_keys=True, default=str)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, final)
    return final


# --------------------------------------------------------------------- selftest fixtures

def _fake_round(rnd, served, cached=0, committed_after=None, ok=True, http=200, finish="stop"):
    return {"round": rnd, "ok": ok, "http_status": http, "finish_reason": finish,
            "error": None if ok else "injected", "committed_after_bytes": committed_after,
            "usage": {"prompt_tokens": served, "completion_tokens": 8,
                      "prompt_tokens_details": {"cached_tokens": cached}}}


def _fake_block(bid, base_gib, rates, tokens=196500, aborted=None):
    """A block whose rounds hit the given per-round B/token rates from the baseline."""
    committed = int(base_gib * 2 ** 30)
    rounds = []
    for i, rate in enumerate(rates, 1):
        committed += int(rate * tokens)
        rounds.append(_fake_round(i, tokens, committed_after=committed))
    return {"block": bid, "aborted": aborted, "baseline_committed_bytes": int(base_gib * 2 ** 30),
            "final_committed_bytes": committed, "rounds": rounds}


def fixtures(reg):
    """Synthetic summaries, one per verdict, judged through the SAME decide() a live run goes
    through. Rates: fp8 ~24,044 B/token (docs/52 cold fit), fp4 ~16,492 (the registered
    derived prediction) — these fixtures test the RULE, they are not measurements."""
    A8 = 24044.0
    B4 = 16492.0
    out = {}
    # PASS: both arms complete 2 blocks, B is 31% below A
    out["pass"] = {"blocks": [_fake_block("A1", 19.7, [A8] * 4), _fake_block("A2", 19.6, [A8] * 4),
                              _fake_block("B1", 19.7, [B4] * 4), _fake_block("B2", 19.6, [B4] * 4)],
                   "mde_decision": {"mde": reg["decision_rule"]["mde_base"]}}
    # REFUTED: B at or above A
    out["refuted"] = {"blocks": [_fake_block("A1", 19.7, [A8] * 4), _fake_block("A2", 19.6, [A8] * 4),
                                 _fake_block("B1", 19.7, [A8] * 4), _fake_block("B2", 19.6, [A8] * 4)],
                      "mde_decision": {"mde": reg["decision_rule"]["mde_base"]}}
    # INCONCLUSIVE: B 2% below A, under the 5% MDE
    out["inconclusive"] = {"blocks": [_fake_block("A1", 19.7, [A8] * 4),
                                      _fake_block("A2", 19.6, [A8] * 4),
                                      _fake_block("B1", 19.7, [A8 * 0.98] * 4),
                                      _fake_block("B2", 19.6, [A8 * 0.98] * 4)],
                           "mde_decision": {"mde": reg["decision_rule"]["mde_base"]}}
    # ABORTED_POOL: a B block aborts after round 2
    blk = _fake_block("B1", 19.7, [A8] * 4, aborted="pool")
    out["aborted_pool"] = {"blocks": [_fake_block("A1", 19.7, [A8] * 4),
                                      _fake_block("A2", 19.6, [A8] * 4), blk,
                                      _fake_block("B2", 19.6, [B4] * 4)],
                           "mde_decision": {"mde": reg["decision_rule"]["mde_base"]}}
    # INCOMPLETE: one arm has a warm round (cached_tokens != 0) -> inadmissible
    blk = _fake_block("B1", 19.7, [B4] * 4)
    blk["rounds"][2]["usage"]["prompt_tokens_details"]["cached_tokens"] = 8192
    out["incomplete_warm_round"] = {
        "blocks": [_fake_block("A1", 19.7, [A8] * 4), _fake_block("A2", 19.6, [A8] * 4), blk,
                   _fake_block("B2", 19.6, [B4] * 4)],
        "mde_decision": {"mde": reg["decision_rule"]["mde_base"]}}
    # FAILURE: a 503 session refusal
    blk = _fake_block("A1", 19.7, [A8] * 4)
    blk["rounds"][1] = _fake_round(2, 196500, ok=False, http=503, finish=None)
    blk["rounds"][1]["error"] = "waiting for capacity"
    out["failure_refusal"] = {"blocks": [blk, _fake_block("A2", 19.6, [A8] * 4),
                                         _fake_block("B1", 19.7, [B4] * 4),
                                         _fake_block("B2", 19.6, [B4] * 4)],
                              "mde_decision": {"mde": reg["decision_rule"]["mde_base"]}}
    return out


EXPECTED = {"pass": "PASS", "refuted": "REFUTED", "inconclusive": "INCONCLUSIVE",
            "aborted_pool": "ABORTED_POOL", "incomplete_warm_round": "INCOMPLETE",
            "failure_refusal": "FAILURE"}


def selftest():
    reg, sha = load_registration()
    A8, B4 = 24044.0, 16492.0
    fails = []
    for name, want in EXPECTED.items():
        got = decide(fixtures(reg)[name], reg)
        if got["verdict"] != want:
            fails.append("fixture %s judged %s, registered expectation %s (%s)"
                         % (name, got["verdict"], want, got["rule"][:160]))
    # the prompt builder: all 16 prompts distinct, salt leads, deterministic
    seen = {}
    for bid in ("A1", "B1", "B2", "A2"):
        for r in range(1, 5):
            p = prompt_for(bid, r, 10)
            if p in seen:
                fails.append("prompt collision %s r%d == %s" % (bid, r, seen[p]))
            seen[p] = "%s r%d" % (bid, r)
            if not p.startswith(salt_for(bid, r)):
                fails.append("salt does not lead the prompt for %s r%d" % (bid, r))
    # the statistic is a difference of readings, not a mean
    blk = _fake_block("A1", 19.7, [20000.0, 24000.0, 28000.0, 32000.0])
    rates = marginal_rates(blk, reg)
    want = [20000.0, 24000.0, 28000.0, 32000.0]
    if rates != want:
        fails.append("marginal_rates %r != %r" % (rates, want))
    fr = fill_rate(blk, reg)
    if abs(fr - 26000.0) > 1e-6:
        fails.append("fill_rate %r != 26000.0 (the total-difference rate)" % fr)
    # MDE: raise-only, and it never lowers
    s = {"blocks": [_fake_block("A1", 19.7, [A8, A8, A8, A8])]}
    dec = mde_decision(s, reg)
    if dec["mde"] != reg["decision_rule"]["mde_base"] or dec["raised"]:
        fails.append("flat A1 rates must keep the base MDE: %r" % dec)
    s = {"blocks": [_fake_block("A1", 19.7, [A8 * 0.5, A8, A8 * 1.5, A8 * 2.0])]}
    dec = mde_decision(s, reg)
    if not (dec["raised"] and dec["mde"] <= reg["decision_rule"]["mde_cap"]):
        fails.append("scattered A1 rates must raise the MDE up to the cap: %r" % dec)
    print("analyze selftest: %d fixtures + builder/statistic/MDE checks, %d failures"
          % (len(EXPECTED), len(fails)))
    for x in fails:
        print("FAIL", x)
    return 1 if fails else 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    reg, sha = load_registration()
    print("registration sha256", sha)
    print("verdicts:", ", ".join(EXPECTED))
    for bid in ("A1", "B1", "B2", "A2"):
        for r in range(1, 5):
            print("salt %s r%d: %r" % (bid, r, salt_for(bid, r)))
