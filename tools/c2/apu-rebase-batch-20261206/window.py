#!/usr/bin/env python3
"""window.py — apu-rebase-batch-20261206 driver, run ON strix-play ($HOME/apu-rebase-batch-20261206).

Executes PROTOCOL.md exactly: four blocks A B B A over the four registered depths, arm B staged
from the sha-pinned candidate program, every failure path restoring arm A.

  preflight        host, units, the single-serve invariant, the arm-A program sha, port, dmesg
  block 1 (A)      measured against the service that is already running (no restart)
  deploy arm B     serve_deck.sh <candidate deck> (the sanctioned swap route: unit backup + sha
                   sidecar -> render -> restart -> registration=ready -> compile errors -> real
                   completion -> revert on failure). Two failed attempts abort the window.
  blocks 2,3 (B)   two blocks per arm with two arm switches instead of sixteen, per PROTOCOL §4
  restore arm A    serve_deck.sh <production deck>, then the verification battery
  block 4 (A)      the second arm-A block, measured after the restore
  verify           sha on disk, non-empty /v1/models, one real completion (must contain 391)

Every artefact is written under results/ and copied back to the repo. The measurement itself is
in run_depth(); the decision is NOT taken here — analyze.py computes it from results/runs.jsonl.
"""
import atexit
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HOSTNAME = "strix-play"
BASE = Path("/home/austinsr/apu-rebase-batch-20261206")
RESULTS = BASE / "results"
LOGS = BASE / "logs"
INCOMING = BASE / "incoming"

URL = "http://127.0.0.1:8402"
MODEL = "inkling-apu-pool64"
SERVE_DECK_SH = "/home/austinsr/apu-scaling-20261203/serve_deck.sh"
MEMORY_BYTES = "64gib"

PROD_DECK = "/home/austinsr/loom-decks/inkling-apu-pool64.json"
PROD_PKG = "/home/austinsr/models/Inkling-attnv2-pool64"
PROD_SHA = "854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360"

CAND_LLM = str(INCOMING / "llm.rebase-fp8.honest.loom")
CAND_SHA = "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"
CAND_PKG = "/home/austinsr/models/Inkling-attnv2-pool64-rebasehonest"
CAND_DECK = "/home/austinsr/loom-decks/inkling-apu-pool64-rebasehonest.json"
STORAGE_SHA = "5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f"

DEADLINE_MIN = 150
DEPLOY_ATTEMPTS = 2
DEPLOY_TIMEOUT = 900

# PROTOCOL §3 — the four registered depths. `reps` is the exact FILLER repeat count, so the depth
# is defined by the byte count of the prompt and the API-reported token count is checked (§3,
# trap 44); tier_s/timeout_s are the measured tier and the 3x abort threshold.
DEPTHS = [
    {"id": "P12", "kind": "prefill", "reps": 6000, "expect_tokens": 12023, "tier_s": 9.8, "timeout_s": 30},
    {"id": "P78", "kind": "prefill", "reps": 39000, "expect_tokens": 78020, "tier_s": 63.3, "timeout_s": 195},
    {"id": "D32", "kind": "decode", "reps": 19177, "expect_tokens": 38426, "tier_s": 30.0, "timeout_s": 90},
    {"id": "D132", "kind": "decode", "reps": 65887, "expect_tokens": 132026, "tier_s": 114.0, "timeout_s": 345},
]
FILLER = "The quick brown fox jumps over the lazy dog. "

t_start = time.time()
_state = {"finalized": False, "restored": False}


class Abort(Exception):
    pass


# --------------------------------------------------------------------------- helpers

def sh(cmd, timeout=300):
    try:
        p = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = e.stderr.decode() if isinstance(e.stderr, bytes) else (e.stderr or "")
        return 124, out, err + "\nTIMEOUT"


def jdump(name, obj):
    RESULTS.mkdir(parents=True, exist_ok=True)
    tmp = RESULTS / (name + ".tmp")
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1, sort_keys=True)
    os.replace(tmp, RESULTS / name)          # atomic: a crash never leaves a half-written record


def append_run(rec):
    RESULTS.mkdir(parents=True, exist_ok=True)
    with open(RESULTS / "runs.jsonl", "a") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def deadline():
    if (time.time() - t_start) / 60 > DEADLINE_MIN:
        raise Abort("global deadline %d min exceeded" % DEADLINE_MIN)


def http_json(path, timeout=15):
    try:
        with urllib.request.urlopen(URL + path, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode())
    except Exception as e:
        return 0, {"error": str(e)}


def model_ids():
    st, d = http_json("/v1/models")
    if st != 200:
        return None
    return [m.get("id") for m in (d.get("data") or [])]


def serve_decks_present():
    """PROTOCOL §3 single-serve invariant: exactly one loom-serve process on the box."""
    rc, out, _ = sh("pgrep -f '[l]oom-serve --device' || true", timeout=30)
    return out.split()


def sha_file(path):
    rc, out, _ = sh("sha256sum %s 2>/dev/null | cut -d' ' -f1" % path, timeout=180)
    return out.strip()


def program_sha(deck_path):
    """Resolve the deck -> card (model.json) -> program/llm.loom and hash what is on disk."""
    rc, out, _ = sh("python3 -c \"import json,sys;print(json.load(open('%s'))['model']['path'])\""
                    % deck_path, timeout=60)
    card = out.strip()
    if not card:
        return None, None
    pkg = card.rsplit("/model.json", 1)[0]
    return sha_file(pkg + "/program/llm.loom"), card


# --------------------------------------------------------------------------- preflight

def preflight():
    if os.uname().nodename != HOSTNAME:
        raise Abort("wrong host %s (expected %s)" % (os.uname().nodename, HOSTNAME))
    p = {}
    rc, out, _ = sh("systemctl is-active loom-serve-apu loom-pool-guard-apu 2>&1", timeout=30)
    p["units"] = out.split()
    p["serve_pids"] = serve_decks_present()
    p["n_serve_processes"] = len(p["serve_pids"])
    if p["n_serve_processes"] != 1:
        raise Abort("%d loom-serve processes (expected exactly 1): %s"
                    % (p["n_serve_processes"], p["serve_pids"]))
    if not [u for u in p["units"] if u.startswith("active")] and "active" not in out:
        raise Abort("loom-serve-apu is not active: %s" % out)
    sha, card = program_sha(PROD_DECK)
    p["arm_a_card"] = card
    p["arm_a_program_sha"] = sha
    if sha != PROD_SHA:
        raise Abort("arm A program sha is %s, protocol says %s - the restore target is not what "
                    "the protocol registered" % (sha, PROD_SHA))
    p["models"] = model_ids()
    if not p["models"]:
        raise Abort("/v1/models is empty before the window started")
    rc, out, _ = sh("sudo -n dmesg 2>/dev/null | grep -cE 'page fault|GCVM|gpu reset' || true",
                    timeout=60)
    p["dmesg_gpu_events_baseline"] = out.strip()
    for f in (SERVE_DECK_SH, PROD_DECK):
        if not os.path.isfile(f):
            raise Abort("missing %s" % f)
    jdump("preflight.json", p)
    return p


# --------------------------------------------------------------------------- staging

def stage_candidate():
    """PROTOCOL §2: copy the arm-A package, swap program/llm.loom for the sha-pinned candidate,
    verify every other program file is byte-identical, then derive the arm-B deck (name unchanged,
    only model.path and the notes differ)."""
    st = {"ts": now()}
    if not os.path.isfile(CAND_LLM):
        raise Abort("candidate program %s is not staged" % CAND_LLM)
    if sha_file(CAND_LLM) != CAND_SHA:
        raise Abort("staged candidate sha %s != %s" % (sha_file(CAND_LLM), CAND_SHA))
    st["candidate_sha_verified"] = CAND_SHA
    if os.path.exists(CAND_PKG):
        st["package"] = "reused (already existed)"
    else:
        rc, out, err = sh("cp -a %s %s || cp -r %s %s" % (PROD_PKG, CAND_PKG, PROD_PKG, CAND_PKG),
                          timeout=600)
        if rc != 0:
            raise Abort("cp -a %s -> %s failed: %s" % (PROD_PKG, CAND_PKG, err[:400]))
        st["package"] = "created by cp -a from %s" % PROD_PKG
        tmp = CAND_PKG + "/program/llm.loom.new"
        shutil.copyfile(CAND_LLM, tmp)
        os.replace(tmp, CAND_PKG + "/program/llm.loom")
    if sha_file(CAND_PKG + "/program/llm.loom") != CAND_SHA:
        raise Abort("arm B package llm.loom sha != %s" % CAND_SHA)
    if sha_file(CAND_PKG + "/program/storage.loom") != STORAGE_SHA:
        raise Abort("arm B storage.loom sha != the documented 5133094f...")
    drift = []
    for root, dirs, files in os.walk(PROD_PKG + "/program"):
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), PROD_PKG + "/program")
            if rel == "llm.loom":
                continue
            if sh("test -e %s" % os.path.join(CAND_PKG, "program", rel), timeout=30)[0] != 0:
                drift.append(rel + " (missing)")
                continue
            if rel.endswith(".loom") or rel.endswith(".json"):
                if sha_file(PROD_PKG + "/program/" + rel) != sha_file(CAND_PKG + "/program/" + rel):
                    drift.append(rel)
    st["other_program_files_identical"] = not drift
    st["drift"] = drift or None
    if drift:
        raise Abort("unexpected program drift in the arm-B package: %s" % drift)

    # deck: identical to the production deck except model.path (+notes); `name` is left as-is so
    # the served model id is the same on both arms and no probe has to special-case an arm.
    rc, out, _ = sh("cat %s" % PROD_DECK, timeout=60)
    deck = json.loads(out)
    assert deck["name"] == MODEL, deck["name"]
    fields_before = json.loads(json.dumps(deck["definition"]))
    deck["model"]["path"] = CAND_PKG + "/model.json"
    deck["definition"]["options"]["notes"] = (
        deck["definition"]["options"].get("notes", "") +
        " 2026-12-07 (tools/c2/apu-rebase-batch-20261206): arm B of the batched window - "
        "llm.loom c8ab834b... (rebased honest program), storage unchanged (5133094f...); "
        "no capacity field touched.")
    if json.loads(json.dumps(deck["definition"])) != fields_before:
        raise Abort("the arm-B deck changed a definition field - only model.path may differ")
    with open(CAND_DECK + ".new", "w") as f:
        f.write(json.dumps(deck, indent=1))
    os.replace(CAND_DECK + ".new", CAND_DECK)
    st["deck"] = CAND_DECK
    st["deck_diff_vs_prod"] = {"name": deck["name"], "model.path": deck["model"]["path"]}
    jdump("stage.json", st)
    return st


def deploy(label, deck, extra_flags=""):
    """serve_deck.sh with timing; returns (rc, tail-of-output, seconds)."""
    t0 = time.time()
    rc, out, err = sh("bash %s %s %s %s %s%s" % (SERVE_DECK_SH, deck, MODEL, MEMORY_BYTES, label,
                                                 extra_flags), timeout=DEPLOY_TIMEOUT + 300)
    return rc, out[-4000:] + "\n--stderr--\n" + err[-1500:], round(time.time() - t0, 1)


# --------------------------------------------------------------------------- measurement

def ask(content, max_tokens, timeout):
    body = json.dumps({"model": MODEL,
                       "messages": [{"role": "user", "content": content}],
                       "max_tokens": max_tokens, "temperature": 1.0, "stream": False}).encode()
    req = urllib.request.Request(URL + "/v1/chat/completions", body,
                                 {"Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as f:
            d = json.load(f)
    except urllib.error.HTTPError as e:
        raise Abort("HTTP %s from /v1/chat/completions: %s" % (e.code, e.read().decode()[:300]))
    wall = round(time.time() - t0, 2)
    u = d.get("usage") or {}
    if "prompt_tokens" not in u:
        raise Abort("no usage.prompt_tokens in the response: %s" % json.dumps(d)[:300])
    return {"wall": wall,
            "pt": u["prompt_tokens"],
            "ct": u.get("completion_tokens"),
            "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0)}


def trim_pools():
    req = urllib.request.Request(URL + "/v1/pools/trim", data=b"{}",
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=60).read()
    except Exception as e:                       # a failed trim is recorded, not fatal
        return str(e)
    return None


def prefill_probe(depth, arm, block):
    """PROTOCOL §3: one cold prefill request, max_tokens 1, unique prefix -> cached_tokens 0."""
    nonce = "%s%d-%d" % (arm, block, int(time.time()))
    content = "[%s] " % nonce + FILLER * depth["reps"] + "\n\nReply with OK."
    trim_err = trim_pools()
    r = ask(content, 1, depth["timeout_s"])
    if r["wall"] > depth["timeout_s"]:
        raise Abort("%s/%s wall %.1fs exceeds the 3x tier budget %ss"
                    % (arm, depth["id"], r["wall"], depth["timeout_s"]))
    if r["cached"] != 0:
        raise Abort("%s/%s cached_tokens=%s, the protocol requires 0 (distinct prefix per trial)"
                    % (arm, depth["id"], r["cached"]))
    return {"metric": "prefill_tps", "value": round(r["pt"] / r["wall"], 1),
            "prompt_tokens": r["pt"], "cached_tokens": r["cached"], "wall_s": r["wall"],
            "nonce": nonce, "trim_error": trim_err}


def decode_probe(depth, arm, block):
    """PROTOCOL §3: two warm-ups, then the (8, 256) pair. decode_tps = d_tokens / d_wall, so the
    hidden thinking preamble and the prefill of the shared prefix cancel between the two legs."""
    content = FILLER * depth["reps"] + "\n\nReply with a short sentence about foxes."
    t0 = time.time()
    for _ in range(2):                                        # establish the cached prefix
        ask(content, 1, depth["timeout_s"])
    a = ask(content, 8, depth["timeout_s"])
    b = ask(content, 256, depth["timeout_s"])
    total = round(time.time() - t0, 2)
    if total > depth["timeout_s"]:
        raise Abort("%s/%s probe wall %.1fs exceeds the 3x tier budget %ss"
                    % (arm, depth["id"], total, depth["timeout_s"]))
    for leg, r in (("8", a), ("256", b)):
        if r["cached"] < 0.95 * r["pt"]:
            raise Abort("%s/%s leg %s cached_tokens=%s < 0.95*prompt_tokens=%s (the protocol "
                        "measures decode on a warm prefix)" % (arm, depth["id"], leg, r["cached"], r["pt"]))
    dt = round(b["wall"] - a["wall"], 2)
    n = (b["ct"] or 0) - (a["ct"] or 0)
    if dt <= 0 or n <= 0:
        raise Abort("%s/%s decode pair unusable (dt=%s, new_tokens=%s)" % (arm, depth["id"], dt, n))
    return {"metric": "decode_tps", "value": round(n / dt, 2),
            "prompt_tokens": b["pt"], "cached_tokens": b["cached"], "wall_s": b["wall"],
            "wall_8": a["wall"], "wall_256": b["wall"], "new_tokens": n,
            "probe_wall_s": total}


def run_block(arm, block):
    """One block = the four depths in the fixed order P12, P78, D32, D132 (PROTOCOL §4)."""
    deadline()
    t0 = time.time()
    sha, card = program_sha(PROD_DECK if arm == "A" else CAND_DECK)
    block_rec = {"block": block, "arm": arm, "start": now(),
                 "program_sha_resolved_from_deck": sha, "card": card, "depths": {}}
    for depth in DEPTHS:
        deadline()
        t1 = time.time()
        rec = decode_probe(depth, arm, block) if depth["kind"] == "decode" \
            else prefill_probe(depth, arm, block)
        rec.update({"block": block, "arm": arm, "depth": depth["id"], "ts": now(),
                    "requested_s": depth["timeout_s"], "measured_s": round(time.time() - t1, 2)})
        append_run(rec)
        block_rec["depths"][depth["id"]] = {"value": rec["value"], "metric": rec["metric"],
                                            "seconds": rec["measured_s"]}
    block_rec["end"] = now()
    block_rec["wall_s"] = round(time.time() - t0, 1)
    jdump("block-%d-%s.json" % (block, arm), block_rec)
    return block_rec


# --------------------------------------------------------------------------- restore / verify

def restore():
    if _state["restored"]:
        return None
    _state["restored"] = True
    label = "rebasebatch-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    rc, out, secs = deploy(label, PROD_DECK)
    jdump("restore.json", {"label": label, "rc": rc, "seconds": secs, "out": out})
    if rc != 0:
        raise Abort("RESTORE FAILED (serve_deck.sh rc=%s):\n%s" % (rc, out[-2000:]))
    return secs


def verify():
    v = {"ts": now()}
    sha, card = program_sha(PROD_DECK)
    v["arm_A_deck"] = PROD_DECK
    v["arm_A_card"] = card
    v["arm_A_program_sha"] = sha
    v["arm_A_sha_matches_protocol"] = (sha == PROD_SHA)
    st, d = http_json("/v1/models")
    v["models_http"] = st
    v["model_ids"] = [m.get("id") for m in (d.get("data") or [])] if st == 200 else None
    v["models_non_empty"] = bool(v["model_ids"])
    st, d = http_json("/v1/status")
    v["status_http"] = st
    if st == 200:
        for m in (d.get("data") or []):
            if m.get("id") == MODEL:
                loom = m.get("loom") or {}
                v["registration"] = loom.get("registration")
                v["compile_errors"] = (loom.get("compilation") or {}).get("errors")
                v["context_length"] = m.get("context_length")
                pools = ((d.get("server") or {}).get("resources") or {}).get("pools") or []
                if pools:
                    v["pool_limit_bytes"] = (pools[0].get("memory") or {}).get("retained", {}).get("limit_bytes")
    rc, out, _ = sh("systemctl is-active loom-serve-apu loom-pool-guard-apu 2>&1", timeout=30)
    v["units"] = out.split()
    rc, out, _ = sh("""python3 - <<'EOF'
import json,urllib.request
body={"model":%r,"messages":[{"role":"user","content":"What is 17 x 23? Reply with only the number."}],
      "max_tokens":64,"temperature":0.0,"stream":False}
req=urllib.request.Request(%r+"/v1/chat/completions",data=json.dumps(body).encode(),
                           headers={"Content-Type":"application/json"})
d=json.load(urllib.request.urlopen(req,timeout=600))
print(repr((((d.get("choices") or [{}])[0].get("message") or {}).get("content") or "")))
EOF""" % (MODEL, URL), timeout=660)
    v["completion_probe_raw"] = out.strip()[:400]
    v["completion_contains_391"] = "391" in out
    if not v["arm_A_sha_matches_protocol"]:
        raise Abort("restore verification: arm A sha is %s" % v["arm_A_program_sha"])
    if not v["models_non_empty"]:
        raise Abort("restore verification: /v1/models is empty")
    if not v["completion_contains_391"]:
        raise Abort("restore verification: the real completion did not contain 391")
    jdump("verify-live.json", v)
    return v


def finalize():
    """atexit/signal backstop: if the window ended without restoring, restore now."""
    if _state["finalized"]:
        return
    _state["finalized"] = True
    try:
        restore()
        verify()
    except Exception as e:                                  # pragma: no cover - last resort
        jdump("finalize-error.json", {"error": repr(e), "ts": now()})


# --------------------------------------------------------------------------- main

def main():
    atexit.register(finalize)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: sys.exit(1))
    run = {"window": "apu-rebase-batch-20261206", "started": now(), "protocol": "PROTOCOL.md"}
    try:
        preflight()
        # ---- block 1 (arm A): the production service is already live, so this block costs no restart
        run["block_A1"] = run_block("A", 1)
        # ---- stage + deploy arm B
        run["stage"] = stage_candidate()
        attempts = []
        for i in range(1, DEPLOY_ATTEMPTS + 1):
            rc, out, secs = deploy("rebasehonest-%d" % i, CAND_DECK)
            attempts.append({"attempt": i, "rc": rc, "seconds": secs, "out": out})
            if rc == 0:
                break
        run["deploy_arm_b"] = {"attempts": attempts, "ok": attempts[-1]["rc"] == 0}
        jdump("deploy-arm-b.json", run["deploy_arm_b"])
        if attempts[-1]["rc"] != 0:
            raise Abort("arm B failed readiness twice (see results/deploy-arm-b.json)")
        run["block_B1"] = run_block("B", 2)
        run["block_B2"] = run_block("B", 3)
        # ---- restore arm A, then measure the second arm-A block on the restored service
        run["restore_seconds"] = restore()
        run["block_A2"] = run_block("A", 4)
        run["verify"] = verify()
        run["ended"] = now()
        run["total_wall_s"] = round(time.time() - t_start, 1)
        _state["finalized"] = True
        jdump("window.json", run)
        return 0
    except Exception as e:
        run["error"] = repr(e)
        run["ended"] = now()
        run["total_wall_s"] = round(time.time() - t_start, 1)
        jdump("window-abort.json", run)
        raise


if __name__ == "__main__":
    sys.exit(main())
