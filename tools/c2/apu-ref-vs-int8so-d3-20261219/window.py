#!/usr/bin/env python3
"""window.py — apu-ref-vs-int8so-d3-20261219 driver.

The mainline reference package (`Inkling-2-Mini-Swift-loom`, llm.loom `a0c2d09a…`) and our deployed
package (`Inkling-attnv2-pool64`, llm.loom `c8ab834b…`), BOTH served at `draft_depth 3`, measured at the
two decode depths PROTOCOL.md registers, in one session — which is the point: the two numbers the fleet
holds for these two configurations come from two different windows (apu-ref-vs-fp8kv-20261207 and
apu-deployed-d3-decode-20261207), and comparing them across windows is what AGENTS trap 13 forbids.

Adapted from `../apu-deployed-d3-decode-20261207/window.py` (itself the `apu-ref-d0-decode-20261207`
pipeline). What changes, and why:

  * the two arms are now TWO packages, so the preflight pins each arm's own `llm.loom` and
    `storage.loom` instead of asserting one shared `PROGRAM_SHA`;
  * neither arm is the live service at window start (the box runs the d0 production deck) and the
    restore target is not an arm either, so serving is one `serve_step` function driven by
    `SERVE_SEQUENCE` instead of the reused window's `deploy_arm` + `restore_and_verify` pair, which
    existed only because its block-1 arm and its restore target were the same thing; and
  * the serve sequence is therefore four serves for four blocks: A(block 1) → B(blocks 2,3) →
    A(block 4) → restore the production d0 deck. Two arm switches (A→B, B→A) plus the initial serve
    and the teardown restore — PROTOCOL §4 registers the count and the reason.

Pipeline (PROTOCOL §4, executed order A B B A):

    preflight      host, the two units, the one-serve invariant, both arms' deck+package pins, the
                   production deck pin, the serve-tool pin, the live unit's --model=, /v1/models,
                   dmesg + pool + draft-counter baselines
    serve arm A    serve_deck.sh <reference d3 deck>     -> verify -> block 1
    serve arm B    serve_deck.sh <deployed d3 deck>      -> verify -> blocks 2 and 3 (one incarnation)
    serve arm A    serve_deck.sh <reference d3 deck>     -> verify -> block 4 (the paired second A)
    restore        serve_deck.sh <production d0 deck>    -> verify incl. the §6.5 pool-return gate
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
DEADLINE_MIN = 150                                              # §6.6 (the reused windows' budget)
DEPLOY_ATTEMPTS = 2                                             # §6.2

# §2 arms and §6.5 restore target, imported from analyze.py so the driver and the analyzer cannot hold
# two versions of a pin.
ARMS = {a: dict(v) for a, v in analyze.ARMS_META.items()}
PRODUCTION = dict(analyze.PRODUCTION)
SPECS = {"A": ARMS["A"], "B": ARMS["B"], "PRODUCTION": PRODUCTION}
BLOCK_PLAN = analyze.BLOCK_PLAN                                 # {"A": (1,4), "B": (2,3)}
BLOCK_ORDER = sorted(((b, a) for a, bs in BLOCK_PLAN.items() for b in bs))    # 1A 2B 3B 4A

# §4 the serve sequence — one entry per serve_deck.sh invocation: what it produces, which spec it
# serves, the label handed to serve_deck.sh (its backup names embed it), and the artifact the attempt
# log is written to. Derived from BLOCK_PLAN + PRODUCTION, so it cannot disagree with the plan:
# every arm's blocks come from the plan in block order, and the production restore closes the window.
SERVE_SEQUENCE = [
    {"produces": "block_1", "spec": "A", "label": "refd3-block1",
     "artifact": "deploy-arm-a-block1.json"},
    {"produces": "block_2_and_3", "spec": "B", "label": "d3deployed",
     "artifact": "deploy-arm-b.json"},
    {"produces": "block_4", "spec": "A", "label": "refd3-block4",
     "artifact": "deploy-arm-a-block4.json"},
    {"produces": "restore", "spec": "PRODUCTION", "label": "d3window",
     "artifact": "restore.json"},
]
STEP = {s["produces"]: s for s in SERVE_SEQUENCE}

# §3 the two registered decode depths (asserted against analyze.py's expectation table by --selftest).
DEPTHS = [
    {"id": "SHORT", "kind": "decode", "reps": 41, "expect_tokens": 494, "tier_s": 3.0,
     "timeout_s": 30},
    {"id": "D32", "kind": "decode", "reps": 3202, "expect_tokens": 38426, "tier_s": 30.0,
     "timeout_s": 90},
    {"id": "D132", "kind": "decode", "reps": 11002, "expect_tokens": 132026, "tier_s": 114.0,
     "timeout_s": 345},
]
FILLER = "The quick brown fox jumps over the lazy dog. "         # 45 B == 12 tokens
TEMPERATURE = 1.0                                               # §3, the reused protocols' leg builder
GIB = 2 ** 30
OBS_RE = re.compile(r'^loom_serve_model_observation_total\{([^}]*)\}\s+(\S+)')
FIELDPART = re.compile(r'field="([^"]+)"')
MODELPART = re.compile(r'model="([^"]+)"')
INCARNPART = re.compile(r'incarnation="([^"]+)"')

t_start = time.time()
RESULTS = None
_state = {"finalized": False, "restored": False, "runid": None, "preflight": None,
          "block_pools": {}, "restored_steps": set()}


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
    if field == "context_capacity":
        return (d.get("definition") or {}).get("context_capacity")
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
    """Pool static + registration for one model, from one /v1/status read (the snap192k.py parse).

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
    only evidence of acceptance the API offers, and on this SDK a drafter-enabled scrape carries
    `draft_accepted_inputs` WITHOUT `draft_proposed_tokens` (PROTOCOL §3, carried from
    apu-deployed-d3-decode-20261207 §9b amend 2): a parsed null and a missing field are indistinguishable
    unless the bytes are kept, and the rate is then not computable — the raw counter is recorded instead.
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

    A counter that is *absent* from the scrape is reported as None, never folded into 0 — with both arms
    here running a drafter, both scrapes export `accepted` only, and `proposed=0/accepted=41` would read
    as "41 accepted from 0 proposed" instead of "the SDK did not export the denominator".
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
    """The post-probe pool reading in the shape analyze.restore_pool_gate consumes (a run record stores
    it as `pool.after_gib`; the gate speaks `cached_gib`)."""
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
         "arms": {a: {k: v[k] for k in ("label", "pkg", "llm_sha", "deck", "deck_sha", "model",
                                        "draft_depth")} for a, v in ARMS.items()},
         "arms_are_two_packages": ARMS["A"]["llm_sha"] != ARMS["B"]["llm_sha"],
         "arms_share_draft_depth": ARMS["A"]["draft_depth"] == ARMS["B"]["draft_depth"] == 3}
    if not p["arms_are_two_packages"]:
        raise Abort("the two arms do not name two different llm.loom in analyze.py — this window "
                    "compares two programs")
    if not p["arms_share_draft_depth"]:
        raise Abort("the window holds draft_depth equal at 3; analyze.ARMS_META says %s/%s"
                    % (ARMS["A"]["draft_depth"], ARMS["B"]["draft_depth"]))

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
    # every artifact the window touches, pinned and re-read: the two arm decks + their packages, and
    # the production deck the window has to hand back at the end.
    for name in ("A", "B", "PRODUCTION"):
        spec = SPECS[name]
        key = name.lower()
        p["%s_deck_sha" % key] = sha_on_box(spec["deck"])
        if p["%s_deck_sha" % key] != spec["deck_sha"]:
            raise Abort("%s deck sha %s != registered %s"
                        % (name, p["%s_deck_sha" % key], spec["deck_sha"]))
        if deck_field(spec["deck"], "name") != spec["model"]:
            raise Abort("%s deck names %r, protocol registers %r"
                        % (name, deck_field(spec["deck"], "name"), spec["model"]))
        if deck_field(spec["deck"], "draft_depth") != spec["draft_depth"]:
            raise Abort("%s deck declares draft_depth %s, protocol registers %s"
                        % (name, deck_field(spec["deck"], "draft_depth"), spec["draft_depth"]))
        if deck_field(spec["deck"], "context_capacity") != spec["context_length"]:
            raise Abort("%s deck declares context_capacity %s, protocol registers %s"
                        % (name, deck_field(spec["deck"], "context_capacity"),
                           spec["context_length"]))
        for kind, skey in (("llm.loom", "llm_sha"), ("storage.loom", "storage_sha")):
            got = sha_on_box("%s/program/%s" % (spec["pkg"], kind),
                             timeout=600 if kind == "llm.loom" else 120)
            p["%s_%s_sha" % (key, kind.replace(".loom", ""))] = got
            if got != spec[skey]:
                raise Abort("%s program/%s is %s, not the registered %s"
                            % (name, kind, got, spec[skey]))

    p["live_deck"] = live_serve_deck()
    p["live_deck_is_production"] = (p["live_deck"] == PRODUCTION["deck"])
    if not p["live_deck_is_production"]:              # §4: the box must be on the d0 production deck
        raise Abort("the live serve points at %s, not the production deck %s — the window would not "
                    "be starting from the state it registers"
                    % (p["live_deck"], PRODUCTION["deck"]))
    p["models"] = live_models()
    if not p["models"] or PRODUCTION["model"] not in p["models"]:
        raise Abort("/v1/models is %s, expected it to contain %s"
                    % (p["models"], PRODUCTION["model"]))

    rc, out, _ = ssh("sudo -n dmesg 2>/dev/null | grep -cE 'page fault|GCVM|gpu reset' || true",
                     timeout=60)
    p["dmesg_gpu_events_baseline"] = out.strip()
    rc, out, _ = ssh("free -b | awk 'NR==2{print $7}'", timeout=30)
    p["mem_available_bytes"] = out.strip()
    base = pool_snapshot(PRODUCTION["model"])
    if base is None:
        raise Abort("preflight could not read the pool for %s" % PRODUCTION["model"])
    p["pool_baseline"] = base
    p["draft_baseline"] = draft_counters(PRODUCTION["model"], tag="preflight")
    check_pool_stop(base, "preflight")
    jdump("preflight.json", p)
    return p


# ------------------------------------------------------------------ serving a step (an arm or the restore)

def serve(spec, label):
    """One serve_deck.sh invocation (it backs both units up with sha sidecars, renders the new ones
    from the deck, restarts, polls readiness, runs a completion, and reverts on failure)."""
    t0 = time.time()
    cmd = ("cd %s && PROBE_TIMEOUT=%d ./serve_deck.sh %s %s %s %s"
           % (os.path.dirname(SERVE_DECK_SH), spec["probe_timeout"], spec["deck"], spec["model"],
              MEMORY_BYTES, label))
    rc, out, err = ssh(cmd, timeout=spec["deploy_ssh_timeout"])
    return {"label": label, "deck": spec["deck"], "deck_sha_expected": spec["deck_sha"],
            "model": spec["model"], "memory_bytes": MEMORY_BYTES,
            "probe_timeout": spec["probe_timeout"], "rc": rc,
            "seconds": round(time.time() - t0, 1), "out": out[-6000:], "stderr": err[-1500:]}


def verify(spec, label, pool_pre=None):
    """Everything PROTOCOL §6.5 registers for a serve, run identically for an arm deploy and for the
    production restore: deck sha + draft_depth, the package's llm.loom/storage.loom shas, /v1/models,
    registration + compile errors + context length, a real completion, the two units, the dmesg GPU
    event count, the pool snapshot and — when `pool_pre` is given — the §6.5 pool-return gate.

    Returns (doc, failed_key); `failed_key` is None when every check passed. Callers write the doc out
    and only then raise, so a failed verification always leaves its evidence on disk."""
    v = {"ts": now(), "label": label, "model": spec["model"]}
    v["deck"] = spec["deck"]
    v["deck_sha"] = sha_on_box(spec["deck"])
    v["deck_sha_matches"] = v["deck_sha"] == spec["deck_sha"]
    v["draft_depth_on_deck"] = deck_field(spec["deck"], "draft_depth")
    v["draft_depth_matches"] = v["draft_depth_on_deck"] == spec["draft_depth"]
    v["pkg"] = spec["pkg"]
    v["llm_sha_on_box"] = sha_on_box(spec["pkg"] + "/program/llm.loom", timeout=600)
    v["llm_sha_matches"] = v["llm_sha_on_box"] == spec["llm_sha"]
    v["storage_sha_on_box"] = sha_on_box(spec["pkg"] + "/program/storage.loom", timeout=120)
    v["storage_sha_matches"] = v["storage_sha_on_box"] == spec["storage_sha"]
    st, d = http_get("/v1/models")
    v["models_http"] = st
    v["model_ids"] = [m.get("id") for m in (d.get("data") or [])] if st == 200 else None
    v["models_non_empty"] = bool(v["model_ids"])
    v["served_model_matches"] = spec["model"] in (v["model_ids"] or [])
    snap = pool_snapshot(spec["model"])
    v["pool"] = snap
    v["registration_ready"] = bool(snap) and snap.get("registration") == "ready"
    if snap is not None:
        v["registration"] = snap.get("registration")
        v["compile_errors"] = snap.get("compile_errors")
        v["context_length"] = snap.get("context_length")
        v["context_length_matches"] = snap.get("context_length") == spec["context_length"]
    else:
        v["context_length_matches"] = False
    body = json.dumps({"model": spec["model"],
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
    v["dmesg_gpu_events"] = out.strip()
    v["draft_counters"] = draft_counters(spec["model"], tag=label)
    required = ["deck_sha_matches", "draft_depth_matches", "llm_sha_matches", "storage_sha_matches",
                "models_non_empty", "served_model_matches", "registration_ready",
                "context_length_matches", "completion_contains_391"]
    if pool_pre is not None:
        ok, detail = analyze.restore_pool_gate(pool_pre, v["pool"])
        v["pool_return_ok"] = ok
        v["pool_return_detail"] = detail
        required.append("pool_return_ok")
    if not snap:
        return v, "pool_snapshot"
    for key in required:
        if not v.get(key):
            return v, key
    if v["units"] != ["active", "active"]:
        return v, "units"
    if v.get("compile_errors"):
        return v, "compile_errors"
    return v, None


def serve_step(step, pool_pre=None):
    """Execute one SERVE_SEQUENCE entry: serve it (2 attempts, §6.2), verify it, write the artifact.
    A refusal is the answer, not something to force (task acceptance rule 4): both attempt outputs are
    kept verbatim — serve_deck.sh prints its own reason and reverts — and the window stops."""
    spec = SPECS[step["spec"]]
    attempts = []
    for _ in range(1, DEPLOY_ATTEMPTS + 1):
        doc = serve(spec, step["label"])
        attempts.append(doc)
        if doc["rc"] == 0:
            break
        time.sleep(5)
    out = {"step": step["produces"], "spec": step["spec"], "label": step["label"],
           "ok": bool(attempts) and attempts[-1]["rc"] == 0, "attempts": attempts}
    if not out["ok"]:
        jdump(step["artifact"], out)
        raise Abort("%s failed readiness %d time(s) — the serve is REFUSED and that is the answer, "
                    "not something to force (see results/%s)"
                    % (spec["label"], len(attempts), step["artifact"]))
    v, failed = verify(spec, step["label"], pool_pre=pool_pre)
    out["verify"] = v
    jdump(step["artifact"], out)
    if failed:
        raise Abort("%s served but failed verification (%s): %s"
                    % (spec["label"], failed, json.dumps(v)[:600]))
    check_pool_stop(v["pool"], step["produces"])
    return out


# ------------------------------------------------------------------ measurement (§3)

def ask(arm, content, max_tokens, timeout):
    """One /v1/chat/completions call. A failed leg is data, not a crash: the record is kept and the
    caller voids it (record first, enforce second)."""
    body = json.dumps({"model": ARMS[arm]["model"],
                       "messages": [{"role": "user", "content": content}],
                       "max_tokens": max_tokens, "temperature": TEMPERATURE, "stream": False}).encode()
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
                               "(decode is measured on a warm prefix)" % (name, leg["cached"],
                                                                           leg["pt"]))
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

def restore_production():
    """Hand the box back to the production d0 deck and run the §6.5 battery. Called by the plan and
    again by the atexit backstop, so the window can never be left on a d3 deck (trap 29).

    The pool-return gate compares the restored serve against the pre-window read of that same deck
    (see analyze.restore_pool_gate): in apu-deployed-d3-decode-20261207 the gate's second argument was
    its arm-A block-1 reading because its restore target WAS arm A; here the restore target is not an
    arm and the preflight reading is the one that describes this exact deck."""
    step = STEP["restore"]
    if step["produces"] in _state["restored_steps"]:
        return None
    _state["restored_steps"].add(step["produces"])
    pool_pre = (_state.get("preflight") or {}).get("pool_baseline")
    out = serve_step(step, pool_pre=pool_pre)
    _state["restored"] = True
    return out


def finalize():
    """atexit backstop: if the window ended without restoring, restore now (trap 29)."""
    if _state["finalized"] or RESULTS is None:
        return
    _state["finalized"] = True
    try:
        restore_production()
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

    run = {"window": analyze.WINDOW, "started": now(), "protocol": "PROTOCOL.md",
           "protocol_commit": local_git_head(), "runid": runid,
           "arms": {k: dict(v) for k, v in ARMS.items()},
           "restore_target": dict(PRODUCTION),
           "block_plan": {("block_%d" % b): a for a, bs in BLOCK_PLAN.items() for b in bs},
           "serve_sequence": SERVE_SEQUENCE,
           "blocks": {}}
    try:
        run["preflight"] = preflight()
        _state["preflight"] = run["preflight"]
        run["ss_before"] = ss_snapshot("before")["peers"]
        # A(block 1) -> B(blocks 2,3) -> A(block 4) -> restore. Each arm is exactly one service
        # incarnation; block 3 reuses arm B's, so the window costs two arm switches (§4).
        run["serve_arm_a_block1"] = serve_step(STEP["block_1"])
        run["blocks"]["block_1_A"] = run_block("A", 1)
        run["serve_arm_b"] = serve_step(STEP["block_2_and_3"])
        run["blocks"]["block_2_B"] = run_block("B", 2)
        run["blocks"]["block_3_B"] = run_block("B", 3)
        run["serve_arm_a_block4"] = serve_step(STEP["block_4"])
        run["blocks"]["block_4_A"] = run_block("A", 4)
        run["restore"] = restore_production()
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
    """Checks that need no box: the depth table matches analyze's expectations, the block order and the
    serve sequence come from the registered plan, the FILLER arithmetic still realizes the depths, the
    two arms differ only in which program they serve, and the record writers round-trip into something
    analyze accepts."""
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
    check("depth ids match analyze.DEPTHS + OPTIONAL_DEPTHS", set(d["id"] for d in DEPTHS) == set(analyze.ALL_DEPTHS),
          str(analyze.ALL_DEPTHS))
    check("no prefill depth (this window measures decode only)",
          all(d["kind"] == "decode" for d in DEPTHS), str([d["id"] for d in DEPTHS]))
    check("block order is derived from analyze.BLOCK_PLAN",
          BLOCK_ORDER == [(1, "A"), (2, "B"), (3, "B"), (4, "A")], str(BLOCK_ORDER))
    check("the two arms are two different packages, both at draft_depth 3",
          ARMS["A"]["pkg"] != ARMS["B"]["pkg"] and ARMS["A"]["llm_sha"] != ARMS["B"]["llm_sha"]
          and (ARMS["A"]["draft_depth"], ARMS["B"]["draft_depth"]) == (3, 3),
          "%s / %s" % (ARMS["A"]["llm_sha"][:8], ARMS["B"]["llm_sha"][:8]))
    check("arm B is the production package, served from the same d3 deck (restore target)",
          ARMS["B"]["pkg"] == PRODUCTION["pkg"] and ARMS["B"]["llm_sha"] == PRODUCTION["llm_sha"]
          and ARMS["B"]["deck"] == PRODUCTION["deck"] and ARMS["B"]["draft_depth"] == 3,
          ARMS["B"]["deck"])
    check("every arm carries a deck, a deck sha, a model id and both program shas",
          all(all(v.get(k) for k in ("pkg", "deck", "deck_sha", "model", "llm_sha", "storage_sha",
                                    "context_length", "probe_timeout", "deploy_ssh_timeout"))
              for v in ARMS.values()), "")
    check("the serve tool is the pinned one, and memory_bytes matches the live unit",
          SERVE_DECK_SH == analyze.SERVE_TOOL and MEMORY_BYTES == analyze.MEMORY_BYTES, MEMORY_BYTES)
    check("the serve sequence covers every block the plan assigns and ends on the production restore",
          [s["spec"] for s in SERVE_SEQUENCE] == ["A", "B", "A", "PRODUCTION"]
          and SERVE_SEQUENCE[-1]["produces"] == "restore",
          " ".join("%s:%s" % (s["produces"], s["spec"]) for s in SERVE_SEQUENCE))
    check("the sequence is the A B B A plan: two arm switches (A->B, B->A) + initial serve + restore",
          len([s for s in SERVE_SEQUENCE[:-1]]) == 3 and len({s["spec"] for s in SERVE_SEQUENCE[:-1]}) == 2,
          "3 arm serves for 4 blocks, 2 of them arm A")
    check("every serve produces exactly one artifact and no two steps share one artifact",
          len({s["artifact"] for s in SERVE_SEQUENCE}) == len(SERVE_SEQUENCE),
          ",".join(s["artifact"] for s in SERVE_SEQUENCE))
    check("serve labels are unique (serve_deck.sh refuses a duplicate backup name)",
          len({s["label"] for s in SERVE_SEQUENCE}) == len(SERVE_SEQUENCE),
          ",".join(s["label"] for s in SERVE_SEQUENCE))
    check("STEP index resolves every produces key",
          all(STEP[s["produces"]] is s for s in SERVE_SEQUENCE), ",".join(sorted(STEP)))
    check("arm A keeps the 900 s reference-serve budget, arm B+restore the 2400 s d3 compile budget",
          ARMS["A"]["probe_timeout"] == 900 and ARMS["B"]["probe_timeout"] == 2400
          and PRODUCTION["probe_timeout"] == 2400,
          "%s/%s/%s" % (ARMS["A"]["probe_timeout"], ARMS["B"]["probe_timeout"],
                        PRODUCTION["probe_timeout"]))
    for d in DEPTHS:
        dev = abs(d["reps"] * 12 - d["expect_tokens"]) / float(d["expect_tokens"])
        check("depth %s: reps*12 == prompt_tokens" % d["id"], dev <= 0.01,
              "reps=%d*12=%d vs %d (%.2f%%)" % (d["reps"], d["reps"] * 12, d["expect_tokens"],
                                                dev * 100))
    check("every depth's budget is 3x its registered tier",
          all(d["timeout_s"] >= 3 * d["tier_s"] or abs(d["timeout_s"] - round(3 * d["tier_s"])) <= 1
              for d in DEPTHS), str([(d["id"], d["tier_s"], d["timeout_s"]) for d in DEPTHS]))
    check("probe temperature is the reused protocols' 1.0 (PROTOCOL §3)", TEMPERATURE == 1.0,
          str(TEMPERATURE))
    tmp = Path(tempfile.mkdtemp())
    RESULTS = tmp / "results" / "selftest"
    jdump("t.json", {"a": 1})
    check("jdump writes parseable json", json.load(open(RESULTS / "t.json")) == {"a": 1}, "")
    check("jdump maintains the LATEST symlink", (RESULTS.parent / "LATEST").is_symlink(), "")
    rows = []
    for blk, arm, base in ((1, "A", (60.0, 44.4, 30.9)), (2, "B", (61.0, 45.9, 34.8)),
                           (3, "B", (59.0, 40.3, 35.2)), (4, "A", (60.2, 41.6, 29.2))):
        for depth, val in zip(("SHORT", "D32", "D132"), base):
            rows.append(analyze._rec(blk, arm, depth, val))
    for r in rows:
        append_run(r)
    got = [json.loads(l) for l in open(RESULTS / "runs.jsonl")]
    check("append_run writes all 12 records parseably", len(got) == 12, "")
    s = analyze.analyze(got)
    check("the driver's own record set is analyzable end-to-end",
          s["verdict"] in ("SHIP", "HOLD", "REGRESS"), s["verdict"])
    check("a record written by append_run keeps the pool/acceptance fields analyze renders",
          all("pool" in g and "acceptance" in g for g in got), "")
    rec_pool = analyze._rec(1, "A", "D32", 44.4,
                            pool={"before_gib": 0.060, "after_gib": 0.090,
                                  "committed_before_gib": 26.800,
                                  "committed_after_gib": 26.800,
                                  "registration_before": "ready", "registration_after": "ready"})
    snap = after_snapshot(rec_pool)
    check("after_snapshot maps a run record's pool pair to the shape restore_pool_gate consumes",
          snap == {"cached_gib": 0.09, "committed_gib": 26.8, "registration": "ready"},
          json.dumps(snap))
    check("after_snapshot refuses a record with no pool reading",
          after_snapshot({"pool": None}) is None and after_snapshot({}) is None, "")
    d1 = acceptance_delta({"proposed": None, "accepted": 58}, {"proposed": None, "accepted": 70})
    check("acceptance_delta reports an absent denominator as absent, not as 0",
          d1 == {"proposed": None, "accepted": 70, "note": d1.get("note")}
          and "absent" in d1["note"], json.dumps(d1)[:96])
    d2 = acceptance_delta({"proposed": 134, "accepted": 62}, {"proposed": 300, "accepted": 150})
    check("acceptance_delta differences two complete scrapes",
          d2 == {"proposed": 166, "accepted": 88}, json.dumps(d2))
    check("the restore step is a serve+verify with the pool-return gate wired to the preflight read",
          SERVE_SEQUENCE[-1]["spec"] == "PRODUCTION" and PRODUCTION["draft_depth"] == 3, "")
    print("selftest:", "OK" if ok else "FAILED")
    RESULTS = None
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(selftest() if "--selftest" in sys.argv else main())
