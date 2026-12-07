#!/usr/bin/env python3
"""window.py — apu-deployed-d3-decode-20261207 driver.

The deployed program (`Inkling-attnv2-pool64`, llm.loom `c8ab834b…`) served at `draft_depth 0` and then
at `draft_depth 3`, measured at the two decode depths PROTOCOL.md registers. Adapted from
`../apu-ref-d0-decode-20261207/window.py` (same pipeline, same artefact set) with the arms collapsed onto
ONE package and four things added, because this window's stop rule needs them:

  * a pool reader (`pool_snapshot`, the /v1/status + /metrics parse from
    `../apu192k-20261203/snap192k.py`) before and after EVERY probe — §6.3 aborts the window at
    `analyze.POOL_STOP_GIB`, which is AGENTS trap 45's 21.4-GiB-retention failure mode made a number;
  * the spec-decoding acceptance counters (`draft_proposed_tokens` / `draft_accepted_inputs` off
    `/metrics`, the same fields `../apu-draft-recheck-20261203/driver.py:39` used) differenced across
    each probe, so acceptance is measured per run rather than quoted from an old record;
  * `finish_reason` captured on every leg (task step 2: "acceptance/finish reasons if the API reports
    them" — it does, on `choices[0].finish_reason`);
  * per-arm `PROBE_TIMEOUT`: 900 s for a d0 serve (the reused window's value; its serve answered in
    11.7 s) and 2400 s for the d3 serve, because the first d3 registration compiles the drafter kernels
    (`../apu-draft-recheck-20261203/driver.py:35` set the same 2400 for the same reason).

Pipeline (PROTOCOL.md §4, executed order A B B A — arm A is live at start and is the restore target):

    preflight      host, the two units, one-serve invariant, both deck pins, the shared program pin,
                   the serve-tool pin, the live unit's --model=, /v1/models, dmesg + pool baselines
    block 1 (A)    the live d0 service, measured with no restart
    deploy arm B   serve_deck.sh <the d3 render> -> registration=ready -> zero compile errors ->
                   391 -> revert-on-failure; a refusal here is the answer (task acceptance rule 4)
    blocks 2, 3    the two arm-B blocks, one service incarnation
    restore arm A  serve_deck.sh <the production d0 deck> + the §6.5 verification battery (program sha,
                   models, 391, the pool-return gate)
    block 4 (A)    the second arm-A block, measured on the restored service
    verify         the closing ss snapshot

Nothing here takes the decision: analyze.py computes it from results/<runid>/runs.jsonl.
"""
import atexit
import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze                                                    # the registered statistic

HOST = "strix-play"
SSH_TARGET = "austinsr@192.168.6.143"
SSH_OPTS = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15"]
REPO_DIR = Path(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = REPO_DIR.parent.parent.parent                       # the loom-optimized checkout
URL = "http://192.168.6.143:8402"

SERVE_DECK_SH = analyze.SERVE_TOOL
SERVE_DECK_SHA = analyze.SERVE_TOOL_SHA
MEMORY_BYTES = analyze.MEMORY_BYTES
DEADLINE_MIN = 150                                              # §6.6 (the reused window's budget)
DEPLOY_ATTEMPTS = 2                                             # §6.2

# §2 arms, imported from analyze.py so the driver and the analyzer cannot hold two versions of a pin.
ARMS = {a: dict(v) for a, v in analyze.ARMS_META.items()}
# §6.2 readiness budget per arm (see the module docstring for why the d3 arm gets 2400 s).
PROBE_TIMEOUT = {"A": 900, "B": 2400}
DEPLOY_SSH_TIMEOUT = {"A": 1200, "B": 3000}
BLOCK_PLAN = analyze.BLOCK_PLAN                                 # {"A": (1,4), "B": (2,3)}
BLOCK_ORDER = sorted(((b, a) for a, bs in BLOCK_PLAN.items() for b in bs))    # 1A 2B 3B 4A

# §3 the two registered decode depths (asserted against analyze.py's expectation table by --selftest).
DEPTHS = [
    {"id": "D32", "kind": "decode", "reps": 3202, "expect_tokens": 38426, "tier_s": 30.0,
     "timeout_s": 90},
    {"id": "D132", "kind": "decode", "reps": 11002, "expect_tokens": 132026, "tier_s": 114.0,
     "timeout_s": 345},
]
FILLER = "The quick brown fox jumps over the lazy dog. "         # 45 B == 12 tokens
GIB = 2 ** 30
OBS_RE = re.compile(r'^loom_serve_model_observation_total\{([^}]*)\}\s+(\S+)')
FIELDPART = re.compile(r'field="([^"]+)"')
MODELPART = re.compile(r'model="([^"]+)"')
INCARNPART = re.compile(r'incarnation="([^"]+)"')

t_start = time.time()
RESULTS = None
_state = {"finalized": False, "restored": False, "runid": None, "preflight": None,
          "block_pools": {}}


class Abort(Exception):
    pass


# ------------------------------------------------------------------ helpers

def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def ssh(cmd, timeout=120):
    try:
        p = subprocess.run([*SSH_OPTS, SSH_TARGET, cmd], capture_output=True,
                           text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = e.stderr.decode() if isinstance(e.stderr, bytes) else (e.stderr or "")
        return 124, out, err + "\nTIMEOUT after %ss" % timeout


def http_get(path, timeout=20):
    try:
        with urllib.request.urlopen(URL + path, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode())
    except Exception as e:                                       # a dead service is data, not a crash
        return 0, {"error": "%s: %s" % (type(e).__name__, str(e)[:200])}


def http_raw(path, timeout=30):
    """Raw endpoint body (for /metrics, which is not JSON) — the snap192k.py reader."""
    try:
        with urllib.request.urlopen(urllib.request.Request(URL + path), timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")
    except Exception as e:
        return "ERROR %s: %s" % (type(e).__name__, str(e)[:200])


def jdump(name, obj):
    """Atomic write into results/<runid>/ (+ LATEST symlink): a crash never leaves half a record."""
    RESULTS.mkdir(parents=True, exist_ok=True)
    link = RESULTS.parent / "LATEST"
    try:
        if link.is_symlink() or link.exists():
            link.unlink()
        os.symlink(RESULTS.name, link)
    except OSError:
        pass
    tmp = RESULTS / (name + ".tmp")
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1, sort_keys=True)
    os.replace(tmp, RESULTS / name)


def dump_text(name, text):
    """Write a raw (non-JSON) artifact into results/<runid>/ — the metric scrapes, the ss snapshots."""
    RESULTS.mkdir(parents=True, exist_ok=True)
    with open(RESULTS / name, "w") as f:
        f.write(text if text.endswith("\n") else text + "\n")


def append_run(rec):
    RESULTS.mkdir(parents=True, exist_ok=True)
    with open(RESULTS / "runs.jsonl", "a") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())


def deadline():
    if (time.time() - t_start) / 60 > DEADLINE_MIN:
        raise Abort("global deadline %d min exceeded" % DEADLINE_MIN)


def sha_on_box(path, timeout=180):
    rc, out, _ = ssh("sha256sum %s 2>/dev/null | cut -d' ' -f1" % path, timeout=timeout)
    return out.strip() if rc == 0 else None


def deck_field(deck_path, field, default=None):
    rc, out, _ = ssh("cat %s 2>/dev/null" % deck_path, timeout=60)
    try:
        d = json.loads(out)
    except ValueError:
        return default
    if field == "name":
        return d.get("name")
    if field == "draft_depth":
        return (d.get("definition") or {}).get("draft_depth")
    return default


def live_models():
    st, d = http_get("/v1/models")
    return ([m.get("id") for m in (d.get("data") or [])] if st == 200 else None)


def live_serve_deck():
    """Which deck the live unit actually points at (ExecStart --model=... -> the deck file)."""
    rc, out, _ = ssh("sudo -n cat /etc/systemd/system/loom-serve-apu.service 2>/dev/null "
                     "| grep -m1 '^ExecStart='", timeout=60)
    for tok in out.split():
        if tok.startswith("--model="):
            return tok.split("=", 1)[1]
    return None


def ss_snapshot(tag):
    rc, out, err = ssh("sudo -n ss -tn state established '( sport = :8402 )' 2>&1", timeout=60)
    peers = [ln.split()[-1] for ln in out.splitlines()[1:] if ln.strip()]
    doc = {"tag": tag, "ts": now(), "rc": rc, "peers": peers, "raw": out,
           "stderr": err.strip()[:300] if err.strip() else None}
    jdump("ss-%s.json" % tag, doc)
    with open(RESULTS / ("ss-%s.txt" % tag), "w") as f:
        f.write(out if out.strip() else "(no output)\n")
    return doc


# ------------------------------------------------------------------ the pool + acceptance reader
# (the /v1/status + /metrics parse is tools/c2/apu192k-20261203/snap192k.py's, kept field-for-field)

def parse_metrics(text, model):
    """{field: value} for one model's observation counters, plus its incarnation."""
    out, incarnation = {}, None
    for line in text.splitlines():
        m = OBS_RE.match(line)
        if not m:
            continue
        tags, val = m.group(1), m.group(2)
        mp = MODELPART.search(tags)
        if mp is None or mp.group(1) != model:
            continue
        f = FIELDPART.search(tags)
        if f:
            try:
                out[f.group(1)] = int(float(val))
            except ValueError:
                out[f.group(1)] = val
        inc = INCARNPART.search(tags)
        if inc:
            incarnation = inc.group(1)
    return {"model": model, "incarnation": incarnation, "fields": out}


def pool_snapshot(model):
    """Pool static + the draft counters for one model, from one /v1/status + one /metrics read.

    loom-serve keeps pool state only while the process is alive, so every read here is a read of the
    arm that is live right now — which is exactly what the §6.3 stop rule and the §6.5 restore gate
    need. Returns None if the model is not in /v1/status (that is a readiness failure, §6.2).
    """
    st, doc = http_get("/v1/status")
    if st != 200:
        return None
    entry = next((m for m in (doc.get("data") or []) if m.get("id") == model), None)
    if entry is None:
        return None
    pools = (((doc.get("server") or {}).get("resources") or {}).get("pools")) or []
    mem = (pools[0].get("memory") or {}) if pools else {}
    ret = mem.get("retained") or {}
    snap = {
        "ts": now(), "model": model,
        "registration": (entry.get("loom") or {}).get("registration"),
        "context_length": entry.get("context_length"),
        "compile_errors": (entry.get("loom") or {}).get("compilation", {}).get("errors"),
        "pool_backing": mem.get("backing"),
        "limit_gib": _gib(ret.get("limit_bytes")),
        "reserved_gib": _gib(ret.get("reserved_bytes")),
        "committed_gib": _gib(ret.get("committed_bytes")),
        "cached_gib": _gib(ret.get("cached_bytes")),
        "peak_gib": _gib(ret.get("peak_bytes")),
        "pending_gib": _gib(ret.get("pending_bytes")),
    }
    if not pools:
        snap["note"] = "/v1/status carried no server.resources.pools entry"
    return snap


def _gib(b):
    return round(b / GIB, 6) if isinstance(b, (int, float)) else None


def draft_counters(model, tag=None):
    """The spec-decoding counters (draft_proposed_tokens / draft_accepted_inputs) for one model.

    The raw lines for that model are also written out (`metrics-<tag>.txt`) because the counters are the
    only evidence of acceptance the API offers: attempt 1 measured `draft_accepted_inputs` rising at the
    d3 arm while `draft_proposed_tokens` was **absent** from the scrape, and a parsed `null` and a
    missing field are indistinguishable unless the bytes are kept (the rate itself is then not
    computable — see PROTOCOL §3 "acceptance" and analyze.acceptance_pct).
    """
    raw = http_raw("/metrics")
    m = parse_metrics(raw, model)
    if tag:
        lines = [ln for ln in raw.splitlines() if 'model="%s"' % model in ln]
        dump_text("metrics-%s.txt" % tag, "\n".join(lines[:200]) or raw[:4000])
    return {"model": model, "incarnation": m.get("incarnation"),
            "proposed": m["fields"].get("draft_proposed_tokens"),
            "accepted": m["fields"].get("draft_accepted_inputs")}


def acceptance_delta(before, after):
    """Delta of the two draft counters across one probe.

    A counter that is *absent* from the scrape is reported as None, never folded into 0 — attempt 1's d3
    arm published `draft_accepted_inputs` without `draft_proposed_tokens`, and `proposed=0/accepted=41`
    would have read as "41 tokens accepted from 0 proposed" instead of "the SDK did not export the
    denominator". With both counters present the rate is analyze.acceptance_pct's job, not ours.
    """
    if not before or not after:
        return None
    p0, p1 = before.get("proposed"), after.get("proposed")
    a0, a1 = before.get("accepted"), after.get("accepted")
    if p0 is None or p1 is None or a0 is None or a1 is None:
        return {"proposed": p1, "accepted": a1,
                "note": "counter absent (proposed %s -> %s, accepted %s -> %s); absolute values "
                        "reported, no rate computable"
                        % (p0, p1, a0, a1)}
    if p1 < p0 or a1 < a0:                       # counters reset mid-probe (new incarnation)
        return {"proposed": p1, "accepted": a1,
                "note": "counters decreased; incarnation %s -> %s, absolute values reported"
                        % (before.get("incarnation"), after.get("incarnation"))}
    return {"proposed": p1 - p0, "accepted": a1 - a0}


def after_snapshot(rec):
    """The post-probe pool reading in the shape analyze.restore_pool_gate consumes.

    A run record stores its pool pair as `pool.after_gib`; the gate (and §6.3) speak `cached_gib`, the
    pool_snapshot vocabulary. Attempt 1 passed the record shape to the gate and got `missing pool
    reading` — the mapping is now a function with a selftest case instead of an inline guess.
    """
    p = (rec or {}).get("pool") or {}
    if p.get("after_gib") is None:
        return None
    return {"cached_gib": p["after_gib"], "committed_gib": p.get("committed_after_gib"),
            "registration": p.get("registration_after")}


def check_pool_stop(snap, where):
    """§6.3: a pool `cached` read over analyze.POOL_STOP_GIB ends the window (trap 45's signature)."""
    if snap is None:
        raise Abort("%s: /v1/status stopped reporting the live model (registration lost)" % where)
    if snap.get("registration") != "ready":
        raise Abort("%s: registration=%s, not ready (§6.2)" % (where, snap.get("registration")))
    if snap["cached_gib"] is not None and snap["cached_gib"] > analyze.POOL_STOP_GIB:
        jdump("pool-stop.json", {"where": where, "ts": now(), "limit_gib": analyze.POOL_STOP_GIB,
                                 "reading": snap})
        raise Abort("%s: pool cached %.3f GiB exceeds the registered %.1f GiB stop rule (trap 45) "
                    "— window ends and restores" % (where, snap["cached_gib"], analyze.POOL_STOP_GIB))


# ------------------------------------------------------------------ preflight (§6.1)

def preflight():
    rc, hostname, _ = ssh("hostname", timeout=30)
    if hostname.strip() != HOST:
        raise Abort("ssh target is %r, expected %r" % (hostname.strip(), HOST))
    p = {"hostname": hostname.strip(), "url": URL, "ssh": SSH_TARGET,
         "arms_are_one_program": ARMS["A"]["llm_sha"] == ARMS["B"]["llm_sha"] == analyze.PROGRAM_SHA}
    if not p["arms_are_one_program"]:
        raise Abort("the two arms do not name the same llm.loom in analyze.py")

    rc, out, _ = ssh("systemctl is-active loom-serve-apu loom-pool-guard-apu 2>&1", timeout=30)
    p["units"] = out.split()
    if out.split() != ["active", "active"]:
        raise Abort("the two permitted units are not both active: %s" % out.strip())

    rc, out, _ = ssh("pgrep -af '[l]oom-serve --device' 2>/dev/null | head -20", timeout=30)
    procs = [ln for ln in out.splitlines() if ln.strip()]
    p["serve_processes"] = procs
    p["n_serve_processes"] = len(procs)
    if len(procs) != 1:                                          # §6.7 one lane on the box
        raise Abort("%d loom-serve processes (expected exactly 1): %s" % (len(procs), procs))

    p["serve_deck_sh_sha"] = sha_on_box(SERVE_DECK_SH)
    if p["serve_deck_sh_sha"] != SERVE_DECK_SHA:
        raise Abort("serve_deck.sh sha %s != the registered %s" % (p["serve_deck_sh_sha"],
                                                                   SERVE_DECK_SHA))
    for arm, a in ARMS.items():
        p["arm_%s_deck_sha" % arm] = sha_on_box(a["deck"])
        if p["arm_%s_deck_sha" % arm] != a["deck_sha"]:
            raise Abort("arm %s deck sha %s != registered %s"
                        % (arm, p["arm_%s_deck_sha" % arm], a["deck_sha"]))
        if deck_field(a["deck"], "name") != a["model"]:
            raise Abort("arm %s deck names %r, protocol registers %r"
                        % (arm, deck_field(a["deck"], "name"), a["model"]))
        if deck_field(a["deck"], "draft_depth") != a["draft_depth"]:
            raise Abort("arm %s deck declares draft_depth %s, protocol registers %s"
                        % (arm, deck_field(a["deck"], "draft_depth"), a["draft_depth"]))
    p["program_sha_on_disk"] = sha_on_box(ARMS["A"]["pkg"] + "/program/llm.loom", timeout=600)
    if p["program_sha_on_disk"] != analyze.PROGRAM_SHA:          # the shared pin, read once
        raise Abort("the package llm.loom is %s, not the registered %s"
                    % (p["program_sha_on_disk"], analyze.PROGRAM_SHA))
    p["pkg"] = ARMS["A"]["pkg"]

    p["live_deck"] = live_serve_deck()
    p["live_deck_is_arm_A_deck"] = (p["live_deck"] == ARMS["A"]["deck"])
    if not p["live_deck_is_arm_A_deck"]:                          # §4: block 1 is arm A, no restart
        raise Abort("the live serve points at %s, not the arm-A deck %s — block 1 would not measure "
                    "arm A" % (p["live_deck"], ARMS["A"]["deck"]))
    p["models"] = live_models()
    if not p["models"] or ARMS["A"]["model"] not in p["models"]:
        raise Abort("/v1/models is %s, expected it to contain %s" % (p["models"], ARMS["A"]["model"]))

    rc, out, _ = ssh("sudo -n dmesg 2>/dev/null | grep -cE 'page fault|GCVM|gpu reset' || true",
                     timeout=60)
    p["dmesg_gpu_events_baseline"] = out.strip()
    rc, out, _ = ssh("free -b | awk 'NR==2{print $7}'", timeout=30)
    p["mem_available_bytes"] = out.strip()
    base = pool_snapshot(ARMS["A"]["model"])
    if base is None:
        raise Abort("preflight could not read the pool for %s" % ARMS["A"]["model"])
    p["pool_baseline"] = base
    p["draft_baseline"] = draft_counters(ARMS["A"]["model"], tag="preflight")
    check_pool_stop(base, "preflight")
    jdump("preflight.json", p)
    return p


# ------------------------------------------------------------------ serving an arm

def serve(arm, label):
    a = ARMS[arm]
    t0 = time.time()
    cmd = ("cd %s && PROBE_TIMEOUT=%d ./serve_deck.sh %s %s %s %s"
           % (os.path.dirname(SERVE_DECK_SH), PROBE_TIMEOUT[arm], a["deck"], a["model"],
              MEMORY_BYTES, label))
    rc, out, err = ssh(cmd, timeout=DEPLOY_SSH_TIMEOUT[arm])
    return {"label": label, "arm": arm, "deck": a["deck"], "deck_sha": a["deck_sha"],
            "model": a["model"], "memory_bytes": MEMORY_BYTES,
            "probe_timeout": PROBE_TIMEOUT[arm], "rc": rc,
            "seconds": round(time.time() - t0, 1), "out": out[-6000:], "stderr": err[-1500:]}


def deploy_arm(arm, label):
    """Serve one arm (2 attempts, §6.2) and verify what the service is now using. For arm B this is the
    answer to 'does the deployed program come up at draft_depth 3': serve_deck.sh prints its own reason
    and reverts, and that text is kept verbatim (task acceptance rule 4)."""
    a = ARMS[arm]
    attempts = []
    for i in range(1, DEPLOY_ATTEMPTS + 1):
        doc = serve(arm, "%s-%d" % (label, i))
        attempts.append(doc)
        if doc["rc"] == 0:
            break
        time.sleep(5)
    out = {"arm": arm, "attempts": attempts, "ok": bool(attempts) and attempts[-1]["rc"] == 0}
    if not out["ok"]:
        jdump("deploy-arm-%s.json" % arm.lower(), out)
        raise Abort("arm %s (draft_depth %s) failed readiness %d times — the d3 serve is REFUSED and "
                    "that is the answer, not something to force (see results/deploy-arm-%s.json)"
                    % (arm, a["draft_depth"], len(attempts), arm.lower()))
    out["program_sha_on_box"] = sha_on_box(a["pkg"] + "/program/llm.loom", timeout=600)
    out["program_sha_matches_arm"] = out["program_sha_on_box"] == a["llm_sha"]
    out["models"] = live_models()
    out["pool"] = pool_snapshot(a["model"])
    out["draft_counters"] = draft_counters(a["model"], tag="deploy-arm-%s" % arm.lower())
    if not out["program_sha_matches_arm"]:
        jdump("deploy-arm-%s.json" % arm.lower(), out)
        raise Abort("after serving arm %s its package llm.loom is %s, not %s"
                    % (arm, out["program_sha_on_box"], a["llm_sha"]))
    if a["model"] not in (out["models"] or []):
        jdump("deploy-arm-%s.json" % arm.lower(), out)
        raise Abort("after serving arm %s /v1/models lists %s, not %s"
                    % (arm, out["models"], a["model"]))
    check_pool_stop(out["pool"], "deploy arm %s" % arm)
    jdump("deploy-arm-%s.json" % arm.lower(), out)
    return out


# ------------------------------------------------------------------ measurement (§3)

def ask(arm, content, max_tokens, timeout):
    """One /v1/chat/completions call. A failed leg is data, not a crash: the record is kept and the
    caller voids it (record first, enforce second)."""
    body = json.dumps({"model": ARMS[arm]["model"],
                       "messages": [{"role": "user", "content": content}],
                       "max_tokens": max_tokens, "temperature": 1.0, "stream": False}).encode()
    req = urllib.request.Request(URL + "/v1/chat/completions", body,
                                 {"Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as f:
            raw = f.read().decode()
    except Exception as e:
        return {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200]),
                "wall": round(time.time() - t0, 2), "pt": None, "ct": None, "cached": None,
                "finish_reason": None}
    wall = round(time.time() - t0, 2)
    try:
        d = json.loads(raw)
    except ValueError:
        return {"ok": False, "error": "unparseable response: %r" % raw[:200], "wall": wall,
                "pt": None, "ct": None, "cached": None, "finish_reason": None}
    u = d.get("usage") or {}
    if "prompt_tokens" not in u:
        return {"ok": False, "error": "no usage.prompt_tokens: %s" % json.dumps(d)[:200],
                "wall": wall, "pt": None, "ct": None, "cached": None, "finish_reason": None}
    ch = (d.get("choices") or [{}])[0]
    return {"ok": True, "error": None, "wall": wall, "pt": u["prompt_tokens"],
            "ct": u.get("completion_tokens"),
            "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0),
            "finish_reason": ch.get("finish_reason")}


def decode_probe(arm, block, depth):
    """§3: two warm-ups establish the cached prefix, then the (8, 256) pair;
    decode_tps = d_tokens / d_wall so the shared prefix's prefill cancels between the legs.
    Pool and draft counters are read on both sides of the pair, so every run carries its own."""
    content = FILLER * depth["reps"] + "\n\nReply with a short sentence about foxes."
    pool_before = pool_snapshot(ARMS[arm]["model"])
    draft_before = draft_counters(ARMS[arm]["model"], tag="probe-%s-%s-%s-before"
                                  % (arm, block, depth["id"]))
    t0 = time.time()
    legs = [ask(arm, content, 1, depth["timeout_s"]) for _ in range(2)]
    a = ask(arm, content, 8, depth["timeout_s"])
    b = ask(arm, content, 256, depth["timeout_s"])
    total = round(time.time() - t0, 2)
    pool_after = pool_snapshot(ARMS[arm]["model"])
    draft_after = draft_counters(ARMS[arm]["model"], tag="probe-%s-%s-%s-after"
                                 % (arm, block, depth["id"]))

    rec = {"metric": "decode_tps", "prompt_tokens": b["pt"], "cached_tokens": b["cached"],
           "ct_8": a["ct"], "ct_256": b["ct"], "wall_8": a["wall"], "wall_256": b["wall"],
           "wall_s": b["wall"], "probe_wall_s": total,
           "leg_walls": [l["wall"] for l in legs] + [a["wall"], b["wall"]],
           "leg_errors": [l["error"] for l in legs] + [a["error"], b["error"]],
           "leg_finish_reasons": [l.get("finish_reason") for l in legs] + [a.get("finish_reason"),
                                                                           b.get("finish_reason")],
           "acceptance": acceptance_delta(draft_before, draft_after),
           "pool": ({"before_gib": pool_before["cached_gib"], "after_gib": pool_after["cached_gib"],
                     "committed_before_gib": pool_before["committed_gib"],
                     "committed_after_gib": pool_after["committed_gib"],
                     "registration_before": pool_before["registration"],
                     "registration_after": pool_after["registration"]}
                    if pool_before and pool_after else None)}
    reasons = []
    if pool_before is None or pool_after is None:
        reasons.append("pool snapshot unavailable on one side of the probe")
    if any(not l["ok"] for l in legs):
        reasons.append("warm-up leg failed: %s" % [l["error"] for l in legs if not l["ok"]])
    if not a["ok"] or not b["ok"]:
        reasons.append("measured leg failed: %s" % [l["error"] for l in (a, b) if not l["ok"]])
    else:
        dt = round(b["wall"] - a["wall"], 2)
        n = (b["ct"] or 0) - (a["ct"] or 0)
        rec["new_tokens"] = n
        rec["cached_8"] = a["cached"]
        if dt <= 0 or n <= 0:
            reasons.append("decode pair unusable (dt=%s, new_tokens=%s)" % (dt, n))
        else:
            rec["value"] = round(n / dt, 2)
        for leg, name in ((a, "leg8"), (b, "leg256")):
            if leg["cached"] is not None and leg["pt"] and leg["cached"] < 0.95 * leg["pt"]:
                reasons.append("%s cached_tokens=%s < 0.95*prompt_tokens=%s "
                               "(decode is measured on a warm prefix)" % (name, leg["cached"], leg["pt"]))
    if total > depth["timeout_s"]:
        reasons.append("probe wall %.1fs exceeds the registered budget %ss (3x the %.1fs tier)"
                       % (total, depth["timeout_s"], depth["tier_s"]))
    return rec, ("; ".join(reasons) or None)


def run_block(arm, block):
    """One block = the registered depths in the fixed order D32, D132 (§4)."""
    deadline()
    t0 = time.time()
    block_rec = {"block": block, "arm": arm, "arm_label": ARMS[arm]["label"], "start": now(),
                 "program_sha_on_box": sha_on_box(ARMS[arm]["pkg"] + "/program/llm.loom", timeout=600),
                 "models": live_models(), "depths": {}, "ss": None}
    block_rec["ss"] = ss_snapshot("block-%d-%s" % (block, arm))["peers"]
    for depth in DEPTHS:
        deadline()
        t1 = time.time()
        rec, void = decode_probe(arm, block, depth)
        rec.update({"block": block, "arm": arm, "depth": depth["id"], "ts": now(),
                    "requested_s": depth["timeout_s"], "measured_s": round(time.time() - t1, 2),
                    "void_reason": void})
        append_run(rec)
        block_rec["depths"][depth["id"]] = {"metric": rec["metric"], "value": rec.get("value"),
                                            "seconds": rec["measured_s"], "void_reason": void,
                                            "acceptance": rec["acceptance"], "pool": rec["pool"]}
        # §6.3 stop rule, checked on the way (record first, then enforce)
        if rec["pool"]:
            snap = after_snapshot(rec)
            _state["block_pools"]["%s_%s_%s" % (arm, block, depth["id"])] = snap
            check_pool_stop(snap, "block %s/%s depth %s (post-probe)" % (arm, block, depth["id"]))
    if all(v["void_reason"] for v in block_rec["depths"].values()):
        jdump("block-%d-%s.json" % (block, arm), block_rec)
        raise Abort("block %s/%s produced no usable measurement at any depth (see results)"
                    % (arm, block))
    block_rec["end"] = now()
    block_rec["wall_s"] = round(time.time() - t0, 1)
    jdump("block-%d-%s.json" % (block, arm), block_rec)
    return block_rec


# ------------------------------------------------------------------ restore + verify (§6.4, §6.5)

def restore_and_verify():
    """Restore arm A (the production d0 deck) and run the §6.5 battery. Called for block 4 and again by
    the atexit backstop, so the box is never left on the d3 deck (trap 29)."""
    if _state["restored"]:
        return None
    _state["restored"] = True
    doc = serve("A", "d3window")
    jdump("restore.json", doc)
    if doc["rc"] != 0:
        raise Abort("RESTORE FAILED (serve_deck.sh rc=%s):\n%s" % (doc["rc"], doc["out"][-2000:]))
    v = {"ts": now(), "arm": "A", "arm_label": ARMS["A"]["label"]}
    v["arm_A_deck"] = ARMS["A"]["deck"]
    v["arm_A_deck_sha"] = sha_on_box(ARMS["A"]["deck"])
    v["arm_A_deck_sha_matches"] = v["arm_A_deck_sha"] == ARMS["A"]["deck_sha"]
    v["arm_A_draft_depth"] = deck_field(ARMS["A"]["deck"], "draft_depth")
    v["arm_A_draft_depth_is_0"] = v["arm_A_draft_depth"] == 0
    v["program_sha_on_disk"] = sha_on_box(ARMS["A"]["pkg"] + "/program/llm.loom", timeout=600)
    v["program_sha_matches_arm_A"] = v["program_sha_on_disk"] == ARMS["A"]["llm_sha"]
    st, d = http_get("/v1/models")
    v["models_http"] = st
    v["model_ids"] = [m.get("id") for m in (d.get("data") or [])] if st == 200 else None
    v["models_non_empty"] = bool(v["model_ids"])
    v["served_model_is_arm_A"] = ARMS["A"]["model"] in (v["model_ids"] or [])
    st, d = http_get("/v1/status")
    v["status_http"] = st
    if st == 200:
        for m in (d.get("data") or []):
            if m.get("id") == ARMS["A"]["model"]:
                loom = m.get("loom") or {}
                v["registration"] = loom.get("registration")
                v["compile_errors"] = (loom.get("compilation") or {}).get("errors")
                v["context_length"] = m.get("context_length")
    body = json.dumps({"model": ARMS["A"]["model"],
                       "messages": [{"role": "user",
                                     "content": "What is 17 x 23? Reply with only the number."}],
                       "max_tokens": 64, "temperature": 0.0, "stream": False}).encode()
    req = urllib.request.Request(URL + "/v1/chat/completions", body,
                                 {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as f:
            txt = json.dumps(json.load(f))
        v["completion_raw"] = txt[:400]
        v["completion_contains_391"] = "391" in txt
    except Exception as e:
        v["completion_raw"] = "%s: %s" % (type(e).__name__, str(e)[:200])
        v["completion_contains_391"] = False
    rc, out, _ = ssh("systemctl is-active loom-serve-apu loom-pool-guard-apu 2>&1", timeout=30)
    v["units"] = out.split()
    rc, out, _ = ssh("sudo -n dmesg 2>/dev/null | grep -cE 'page fault|GCVM|gpu reset' || true",
                     timeout=60)
    v["dmesg_gpu_events_after"] = out.strip()
    # the pool return check (§6.5, computed by analyze.restore_pool_gate)
    pre = (_state.get("preflight") or {}).get("pool_baseline")
    block1 = (_state.get("block_pools") or {}).get("A_1_D32")
    post = pool_snapshot(ARMS["A"]["model"])
    v["pool_before_window"] = pre
    v["pool_after_restore"] = post
    ok, detail = analyze.restore_pool_gate(pre, block1, post)
    v["pool_return_ok"] = ok
    v["pool_return_detail"] = detail
    v["draft_counters_after_restore"] = draft_counters(ARMS["A"]["model"], tag="restore")
    for key in ("arm_A_deck_sha_matches", "arm_A_draft_depth_is_0", "program_sha_matches_arm_A",
                "models_non_empty", "served_model_is_arm_A", "completion_contains_391",
                "pool_return_ok"):
        if not v.get(key):
            jdump("verify-live.json", v)
            raise Abort("restore verification failed: %s (%s)" % (key, str(v.get(key))[:200]))
    if v["units"] != ["active", "active"]:
        jdump("verify-live.json", v)
        raise Abort("restore verification failed: units %s" % v["units"])
    jdump("verify-live.json", v)
    return v


def finalize():
    """atexit backstop: if the window ended without restoring, restore now (trap 29)."""
    if _state["finalized"]:
        return
    _state["finalized"] = True
    try:
        restore_and_verify()
    except Exception as e:
        try:
            jdump("finalize-error.json", {"error": repr(e), "ts": now()})
        except Exception:
            pass


# ------------------------------------------------------------------ main

def local_git_head():
    try:
        return subprocess.run(["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
                              capture_output=True, text=True, timeout=30).stdout.strip() or None
    except Exception:
        return None


def main():
    global RESULTS
    runid = os.environ.get("WINDOW_ATTEMPT") or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    _state["runid"] = runid
    RESULTS = REPO_DIR / "results" / runid
    atexit.register(finalize)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: sys.exit(1))

    run = {"window": "apu-deployed-d3-decode-20261207", "started": now(), "protocol": "PROTOCOL.md",
           "protocol_commit": local_git_head(), "runid": runid,
           "arms": {k: dict(v) for k, v in ARMS.items()},
           "block_plan": {("block_%d" % b): a for a, bs in BLOCK_PLAN.items() for b in bs}}
    try:
        run["preflight"] = preflight()
        _state["preflight"] = run["preflight"]
        ss_snapshot("before")
        run["blocks"] = {"block_1_A": run_block("A", 1)}          # the live d0 service, no restart
        run["deploy_arm_b"] = deploy_arm("B", "d3")               # <-- the d3 answer lives here
        run["blocks"]["block_2_B"] = run_block("B", 2)
        run["blocks"]["block_3_B"] = run_block("B", 3)
        run["restore"] = restore_and_verify()
        run["blocks"]["block_4_A"] = run_block("A", 4)
        run["ss_after"] = ss_snapshot("after")["peers"]
        run["ended"] = now()
        run["total_wall_s"] = round(time.time() - t_start, 1)
        _state["finalized"] = True
        jdump("window.json", run)
        return 0
    except Exception as e:
        run["error"] = repr(e)
        run["ended"] = now()
        run["total_wall_s"] = round(time.time() - t_start, 1)
        try:
            jdump("window-abort.json", run)
        except Exception:
            pass
        raise


# ------------------------------------------------------------------ selftest (pure, off-box)

def selftest():
    """Checks that need no box: the depth table matches analyze's expectations, the block order comes
    from the registered plan, the FILLER arithmetic still realizes the depths, the arms differ only in
    draft_depth, and the record writers round-trip into something analyze accepts."""
    global RESULTS
    import tempfile
    ok = True

    def check(name, cond, detail=""):
        nonlocal ok
        print(("PASS %-58s %s" % (name, detail)) if cond else ("FAIL %-58s %s" % (name, detail)))
        ok = ok and bool(cond)

    check("depth table matches analyze.EXPECTED_TOKENS/METRIC",
          all(d["expect_tokens"] == analyze.EXPECTED_TOKENS[d["id"]]
              and d["kind"] + "_tps" == analyze.METRIC[d["id"]] for d in DEPTHS),
          "depths=%s" % [d["id"] for d in DEPTHS])
    check("depth ids match analyze.DEPTHS exactly", tuple(d["id"] for d in DEPTHS) == analyze.DEPTHS,
          str(analyze.DEPTHS))
    check("no prefill depth (this window measures decode only)",
          all(d["kind"] == "decode" for d in DEPTHS), str([d["id"] for d in DEPTHS]))
    check("block order is derived from analyze.BLOCK_PLAN",
          BLOCK_ORDER == [(1, "A"), (2, "B"), (3, "B"), (4, "A")], str(BLOCK_ORDER))
    check("both arms share the one program sha analyze registers",
          ARMS["A"]["llm_sha"] == ARMS["B"]["llm_sha"] == analyze.PROGRAM_SHA,
          ARMS["A"]["llm_sha"][:16])
    check("the arms differ only in draft_depth (0 vs 3), deck and model id follow it",
          (ARMS["A"]["draft_depth"], ARMS["B"]["draft_depth"]) == (0, 3)
          and ARMS["A"]["pkg"] == ARMS["B"]["pkg"], "%s / %s" % (ARMS["A"]["pkg"], ARMS["B"]["pkg"]))
    check("every arm carries a deck, a deck sha and a model id",
          all(all(v.get(k) for k in ("pkg", "deck", "deck_sha", "model", "llm_sha"))
              for v in ARMS.values()), "")
    check("the serve tool is the pinned one, and memory_bytes matches the live unit",
          SERVE_DECK_SH == analyze.SERVE_TOOL and MEMORY_BYTES == analyze.MEMORY_BYTES, MEMORY_BYTES)
    check("both arms have a probe timeout, and the d3 arm's is the 2400 s compile budget",
          PROBE_TIMEOUT["A"] == 900 and PROBE_TIMEOUT["B"] == 2400, str(PROBE_TIMEOUT))
    for d in DEPTHS:
        dev = abs(d["reps"] * 12 - d["expect_tokens"]) / float(d["expect_tokens"])
        check("depth %s: reps*12 == prompt_tokens" % d["id"], dev <= 0.01,
              "reps=%d*12=%d vs %d (%.2f%%)" % (d["reps"], d["reps"] * 12, d["expect_tokens"],
                                                dev * 100))
    check("every depth's budget is 3x its registered tier",
          all(d["timeout_s"] >= 3 * d["tier_s"] or abs(d["timeout_s"] - round(3 * d["tier_s"])) <= 1
              for d in DEPTHS), str([(d["id"], d["tier_s"], d["timeout_s"]) for d in DEPTHS]))
    tmp = Path(tempfile.mkdtemp())
    RESULTS = tmp / "results" / "selftest"
    jdump("t.json", {"a": 1})
    check("jdump writes parseable json", json.load(open(RESULTS / "t.json")) == {"a": 1}, "")
    check("jdump maintains the LATEST symlink", (RESULTS.parent / "LATEST").is_symlink(), "")
    rows = [analyze._rec(1, "A", "D32", 35.5), analyze._rec(1, "A", "D132", 25.9),
            analyze._rec(2, "B", "D32", 40.0), analyze._rec(2, "B", "D132", 26.0),
            analyze._rec(3, "B", "D32", 40.1), analyze._rec(3, "B", "D132", 26.1),
            analyze._rec(4, "A", "D32", 35.6), analyze._rec(4, "A", "D132", 25.8)]
    for r in rows:
        append_run(r)
    got = [json.loads(l) for l in open(RESULTS / "runs.jsonl")]
    check("append_run writes all 8 records parseably", len(got) == 8, "")
    s = analyze.analyze(got)
    check("the driver's own record set is analyzable end-to-end",
          s["verdict"] in ("SHIP", "HOLD", "REGRESS"), s["verdict"])
    check("a record written by append_run keeps the pool/acceptance fields analyze renders",
          all("pool" in g and "acceptance" in g for g in got), "")
    # the mapping that attempt 1 got wrong (record shape vs snapshot shape) and the counters it mis-read
    rec_pool = analyze._rec(1, "A", "D32", 35.5,
                            pool={"before_gib": 0.075535, "after_gib": 0.024265,
                                  "committed_before_gib": 22.779419,
                                  "committed_after_gib": 22.779419,
                                  "registration_before": "ready", "registration_after": "ready"})
    snap = after_snapshot(rec_pool)
    check("after_snapshot maps a run record's pool pair to the shape restore_pool_gate consumes",
          snap == {"cached_gib": 0.024265, "committed_gib": 22.779419, "registration": "ready"},
          json.dumps(snap))
    check("after_snapshot refuses a record with no pool reading",
          after_snapshot({"pool": None}) is None and after_snapshot({}) is None, "")
    d1 = acceptance_delta({"proposed": None, "accepted": 29}, {"proposed": None, "accepted": 70})
    check("acceptance_delta reports an absent denominator as absent, not as 0",
          d1 == {"proposed": None, "accepted": 70,
                 "note": d1.get("note")} and "absent" in d1["note"], json.dumps(d1)[:96])
    d2 = acceptance_delta({"proposed": 134, "accepted": 62}, {"proposed": 300, "accepted": 150})
    check("acceptance_delta differences two complete scrapes",
          d2 == {"proposed": 166, "accepted": 88}, json.dumps(d2))
    check("analyze.acceptance_pct rates a complete pair (88/166 -> 53.01 %)",
          analyze._fmt_acc({"acceptance": d2, "acceptance_pct": analyze.acceptance_pct(d2)})
          == "53.01% 88/166", analyze._fmt_acc({"acceptance": d2,
                                                "acceptance_pct": analyze.acceptance_pct(d2)}))
    check("analyze renders an absent-denominator row as the accepted count, not 'n/a'",
          analyze._fmt_acc({"acceptance": d1, "acceptance_pct": None})
          == "70 accepted, proposed counter absent",
          analyze._fmt_acc({"acceptance": d1, "acceptance_pct": None}))
    print("selftest:", "OK" if ok else "FAILED")
    RESULTS = None
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(selftest() if "--selftest" in sys.argv else main())
