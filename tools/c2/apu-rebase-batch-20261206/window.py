#!/usr/bin/env python3
"""window.py — apu-rebase-batch-20261206 driver, run ON strix-play ($HOME/apu-rebase-batch-20261206).

Executes PROTOCOL.md exactly: four blocks A B B A over the four registered depths, arm B staged
from the sha-pinned candidate program, every failure path restoring arm A.

  preflight        host, units, the single-serve invariant, the arm-A program sha, port, dmesg
  block 1 (A)      measured against the service that is already running (no restart)
  stage arm B      build the package from the source package the candidate program was written for
                   (amendment 3), then gate on preflight.py - the package/candidate weight-policy
                   compatibility check. A REFUSE aborts before any unit is touched.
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
import importlib.util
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
ATTEMPT = os.environ.get("WINDOW_ATTEMPT") or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
RESULTS = Path(os.environ.get("WINDOW_RESULTS") or (BASE / "results" / ATTEMPT))
LOGS = BASE / "logs"
INCOMING = BASE / "incoming"

URL = "http://127.0.0.1:8402"
MODEL = "inkling-apu-pool64"
SERVE_DECK_SH = "/home/austinsr/apu-scaling-20261203/serve_deck.sh"
MEMORY_BYTES = "64gib"

# The pool the window trims, and the target it asks for. `REGISTERED_*` is the value the server
# itself reports (the accepted trim response for this service carries {"pool": {"key": "pool", ...}}),
# so it is a pin, not a guess; TRIM_POOL/TRIM_TARGET_BYTES are the env-overridable form the call uses,
# following the same rule as every other registered value in this file (see the block below).
# Docs/50 row 9: attempts 1-4 POSTed an empty body and every prefill record carried
# `trim_error: "HTTP Error 400: Bad Request"`. The accepted request shape was pinned by
# loom-optimized:tools/c2/apu-d3-accounting-20261208 run 20261208T171500Z (HTTP 200).
REGISTERED_TRIM_POOL = "pool"
REGISTERED_TRIM_TARGET_BYTES = 0
TRIM_POOL = os.environ.get("WINDOW_TRIM_POOL", REGISTERED_TRIM_POOL)
TRIM_TARGET_BYTES = int(os.environ.get("WINDOW_TRIM_TARGET_BYTES",
                                       str(REGISTERED_TRIM_TARGET_BYTES)))
TRIM_EXPECTED = {"pool": REGISTERED_TRIM_POOL, "target_bytes": REGISTERED_TRIM_TARGET_BYTES}

# Every path the protocol registers is overridable by env, because attempts 1-4 each needed a
# different arm-B package/deck pair and the only way to express that used to be editing the
# constants (which then disagreed with what PROTOCOL.md said).
PROD_DECK = os.environ.get("WINDOW_PROD_DECK", "/home/austinsr/loom-decks/inkling-apu-pool64.json")
PROD_PKG = os.environ.get("WINDOW_PROD_PKG", "/home/austinsr/models/Inkling-attnv2-pool64")
PROD_SHA = "854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360"

CAND_LLM = os.environ.get("WINDOW_CAND_LLM", str(INCOMING / "llm.rebase-fp8.honest.loom"))
CAND_SHA = "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"
CAND_STORAGE = os.environ.get("WINDOW_CAND_STORAGE", str(INCOMING / "storage.rebase-fp8.loom"))
STORAGE_SHA = "5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f"
# PROTOCOL §2 + amendment 3: the arm-B package is built from the package whose declared weight
# policy matches the candidate program (the Swift package - arm A's carries the p40 policy and the
# service rejected the candidate against it with error.code 3), and PREFLIGHT_PY decides that
# question before a unit is touched. See preflight.py / CONTROLS.md in this directory.
CAND_PKG = os.environ.get("WINDOW_CAND_PKG",
                          "/home/austinsr/models/Inkling-attnv2-pool64-rebasehonest")
CAND_SOURCE = os.environ.get("WINDOW_CAND_SOURCE", PROD_PKG)
CAND_DECK = os.environ.get("WINDOW_CAND_DECK",
                           "/home/austinsr/loom-decks/inkling-apu-pool64-rebasehonest.json")
PREFLIGHT_PY = os.environ.get("WINDOW_PREFLIGHT_PY", str(BASE / "preflight.py"))

DEADLINE_MIN = 150
DEPLOY_ATTEMPTS = 2
DEPLOY_TIMEOUT = 900

# PROTOCOL §3 — the four registered depths. `reps` is the exact FILLER repeat count, so the depth
# is defined by the byte count of the prompt and the API-reported token count is checked (§3,
# trap 44); tier_s/timeout_s are the measured tier and the 3x abort threshold.
DEPTHS = [
    {"id": "P12", "kind": "prefill", "reps": 1002, "expect_tokens": 12023, "tier_s": 9.8, "timeout_s": 30},
    {"id": "P78", "kind": "prefill", "reps": 6502, "expect_tokens": 78020, "tier_s": 63.3, "timeout_s": 195},
    {"id": "D32", "kind": "decode", "reps": 3202, "expect_tokens": 38426, "tier_s": 30.0, "timeout_s": 90},
    {"id": "D132", "kind": "decode", "reps": 11002, "expect_tokens": 132026, "tier_s": 114.0, "timeout_s": 345},
]
FILLER = "The quick brown fox jumps over the lazy dog. "

t_start = time.time()
_state = {"finalized": False, "restored": False}


class Abort(Exception):
    pass


class TrimError(Exception):
    """The pool endpoint refused the trim request, or answered it inconsistently.

    A 400 means the payload this file sends is not the shape the server accepts - a driver defect,
    not a measurement condition - so it aborts the window instead of being filed into the record
    as `trim_error` the way the old empty-body call did (docs/50 row 9)."""


# --------------------------------------------------------------------------- pure request builders

def trim_payload(pool=None, target_bytes=None):
    """The /v1/pools/trim body: {"pool": <key>, "target_bytes": <int>}, the two fields the server
    requires. Pure and parameterised so the selftest can assert the exact bytes without a host."""
    return {"pool": TRIM_POOL if pool is None else pool,
            "target_bytes": TRIM_TARGET_BYTES if target_bytes is None else int(target_bytes)}


def trim_report(body, status, raw):
    """Pure half of trim_pools: turn a response into the pool record, or a named failure.

    Anything but 200 raises TrimError with the server's own wording (a 400 body is
    "trim requires pool and target_bytes" - the evidence that the request was malformed, which the
    old code reduced to "HTTP Error 400: Bad Request" and kept as data). A 200 whose `pool.key`
    names a pool other than the one addressed also raises: a trim that trimmed the wrong pool would
    otherwise be silently believed."""
    sent = json.dumps(body, sort_keys=True)
    if status != 200:
        raise TrimError("POST %s/v1/pools/trim body=%s -> HTTP %s: %s"
                        % (URL, sent, status, raw[:200]))
    try:
        d = json.loads(raw)
    except ValueError:
        raise TrimError("POST %s/v1/pools/trim body=%s -> 200 but not JSON: %r"
                        % (URL, sent, raw[:200]))
    key = d.get("pool").get("key") if isinstance(d.get("pool"), dict) else None
    if key is not None and key != body.get("pool"):
        raise TrimError("POST %s/v1/pools/trim body=%s -> 200 for pool %r, not the pool addressed"
                        % (URL, sent, key))
    return d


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
    link = RESULTS.parent / "LATEST"
    try:
        if link.is_symlink() or link.exists():
            link.unlink()
        os.symlink(RESULTS.name, link)
    except OSError:
        pass                                    # a missing convenience link is not a failure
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

def build_arm_deck(prod_deck, cand_pkg, note):
    """Derive the arm-B deck from the production deck: only `model.path` (plus a notes stamp) may
    differ. Returns (deck, problems); a non-empty problems list means the deck would change
    something the protocol does not allow. Pure function so it can be unit-tested off-box
    (attempt 3 died here: it compared the deck against itself *after* editing `notes`, so the
    check could only ever fail)."""
    deck = json.loads(json.dumps(prod_deck))
    if deck.get("name") != MODEL:
        return deck, ["deck name is %r, expected %r" % (deck.get("name"), MODEL)]
    if "model" not in deck or "definition" not in deck:
        return deck, ["deck has no model/definition section"]
    deck["model"]["path"] = cand_pkg.rstrip("/") + "/model.json"
    deck["definition"].setdefault("options", {})["notes"] = \
        (deck["definition"]["options"].get("notes", "") + " " + note).strip()
    a, b = json.loads(json.dumps(prod_deck)), json.loads(json.dumps(deck))
    a["model"].pop("path"), b["model"].pop("path")
    a["definition"]["options"].pop("notes"), b["definition"]["options"].pop("notes")
    return deck, ([] if a == b else
                  ["deck differs in a field other than model.path/notes: %s vs %s"
                   % (json.dumps(a)[:200], json.dumps(b)[:200])])


def raises(exc, fn, *args, **kwargs):
    """True when fn(*args) raises exactly `exc` — lets the selftest assert failures, not only
    values (an unchecked `try/except` in a probe is what hid the trim 400 for four attempts)."""
    try:
        fn(*args, **kwargs)
    except exc:
        return True
    return False


def load_with_env(**env):
    """Load an independent copy of this file with `env` applied, and return it.

    The env-wired constants are read at import time, so the only way to assert an override without
    mutating this module's state (or reaching a host) is to execute a second copy in a module
    object of its own. Side-effect-free: the module body only computes constants and defs."""
    saved = {k: os.environ.get(k) for k in env}
    os.environ.update({k: v for k, v in env.items() if v is not None})
    try:
        spec = importlib.util.spec_from_file_location("window_loaded_with_env",
                                                      os.path.abspath(__file__))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def selftest():
    """Pure-logic checks that do not need the box: deck derivation, depth arithmetic, records,
    and the trim request/response pair."""
    global RESULTS
    import tempfile
    ok = True
    def check(name, cond, detail=""):
        nonlocal ok
        print(("PASS %-46s %s" % (name, detail)) if cond else ("FAIL %-46s %s" % (name, detail)))
        ok = ok and bool(cond)
    prod = {"name": MODEL, "model": {"path": PROD_PKG + "/model.json"},
            "definition": {"memory_bytes": "64gib", "options": {"notes": "old", "a": 1}}}
    deck, probs = build_arm_deck(prod, "/tmp/pkgb", "note here")
    expected = {"name": MODEL, "model": {"path": "/tmp/pkgb/model.json"},
                "definition": {"memory_bytes": "64gib", "options": {"notes": "old note here",
                                                                     "a": 1}}}
    check("deck: builder output is exactly prod + allowed fields",
          probs == [] and deck == expected, "problems=%s deck=%s" % (probs, json.dumps(deck)[:120]))
    nokey = {"name": MODEL, "model": {"path": "/x/model.json"}}
    _, probs = build_arm_deck(nokey, "/tmp/pkgb", "n")
    check("deck: a deck with no definition is refused", probs != [], "problems=%s" % probs[:1])
    wrong = {"name": "other-model", "model": {"path": "/x/model.json"}, "definition": {}}
    _, probs = build_arm_deck(wrong, "/tmp/pkgb", "n")
    check("deck: a renamed model is refused", probs != [], "problems=%s" % probs[:1])
    for d in DEPTHS:                       # amendment 1: 45-byte FILLER == 12 tokens per repeat
        dev = abs(d["reps"] * 12 - d["expect_tokens"]) / float(d["expect_tokens"])
        check("depth %s: reps*12 == prompt_tokens" % d["id"], dev <= 0.01,
              "reps=%d*12=%d vs %d (%.2f%%)" % (d["reps"], d["reps"] * 12, d["expect_tokens"], dev * 100))
    check("trim: trim_payload() is the registered request", trim_payload() == TRIM_EXPECTED,
          "body=%s" % json.dumps(trim_payload(), sort_keys=True))
    check("trim: the registered request is exactly {pool: pool, target_bytes: 0}",
          TRIM_EXPECTED == {"pool": "pool", "target_bytes": 0},
          "REGISTERED_TRIM_POOL=%r REGISTERED_TRIM_TARGET_BYTES=%r"
          % (REGISTERED_TRIM_POOL, REGISTERED_TRIM_TARGET_BYTES))
    check("trim: pool and target are parameters, not inlined in the call",
          trim_payload("pool-b", 4096) == {"pool": "pool-b", "target_bytes": 4096},
          "body=%s" % json.dumps(trim_payload("pool-b", 4096), sort_keys=True))
    env_mod = load_with_env(WINDOW_TRIM_POOL="pool-from-env",
                            WINDOW_TRIM_TARGET_BYTES="4096")
    check("trim: WINDOW_TRIM_POOL/WINDOW_TRIM_TARGET_BYTES feed the payload",
          env_mod.trim_payload() == {"pool": "pool-from-env", "target_bytes": 4096}
          and (env_mod.REGISTERED_TRIM_POOL, env_mod.REGISTERED_TRIM_TARGET_BYTES)
          == ("pool", 0),
          "body=%s" % json.dumps(env_mod.trim_payload(), sort_keys=True))
    ok_body = json.dumps({"pool": {"key": "pool"}, "target_bytes": 0})
    check("trim: a 200 naming the addressed pool returns its record",
          trim_report(trim_payload(), 200, ok_body) == json.loads(ok_body), "")
    check("trim: a 400 is a named failure, not a recorded one",
          raises(TrimError, trim_report, trim_payload(), 400,
                 "trim requires pool and target_bytes"), "TrimError on HTTP 400")
    check("trim: a 200 that names a different pool is refused",
          raises(TrimError, trim_report, trim_payload(), 200,
                 json.dumps({"pool": {"key": "other"}, "target_bytes": 0})), "")
    check("trim: a 200 with an unparseable body is refused",
          raises(TrimError, trim_report, trim_payload(), 200, "not-json"), "")
    tmp = Path(tempfile.mkdtemp())
    RESULTS = tmp / "results"
    jdump("t.json", {"a": 1})
    check("jdump writes parseable json", json.load(open(RESULTS / "t.json")) == {"a": 1}, "")
    check("jdump maintains the LATEST symlink", (RESULTS.parent / "LATEST").is_symlink(), "")
    append_run({"block": 1, "value": 2})
    append_run({"block": 2, "value": 3})
    rows = [json.loads(l) for l in open(RESULTS / "runs.jsonl")]
    check("append_run appends parseable jsonl", [r["value"] for r in rows] == [2, 3], "")
    RESULTS = tmp / "results2"
    jdump("t2.json", {"b": 2})
    check("per-attempt dir is created on demand", (RESULTS / "t2.json").is_file(), "")
    print("selftest:", "OK" if ok else "FAILED")
    return 0 if ok else 1


def build_package(source, dest):
    """Stage the arm-B package from `source` (the package whose weight policy the candidate
    program was written for) by hardlink copy, then replace the program pair (llm.loom +
    storage.loom) with the sha-pinned candidate files.

    `cp -al` never duplicates the checkpoint (18 GB of .gguf come along as extra links to the same
    inodes); a plain `cp -a`/`cp -r` is the fallback when source and dest are on different
    filesystems. Every replacement is write-to-.new + `os.replace`: writing through a hardlink with
    `cp` would edit the *source* package's file in place."""
    if not os.path.isdir(source):
        raise Abort("candidate source package %s does not exist" % source)
    rc, _, err = sh("cp -al %s %s 2>/dev/null || cp -a %s %s || cp -r %s %s"
                    % (source, dest, source, dest, source, dest), timeout=900)
    if rc != 0:
        raise Abort("staging %s -> %s failed: %s" % (source, dest, err[:400]))
    for rel, src in (("program/llm.loom", CAND_LLM), ("program/storage.loom", CAND_STORAGE)):
        if not os.path.isfile(src):
            raise Abort("candidate file %s is not staged" % src)
        tmp = os.path.join(dest, rel + ".new")
        shutil.copyfile(src, tmp)
        os.chmod(tmp, 0o644)
        os.replace(tmp, os.path.join(dest, rel))          # replaces the link, never writes through
    return "hardlink-copied from %s; program/llm.loom + program/storage.loom replaced" % source


def package_preflight(pkg, program, label):
    """Run the pre-deploy compatibility check (preflight.py) and return its report.

    This is the check whose absence cost attempts 1-4: the candidate program and the package's
    declared weight policy were never compared before the unit was swapped, so the service itself
    was the first oracle and the revert cycle was ~20 min per attempt. A REFUSE here aborts the
    window before anything is restarted."""
    RESULTS.mkdir(parents=True, exist_ok=True)
    out_json = RESULTS / ("%s-preflight.json" % label)
    if not os.path.isfile(PREFLIGHT_PY):
        raise Abort("preflight script %s is not staged" % PREFLIGHT_PY)
    rc, out, err = sh("python3 %s --package %s --program %s --json %s" %
                      (PREFLIGHT_PY, pkg, program, out_json), timeout=1800)
    if rc not in (0, 1):
        raise Abort("preflight for %s exited %d: %s" % (label, rc, (out + err)[:400]))
    with open(out_json) as f:
        report = json.load(f)
    if rc == 1:
        raise Abort("preflight refused %s: %s" % (label, report.get("reason", "no reason")))
    return report


def stage_candidate():
    """PROTOCOL §2 + amendment 3: stage the arm-B package from the package whose weight policy the
    candidate was written for (default: the arm-A package), verify every other program file is
    byte-identical to the source, gate on preflight.py, then derive the arm-B deck (name unchanged,
    only model.path and the notes differ)."""
    st = {"ts": now(), "source_package": CAND_SOURCE}
    if not os.path.isfile(CAND_LLM):
        raise Abort("candidate program %s is not staged" % CAND_LLM)
    if sha_file(CAND_LLM) != CAND_SHA:
        raise Abort("staged candidate sha %s != %s" % (sha_file(CAND_LLM), CAND_SHA))
    st["candidate_sha_verified"] = CAND_SHA
    if os.path.exists(CAND_PKG):
        st["package"] = "reused (already existed)"
    else:
        st["package"] = build_package(CAND_SOURCE, CAND_PKG)
    if sha_file(CAND_PKG + "/program/llm.loom") != CAND_SHA:
        raise Abort("arm B package llm.loom sha != %s" % CAND_SHA)
    if sha_file(CAND_PKG + "/program/storage.loom") != STORAGE_SHA:
        raise Abort("arm B storage.loom sha != the documented 5133094f...")
    drift = []
    for root, dirs, files in os.walk(os.path.join(CAND_SOURCE, "program")):
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), os.path.join(CAND_SOURCE, "program"))
            if rel in ("llm.loom", "storage.loom"):
                continue
            if sh("test -e %s" % os.path.join(CAND_PKG, "program", rel), timeout=30)[0] != 0:
                drift.append(rel + " (missing)")
                continue
            if rel.endswith(".loom") or rel.endswith(".json"):
                if sha_file(os.path.join(CAND_SOURCE, "program", rel)) != \
                        sha_file(os.path.join(CAND_PKG, "program", rel)):
                    drift.append(rel)
    st["other_program_files_identical"] = not drift
    st["drift"] = drift or None
    if drift:
        raise Abort("unexpected program drift in the arm-B package: %s" % drift)
    # the gate that decides whether this package can host this program at all
    st["preflight"] = package_preflight(CAND_PKG, CAND_LLM, "package")["verdict"]
    st["preflight_report"] = "results/%s/package-preflight.json" % RESULTS.name

    # deck: identical to the production deck except model.path (+notes); `name` is left as-is so
    # the served model id is the same on both arms and no probe has to special-case an arm.
    rc, out, _ = sh("cat %s" % PROD_DECK, timeout=60)
    prod_deck = json.loads(out)
    deck, problems = build_arm_deck(
        prod_deck, CAND_PKG,
        "(tools/c2/apu-rebase-batch-20261206) arm B of the batched window: llm.loom c8ab834b... "
        "(rebased honest program) + storage 5133094f..., weights from %s (the package this program "
        "was written for, preflight PASS), no capacity field touched." % CAND_SOURCE)
    if problems:
        raise Abort("arm-B deck rejected: %s" % "; ".join(problems))
    with open(CAND_DECK + ".new", "w") as f:
        f.write(json.dumps(deck, indent=1))
    os.replace(CAND_DECK + ".new", CAND_DECK)
    st["deck"] = CAND_DECK
    st["deck_diff_vs_prod"] = {"name": deck["name"], "model.path": deck["model"]["path"],
                               "notes": deck["definition"]["options"]["notes"][:200]}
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
    """One /v1/chat/completions call. Never raises: a failed leg is data, not a crash, so the
    record is kept and voided by the caller (amendment 2 — the first two attempts aborted and lost
    their evidence because a failing request propagated out of the block)."""
    body = json.dumps({"model": MODEL,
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


def trim_pools(pool=None, target_bytes=None, timeout=60):
    """POST /v1/pools/trim with the body the SDK 0.3.0 server accepts, and return its record.

    The body is `trim_payload()` - {"pool": TRIM_POOL, "target_bytes": TRIM_TARGET_BYTES} - i.e.
    the request verified against the live service by loom-optimized:tools/c2/apu-d3-accounting-20261208
    run 20261208T171500Z (HTTP 200 + the pool record). Before that this call sent `data=b"{}` and
    400ed on every probe; the 400 was correct behaviour for an empty body (docs/50 row 9), and the
    window's error now aborts instead of being recorded, so a window can no longer report itself
    measured while its trim step was broken.

    The pool key is parameterised (env WINDOW_TRIM_POOL) rather than inlined, and the empty body's
    old "target_bytes must be nonzero" reading is retired: the accepted request uses 0.
    """
    body = trim_payload(pool, target_bytes)
    req = urllib.request.Request(URL + "/v1/pools/trim", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return trim_report(body, r.status, r.read().decode())
    except urllib.error.HTTPError as e:            # 4xx/5xx: the body carries the server's reason
        return trim_report(body, e.code, e.read().decode("utf-8", "replace"))


def prefill_probe(depth, arm, block):
    """PROTOCOL §3: one cold prefill request, max_tokens 1, unique prefix -> cached_tokens 0.
    Returns (record, void_reason); the record is always written, the reason marks it unusable."""
    nonce = "%s%d-%d" % (arm, block, int(time.time()))
    content = "[%s] " % nonce + FILLER * depth["reps"] + "\n\nReply with OK."
    trim_pools()          # raises TrimError before the request if the pool refuses the call
    r = ask(content, 1, depth["timeout_s"])
    # `trim_error` is kept for record-schema continuity with attempts 1-4; it is now always None,
    # because a refused trim aborts the window (TrimError) instead of being recorded (row 9).
    rec = {"metric": "prefill_tps", "prompt_tokens": r["pt"], "cached_tokens": r["cached"],
           "wall_s": r["wall"], "nonce": nonce, "trim_error": None}
    reasons = []
    if not r["ok"]:
        reasons.append("request failed: %s" % r["error"])
    else:
        rec["value"] = round(r["pt"] / r["wall"], 1) if r["wall"] else None
        if r["wall"] > depth["timeout_s"]:
            reasons.append("wall %.1fs exceeds the registered budget %ss (3x the %.1fs tier)"
                           % (r["wall"], depth["timeout_s"], depth["tier_s"]))
        if r["cached"] != 0:
            reasons.append("cached_tokens=%s, the protocol requires 0 (distinct prefix per trial)"
                           % r["cached"])
        if r["pt"] != depth["expect_tokens"] and abs(r["pt"] - depth["expect_tokens"]) > 0.01 * depth["expect_tokens"]:
            reasons.append("prompt_tokens=%s, protocol §3 registers %s (deviation > 1%%, trap 44)"
                           % (r["pt"], depth["expect_tokens"]))
    return rec, "; ".join(reasons) or None


def decode_probe(depth, arm, block):
    """PROTOCOL §3: two warm-ups, then the (8, 256) pair. decode_tps = d_tokens / d_wall, so the
    hidden thinking preamble and the prefill of the shared prefix cancel between the two legs."""
    content = FILLER * depth["reps"] + "\n\nReply with a short sentence about foxes."
    t0 = time.time()
    legs = []
    for _ in range(2):                                      # establish the cached prefix
        legs.append(ask(content, 1, depth["timeout_s"]))
    a = ask(content, 8, depth["timeout_s"])
    b = ask(content, 256, depth["timeout_s"])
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
        if b["cached"] is not None and b["cached"] < 0.95 * b["pt"]:
            reasons.append("cached_tokens=%s < 0.95*prompt_tokens=%s (the protocol measures "
                           "decode on a warm prefix)" % (b["cached"], b["pt"]))
        if a["cached"] is not None and a["cached"] < 0.95 * a["pt"]:
            reasons.append("leg8 cached_tokens=%s < 0.95*prompt_tokens=%s" % (a["cached"], a["pt"]))
    if total > depth["timeout_s"]:
        reasons.append("probe wall %.1fs exceeds the registered budget %ss (3x the %.1fs tier)"
                       % (total, depth["timeout_s"], depth["tier_s"]))
    return rec, "; ".join(reasons) or None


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
        rec, void = (decode_probe(depth, arm, block) if depth["kind"] == "decode"
                     else prefill_probe(depth, arm, block))
        rec.update({"block": block, "arm": arm, "depth": depth["id"], "ts": now(),
                    "requested_s": depth["timeout_s"], "measured_s": round(time.time() - t1, 2),
                    "void_reason": void})
        append_run(rec)
        block_rec["depths"][depth["id"]] = {"metric": rec["metric"], "value": rec.get("value"),
                                            "seconds": rec["measured_s"], "void_reason": void}
    if all(v["void_reason"] for v in block_rec["depths"].values()):
        raise Abort("block %s/%s produced no usable measurement at any depth (see results)"
                    % (arm, block))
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
    sys.exit(selftest() if "--selftest" in sys.argv else main())
