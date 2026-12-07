#!/usr/bin/env python3
"""window.py — apu-ref-d0-decode-20261207 driver: the reference package served at draft_depth 0 vs
the deployed program, at the two decode depths registered by PROTOCOL.md.

Runs on THIS machine (the repo host) and drives strix-play over ssh + HTTP, the way
`../apu-ref-vs-fp8kv-20261207/window.py` does, so every artefact lands in the repo directly.

Pipeline (PROTOCOL.md §4, executed order B A A B):

    preflight        host, the two units, the single-serve invariant, both arm pins (packages,
                     decks, serve tool sha), the live unit's --model=, /v1/models, dmesg baseline,
                     an `ss` snapshot                                     -> results/<runid>/
    block 1 (B)      arm B is the live service: measured with no restart
    deploy arm A     serve_deck.sh <reference-d0 deck> (backup + sha sidecar -> render -> restart ->
                     registration=ready -> zero compile errors -> real completion -> revert on
                     failure), then the arm-A package is verified on disk. THIS is the step that
                     answers "does the reference accept draft_depth 0": a refusal here is the
                     finding, recorded verbatim, and the window aborts rather than forcing it.
    blocks 2,3 (A)   the two arm-A blocks, one service incarnation
    restore arm B    serve_deck.sh <production deck>, then the §6 verification battery (program sha
                     on disk, non-empty /v1/models, a completion containing 391)
    block 4 (B)      the second arm-B block, measured on the restored service
    verify           the same battery, plus the closing `ss` snapshot

Nothing here takes the decision: analyze.py computes it from results/<runid>/runs.jsonl.
"""
import atexit
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze                                                    # the registered statistic

# ------------------------------------------------------------------ registered constants (§2, §4)

HOST = "strix-play"
SSH_TARGET = "austinsr@192.168.6.143"
SSH_OPTS = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15"]
REPO_DIR = Path(os.path.dirname(os.path.abspath(__file__)))
URL = "http://192.168.6.143:8402"            # the service listens on 0.0.0.0:8402

SERVE_DECK_SH = "/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh"
SERVE_DECK_SHA = "b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10"
MEMORY_BYTES = "64gib"                        # the value both decks' windows have always used
PROBE_TIMEOUT = 900                           # serve_deck.sh's own readiness poll budget
DEPLOY_SSH_TIMEOUT = 1500                     # > PROBE_TIMEOUT, so a slow serve is seen, not cut
DEADLINE_MIN = 150                            # §6.4
DEPLOY_ATTEMPTS = 2                           # §6.2

ARMS = {
    "A": {
        "label": "reference at draft_depth 0: Inkling-2-Mini-Swift-loom (f16 KV, 32,768 B/token)",
        "pkg": "/home/austinsr/models/Inkling-2-Mini-Swift-loom",
        "deck": "/home/austinsr/loom-decks/inkling-2-mini-swift-loom-d0.json",
        "deck_sha": "74003b0638a50e95f7ee277506c7424e2518fc0c392fc3790c7b34674b689e74",
        "model": "inkling-2-mini-swift-loom-d0",
    },
    "B": {
        "label": "production: Inkling-attnv2-pool64 (fp8 KV, 16,384 B/token, draft_depth 0)",
        "pkg": "/home/austinsr/models/Inkling-attnv2-pool64",
        "deck": "/home/austinsr/loom-decks/inkling-apu-pool64.json",
        "deck_sha": "890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d",
        "model": "inkling-apu-pool64",
    },
}
for _a in ARMS:                                            # the sha is registered once, in analyze.py
    ARMS[_a]["llm_sha"] = dict((k, v[1]) for k, v in analyze.ARMS_META.items())[_a]

BLOCK_PLAN = analyze.BLOCK_PLAN                             # {"B": (1, 4), "A": (2, 3)}
BLOCK_ORDER = sorted(((b, a) for a, bs in BLOCK_PLAN.items() for b in bs))   # 1B 2A 3A 4B

# PROTOCOL §3 — the two registered decode depths (imported shape asserted by --selftest against
# analyze.py so the driver and the analyzer cannot disagree about the depth table).
DEPTHS = [
    {"id": "D32", "kind": "decode", "reps": 3202, "expect_tokens": 38426, "tier_s": 30.0,
     "timeout_s": 90},
    {"id": "D132", "kind": "decode", "reps": 11002, "expect_tokens": 132026, "tier_s": 114.0,
     "timeout_s": 345},
]
FILLER = "The quick brown fox jumps over the lazy dog. "     # 45 B == 12 tokens (§3 amendment 1)

t_start = time.time()
RESULTS = None
_state = {"finalized": False, "restored": False, "runid": None}


class Abort(Exception):
    pass


# ------------------------------------------------------------------ helpers

def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def ssh(cmd, timeout=120):
    """One remote command. Every box-side fact in this window comes from here or from http_get."""
    try:
        p = subprocess.run([*SSH_OPTS, SSH_TARGET, cmd], capture_output=True,
                           text=True, timeout=timeout)   # argv form: no local shell quoting issues
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = e.stderr.decode() if isinstance(e.stderr, bytes) else (e.stderr or "")
        return 124, out, err + "\nTIMEOUT after %ss" % timeout


def http_get(path, timeout=20):
    try:
        with urllib.request.urlopen(URL + path, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode())
    except Exception as e:                                   # a dead service is data, not a crash
        return 0, {"error": "%s: %s" % (type(e).__name__, str(e)[:200])}


def jdump(name, obj):
    """Atomic write into results/<runid>/ (+ LATEST symlink): a crash never leaves half a record."""
    RESULTS.mkdir(parents=True, exist_ok=True)
    link = RESULTS.parent / "LATEST"
    try:
        if link.is_symlink() or link.exists():
            link.unlink()
        os.symlink(RESULTS.name, link)
    except OSError:
        pass                                                 # a missing convenience link is not a failure
    tmp = RESULTS / (name + ".tmp")
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1, sort_keys=True)
    os.replace(tmp, RESULTS / name)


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


def deck_model_id(deck_path):
    rc, out, _ = ssh("cat %s 2>/dev/null" % deck_path, timeout=60)
    try:
        return json.loads(out).get("name")
    except ValueError:
        return None


def deck_draft_depth(deck_path):
    """The deck's own draft_depth — the one field this window exists to control, so it is verified
    from the box for BOTH arms rather than trusted from the repo copy."""
    rc, out, _ = ssh("cat %s 2>/dev/null" % deck_path, timeout=60)
    try:
        return json.loads(out).get("definition", {}).get("draft_depth")
    except ValueError:
        return None


def live_serve_deck():
    """Which deck the live unit actually points at (ExecStart --model=... -> the deck file)."""
    rc, out, _ = ssh("sudo -n cat /etc/systemd/system/loom-serve-apu.service 2>/dev/null "
                     "| grep -m1 '^ExecStart='", timeout=60)
    for tok in out.split():
        if tok.startswith("--model="):
            return tok.split("=", 1)[1]
    return None


def live_models():
    st, d = http_get("/v1/models")
    return ([m.get("id") for m in (d.get("data") or [])] if st == 200 else None)


def ss_snapshot(tag):
    """§6.6: `ss -tn state established '( sport = :8402 )'` before, at every block boundary and
    after, so foreign traffic can be attributed to a block."""
    rc, out, err = ssh("sudo -n ss -tn state established '( sport = :8402 )' 2>&1", timeout=60)
    peers = [ln.split()[-1] for ln in out.splitlines()[1:] if ln.strip()]
    doc = {"tag": tag, "ts": now(), "rc": rc, "peers": peers, "raw": out,
           "stderr": err.strip()[:300] if err.strip() else None}
    jdump("ss-%s.json" % tag, doc)
    with open(RESULTS / ("ss-%s.txt" % tag), "w") as f:
        f.write(out if out.strip() else "(no output)\n")
    return doc


# ------------------------------------------------------------------ preflight (§6.1)

def preflight():
    rc, hostname, _ = ssh("hostname", timeout=30)
    if hostname.strip() != HOST:
        raise Abort("ssh target is %r, expected %r" % (hostname.strip(), HOST))
    p = {"hostname": hostname.strip(), "url": URL, "ssh": SSH_TARGET}

    rc, out, _ = ssh("systemctl is-active loom-serve-apu loom-pool-guard-apu 2>&1", timeout=30)
    p["units"] = out.split()
    if out.split() != ["active", "active"]:
        raise Abort("the two permitted units are not both active: %s" % out.strip())

    rc, out, _ = ssh("pgrep -af '[l]oom-serve --device' 2>/dev/null | head -20", timeout=30)
    procs = [ln for ln in out.splitlines() if ln.strip()]
    p["serve_processes"] = procs
    p["n_serve_processes"] = len(procs)
    if len(procs) != 1:                                       # §2 single-serve invariant
        raise Abort("%d loom-serve processes on the box (expected exactly 1): %s"
                    % (len(procs), procs))

    p["serve_deck_sh_sha"] = sha_on_box(SERVE_DECK_SH)
    if p["serve_deck_sh_sha"] != SERVE_DECK_SHA:
        raise Abort("serve_deck.sh sha %s != the registered %s" % (p["serve_deck_sh_sha"], SERVE_DECK_SHA))

    for arm, a in ARMS.items():                               # both arm pins, read from the box
        p["arm_%s_deck_sha" % arm] = sha_on_box(a["deck"])
        if p["arm_%s_deck_sha" % arm] != a["deck_sha"]:
            raise Abort("arm %s deck sha %s != registered %s"
                        % (arm, p["arm_%s_deck_sha" % arm], a["deck_sha"]))
        p["arm_%s_program_sha" % arm] = sha_on_box(a["pkg"] + "/program/llm.loom", timeout=600)
        if p["arm_%s_program_sha" % arm] != a["llm_sha"]:
            raise Abort("arm %s program sha %s != registered %s"
                        % (arm, p["arm_%s_program_sha" % arm], a["llm_sha"]))
        p["arm_%s_deck_model_id" % arm] = deck_model_id(a["deck"])
        if p["arm_%s_deck_model_id" % arm] != a["model"]:
            raise Abort("arm %s deck names %r, protocol registers %r"
                        % (arm, p["arm_%s_deck_model_id" % arm], a["model"]))
        p["arm_%s_draft_depth" % arm] = deck_draft_depth(a["deck"])   # the window's whole control
        if p["arm_%s_draft_depth" % arm] != 0:
            raise Abort("arm %s deck declares draft_depth %s; this window requires both arms at 0"
                        % (arm, p["arm_%s_draft_depth" % arm]))

    p["live_deck"] = live_serve_deck()
    p["live_deck_is_arm_B_deck"] = (p["live_deck"] == ARMS["B"]["deck"])
    if not p["live_deck_is_arm_B_deck"]:                       # §4: block 1 is arm B without a restart
        raise Abort("the live serve points at %s, not the arm-B deck %s - block 1 would not be "
                    "measuring arm B" % (p["live_deck"], ARMS["B"]["deck"]))
    p["models"] = live_models()
    if not p["models"]:
        raise Abort("/v1/models is empty before the window started (§6 readiness)")
    if ARMS["B"]["model"] not in (p["models"] or []):
        raise Abort("/v1/models does not contain the arm-B model id %s: %s" % (ARMS["B"]["model"], p["models"]))

    rc, out, _ = ssh("sudo -n dmesg 2>/dev/null | grep -cE 'page fault|GCVM|gpu reset' || true",
                     timeout=60)
    p["dmesg_gpu_events_baseline"] = out.strip()
    rc, out, _ = ssh("free -b | awk 'NR==2{print $7}'", timeout=30)
    p["mem_available_bytes"] = out.strip()
    jdump("preflight.json", p)          # also carried in window.json["preflight"]
    return p


# ------------------------------------------------------------------ serving an arm

def serve(deck, model, label):
    """serve_deck.sh: back both units up with sha sidecars, render, restart, poll readiness, check
    the compile block, run a real completion, and revert the units itself on any failure."""
    t0 = time.time()
    cmd = ("cd %s && PROBE_TIMEOUT=%d ./serve_deck.sh %s %s %s %s"
           % (os.path.dirname(SERVE_DECK_SH), PROBE_TIMEOUT, deck, model, MEMORY_BYTES, label))
    rc, out, err = ssh(cmd, timeout=DEPLOY_SSH_TIMEOUT)
    doc = {"label": label, "deck": deck, "model": model, "memory_bytes": MEMORY_BYTES,
           "rc": rc, "seconds": round(time.time() - t0, 1),
           "out": out[-6000:], "stderr": err[-1500:]}
    return doc


def deploy_arm(arm, label):
    """Serve one arm, retrying per §6.2, and verify the package the service is now using.
    For arm A this is also the answer to 'does the reference package accept draft_depth 0':
    serve_deck.sh prints its own reason and reverts, and that text is kept verbatim."""
    a = ARMS[arm]
    attempts = []
    for i in range(1, DEPLOY_ATTEMPTS + 1):
        doc = serve(a["deck"], a["model"], "%s-%d" % (label, i))
        attempts.append(doc)
        if doc["rc"] == 0:
            break
        time.sleep(5)
    out = {"arm": arm, "attempts": attempts, "ok": bool(attempts) and attempts[-1]["rc"] == 0}
    if out["ok"]:
        out["program_sha_on_box"] = sha_on_box(a["pkg"] + "/program/llm.loom", timeout=600)
        out["program_sha_matches_arm"] = out["program_sha_on_box"] == a["llm_sha"]
        out["models"] = live_models()
        out["models_non_empty"] = bool(out["models"])
        if not out["program_sha_matches_arm"]:
            raise Abort("after serving arm %s its package llm.loom is %s, not %s"
                        % (arm, out["program_sha_on_box"], a["llm_sha"]))
        if not out["models_non_empty"]:
            raise Abort("after serving arm %s /v1/models is empty (§6 readiness: never trust HTTP 200)"
                        % arm)
        if a["model"] not in (out["models"] or []):
            raise Abort("after serving arm %s /v1/models lists %s, not %s"
                        % (arm, out["models"], a["model"]))
    else:
        jdump("deploy-arm-%s.json" % arm.lower(), out)
        raise Abort("arm %s failed readiness %d times (see results/deploy-arm-%s.json) - the "
                    "reference-d0 render is REFUSED, and that is the finding, not something to force"
                    % (arm, len(attempts), arm.lower()))
    jdump("deploy-arm-%s.json" % arm.lower(), out)
    return out


# ------------------------------------------------------------------ measurement (§3)

def ask(arm, content, max_tokens, timeout):
    """One /v1/chat/completions call. Never raises: a failed leg is data, not a crash, so the
    record is kept and voided by the caller (record first, enforce second) instead of taking the
    whole window down with it."""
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
                "wall": round(time.time() - t0, 2), "pt": None, "ct": None, "cached": None}
    wall = round(time.time() - t0, 2)
    try:
        d = json.loads(raw)
    except ValueError:
        return {"ok": False, "error": "unparseable response: %r" % raw[:200], "wall": wall,
                "pt": None, "ct": None, "cached": None}
    u = d.get("usage") or {}
    if "prompt_tokens" not in u:
        return {"ok": False, "error": "no usage.prompt_tokens: %s" % json.dumps(d)[:200],
                "wall": wall, "pt": None, "ct": None, "cached": None}
    return {"ok": True, "error": None, "wall": wall, "pt": u["prompt_tokens"],
            "ct": u.get("completion_tokens"),
            "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0)}


def decode_probe(arm, block, depth):
    """§3: two warm-ups establish the cached prefix, then the (8, 256) pair.
    decode_tps = d_tokens / d_wall, so the prefill of the shared prefix cancels between the legs."""
    content = FILLER * depth["reps"] + "\n\nReply with a short sentence about foxes."
    t0 = time.time()
    legs = [ask(arm, content, 1, depth["timeout_s"]) for _ in range(2)]
    a = ask(arm, content, 8, depth["timeout_s"])
    b = ask(arm, content, 256, depth["timeout_s"])
    total = round(time.time() - t0, 2)
    rec = {"metric": "decode_tps", "prompt_tokens": b["pt"], "cached_tokens": b["cached"],
           "wall_s": b["wall"], "wall_8": a["wall"], "wall_256": b["wall"],
           "probe_wall_s": total,
           "leg_walls": [l["wall"] for l in legs] + [a["wall"], b["wall"]],
           "leg_errors": [l["error"] for l in legs] + [a["error"], b["error"]]}
    reasons = []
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
                               "(the protocol measures decode on a warm prefix)"
                               % (name, leg["cached"], leg["pt"]))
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
                                            "seconds": rec["measured_s"], "void_reason": void}
    if all(v["void_reason"] for v in block_rec["depths"].values()):
        jdump("block-%d-%s.json" % (block, arm), block_rec)
        raise Abort("block %s/%s produced no usable measurement at any depth (see results)"
                    % (arm, block))
    block_rec["end"] = now()
    block_rec["wall_s"] = round(time.time() - t0, 1)
    jdump("block-%d-%s.json" % (block, arm), block_rec)
    return block_rec


# ------------------------------------------------------------------ restore + verify (§6.4, §7)

def restore_and_verify():
    """Restore arm B (the production deck) and run the verification battery. Called for block 4 and
    again by the atexit backstop, so the box is never left on a non-production program."""
    if _state["restored"]:
        return None
    _state["restored"] = True
    doc = serve(ARMS["B"]["deck"], ARMS["B"]["model"], "refd0")
    jdump("restore.json", doc)
    if doc["rc"] != 0:
        raise Abort("RESTORE FAILED (serve_deck.sh rc=%s):\n%s" % (doc["rc"], doc["out"][-2000:]))
    v = {"ts": now(), "arm": "B", "arm_label": ARMS["B"]["label"]}
    v["arm_B_deck"] = ARMS["B"]["deck"]
    v["arm_B_deck_sha"] = sha_on_box(ARMS["B"]["deck"])
    v["arm_B_deck_sha_matches"] = v["arm_B_deck_sha"] == ARMS["B"]["deck_sha"]
    v["arm_B_draft_depth"] = deck_draft_depth(ARMS["B"]["deck"])
    v["arm_B_draft_depth_is_0"] = v["arm_B_draft_depth"] == 0
    v["program_sha_on_disk"] = sha_on_box(ARMS["B"]["pkg"] + "/program/llm.loom", timeout=600)
    v["program_sha_matches_arm_B"] = v["program_sha_on_disk"] == ARMS["B"]["llm_sha"]
    st, d = http_get("/v1/models")
    v["models_http"] = st
    v["model_ids"] = [m.get("id") for m in (d.get("data") or [])] if st == 200 else None
    v["models_non_empty"] = bool(v["model_ids"])
    v["served_model_is_arm_B"] = ARMS["B"]["model"] in (v["model_ids"] or [])
    st, d = http_get("/v1/status")
    v["status_http"] = st
    if st == 200:
        for m in (d.get("data") or []):
            if m.get("id") == ARMS["B"]["model"]:
                loom = m.get("loom") or {}
                v["registration"] = loom.get("registration")
                v["compile_errors"] = (loom.get("compilation") or {}).get("errors")
                v["context_length"] = m.get("context_length")
    body = json.dumps({"model": ARMS["B"]["model"],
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
    for key in ("arm_B_deck_sha_matches", "arm_B_draft_depth_is_0", "program_sha_matches_arm_B",
                "models_non_empty", "served_model_is_arm_B", "completion_contains_391"):
        if not v.get(key):
            jdump("verify-live.json", v)
            raise Abort("restore verification failed: %s (%s)" % (key, v.get(key)))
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
    except Exception as e:                                     # pragma: no cover - last resort
        try:
            jdump("finalize-error.json", {"error": repr(e), "ts": now()})
        except Exception:
            pass


# ------------------------------------------------------------------ main

def main():
    global RESULTS
    runid = os.environ.get("WINDOW_ATTEMPT") or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    _state["runid"] = runid
    RESULTS = REPO_DIR / "results" / runid
    atexit.register(finalize)
    import signal
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: sys.exit(1))

    run = {"window": "apu-ref-d0-decode-20261207", "started": now(), "protocol": "PROTOCOL.md",
           "protocol_commit": local_git_head(), "runid": runid,
           "arms": {k: dict(v) for k, v in ARMS.items()},
           "block_plan": {("block_%d" % b): a for a, bs in BLOCK_PLAN.items() for b in bs}}
    try:
        run["preflight"] = preflight()
        ss_snapshot("before")                                   # the brief: ss immediately before
        # ---- block 1 (arm B): the production service is already live, so this block costs no restart
        run["blocks"] = {"block_1_B": run_block("B", 1)}
        # ---- serve arm A at draft_depth 0, measure it twice, restore arm B, measure it again
        run["deploy_arm_a"] = deploy_arm("A", "refd0")
        run["blocks"]["block_2_A"] = run_block("A", 2)
        run["blocks"]["block_3_A"] = run_block("A", 3)
        run["restore"] = restore_and_verify()
        run["blocks"]["block_4_B"] = run_block("B", 4)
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


def local_git_head():
    try:
        return subprocess.run(["git", "-C", str(REPO_DIR.parent.parent), "rev-parse", "HEAD"],
                              capture_output=True, text=True, timeout=30).stdout.strip() or None
    except Exception:
        return None


# ------------------------------------------------------------------ selftest (pure, off-box)

def selftest():
    """Checks that need no box: the depth table agrees with the analyzer's registered expectations,
    the block order comes from the analyzer's registered plan, the FILLER arithmetic of §3 (via
    amendment 1) still realizes the depths, every arm is at draft_depth 0, and the record writers
    round-trip."""
    global RESULTS
    import tempfile
    ok = True

    def check(name, cond, detail=""):
        nonlocal ok
        print(("PASS %-56s %s" % (name, detail)) if cond else ("FAIL %-56s %s" % (name, detail)))
        ok = ok and bool(cond)

    check("depth table matches analyze.EXPECTED_TOKENS/METRIC",
          all(d["expect_tokens"] == analyze.EXPECTED_TOKENS[d["id"]]
              and d["kind"] + "_tps" == analyze.METRIC[d["id"]] for d in DEPTHS),
          "deps=%s" % [d["id"] for d in DEPTHS])
    check("depth ids match analyze.DEPTHS exactly",
          tuple(d["id"] for d in DEPTHS) == analyze.DEPTHS, str(analyze.DEPTHS))
    check("no prefill depth is present (prefill was answered by apu-ref-vs-fp8kv-20261207)",
          all(d["kind"] == "decode" for d in DEPTHS), str([d["id"] for d in DEPTHS]))
    check("block order is derived from analyze.BLOCK_PLAN",
          BLOCK_ORDER == [(1, "B"), (2, "A"), (3, "A"), (4, "B")], str(BLOCK_ORDER))
    check("arms carry the shas analyze.ARMS_META registers",
          all(ARMS[a]["llm_sha"] == analyze.ARMS_META[a][1] for a in analyze.ARMS), "")
    check("every arm has a deck, a package and a model id",
          all(all(v.get(k) for k in ("pkg", "deck", "deck_sha", "model", "llm_sha"))
              for v in ARMS.values()), "")
    check("the arm-A deck is the d0 render registered in analyze (not the reference's d3 deck)",
          ARMS["A"]["deck"].endswith("inkling-2-mini-swift-loom-d0.json")
          and ARMS["A"]["deck_sha"] == "74003b0638a50e95f7ee277506c7424e2518fc0c392fc3790c7b34674b689e74",
          ARMS["A"]["deck"])
    check("both arms are the same package-vs-package pair the confounded window used",
          ARMS["A"]["pkg"] == "/home/austinsr/models/Inkling-2-Mini-Swift-loom"
          and ARMS["B"]["pkg"] == "/home/austinsr/models/Inkling-attnv2-pool64", "")
    for d in DEPTHS:                                            # amendment 1: 45 B FILLER == 12 tok
        dev = abs(d["reps"] * 12 - d["expect_tokens"]) / float(d["expect_tokens"])
        check("depth %s: reps*12 == prompt_tokens" % d["id"], dev <= 0.01,
              "reps=%d*12=%d vs %d (%.2f%%)" % (d["reps"], d["reps"] * 12, d["expect_tokens"], dev * 100))
    check("every depth's budget is 3x its registered tier (within rounding)",
          all(abs(d["timeout_s"] - round(d["tier_s"] * 3)) <= 1 or d["timeout_s"] >= 3 * d["tier_s"]
              for d in DEPTHS), str([(d["id"], d["tier_s"], d["timeout_s"]) for d in DEPTHS]))
    tmp = Path(tempfile.mkdtemp())
    RESULTS = tmp / "results" / "selftest"
    jdump("t.json", {"a": 1})
    check("jdump writes parseable json", json.load(open(RESULTS / "t.json")) == {"a": 1}, "")
    check("jdump maintains the LATEST symlink", (RESULTS.parent / "LATEST").is_symlink(), "")
    append_run({"block": 1, "arm": "B", "depth": "D32", "metric": "decode_tps",
                "value": 29.45, "prompt_tokens": analyze.EXPECTED_TOKENS["D32"]})
    append_run({"block": 1, "arm": "B", "depth": "D132", "metric": "decode_tps",
                "value": 22.76, "prompt_tokens": analyze.EXPECTED_TOKENS["D132"]})
    rows = [json.loads(l) for l in open(RESULTS / "runs.jsonl")]
    check("append_run appends parseable jsonl", [r["block"] for r in rows] == [1, 1], "")
    check("a partial 2-record set is refused by analyze (fail closed, not halved)",
          _refuses(rows), "analyze raised SystemExit as expected")
    print("selftest:", "OK" if ok else "FAILED")
    RESULTS = None
    return 0 if ok else 1


def _refuses(rows):
    try:
        analyze.analyze(rows)
        return False
    except SystemExit:
        return True


if __name__ == "__main__":
    sys.exit(selftest() if "--selftest" in sys.argv else main())
