#!/usr/bin/env python3
"""g2a_probe.py - fixed-prompt greedy token-stream probe, 3 reps (card side).

The service-level half of this window's equivalence re-verification
(rules.json equivalence_reverification.g2a_service_level). Same pinned
prompt/params as the normquant2 G2a (trap 20: the probe is a constant, not a
choice). Writes <outdir>/g2a/<arm>_rep{1..3}.json and
<outdir>/g2a/<arm>.json. The cross-arm comparison is the analyzer's job.

Usage (on casper):  g2a_probe.py <arm> <runsd dir>
arm in {ctrl, var}
"""
import json
import os
import sys
import time
import urllib.request

BASE = os.environ.get("LOOM_BASE_URL", "http://127.0.0.1:8402").rstrip("/")
MODEL = os.environ.get("LOOM_MODEL") or "inkling-fp8-4x192k"
REPS = 3


def resolve_model():
    """Configured id, else the first id the service serves (see c4_ladder.py)."""
    global MODEL
    try:
        with urllib.request.urlopen(BASE + "/v1/models", timeout=10) as r:
            ids = [m["id"] for m in json.loads(r.read()).get("data", [])]
        if ids and MODEL not in ids:
            MODEL = ids[0]
    except Exception:
        pass
    return MODEL

# Pinned (identical to normquant2 run_service_level.py FIXED_MESSAGES/
# FIXED_PARAMS):
FIXED_MESSAGES = [{"role": "user",
                   "content": "Explain in three sentences why the sky is blue."}]
FIXED_PARAMS = {"temperature": 0.0, "enable_thinking": False,
                "max_tokens": 512, "stream": False}
RETRY_REPS = 1  # one retry per rep on transport failure only (a completed
                # decode is never re-run: it is data, not noise)


def _loom_paths(obj):
    """Every `path` string in a loom model.json, wherever the schema puts it."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "path" and isinstance(v, str):
                yield v
            else:
                yield from _loom_paths(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _loom_paths(v)


def resolve_program(model_json_path):
    """The program file a model.json resolves to.

    `mj["program"]` is how older packages spelled it; current ones (schema_version 1)
    list programs under presets/services/variants, e.g. presets.chat.programs[0] ->
    programs.source.inputs[0].path = "program/llm.loom", relative to the model.json.
    Prefer llm.loom (the file deployments swap), else the first .loom path found.
    """
    try:
        mj = json.load(open(model_json_path))
        base = os.path.dirname(os.path.abspath(model_json_path))
        direct = mj.get("program") if isinstance(mj.get("program"), str) else None
        cands = [direct] if direct else list(_loom_paths(mj))
        cands = [c for c in cands if isinstance(c, str) and c.endswith(".loom")]
        cands.sort(key=lambda c: (os.path.basename(c) != "llm.loom", len(c)))
        for c in cands:
            p = c if os.path.isabs(c) else os.path.join(base, c)
            if os.path.exists(p):
                return p
    except Exception:
        pass
    return None


def sha_of_service_program():
    """Provenance: which program file the service's model package points at.

    Read-only: /proc/<ExecMainPID>/cmdline -> --model doc -> model.json ->
    program path. Best-effort; recorded as provenance, never gated."""
    try:
        import subprocess
        pid = subprocess.run(
            "systemctl show -p ExecMainPID --value loom-serve-gfx12",
            shell=True, capture_output=True, text=True, timeout=30).stdout.strip()
        with open("/proc/%s/cmdline" % pid, "rb") as fh:
            cmd = fh.read().decode("utf-8", "replace").split("\0")
        for a in cmd:
            if a.startswith("--model="):
                doc = json.load(open(a[len("--model="):]))
                mp = doc["model"] if isinstance(doc.get("model"), str) else \
                    (doc.get("model") or {}).get("path")
                if not mp:
                    continue
                prog = resolve_program(mp)
                if prog:
                    h = __import__("hashlib").sha256()
                    with open(prog, "rb") as f:
                        for c in iter(lambda: f.read(1 << 20), b""):
                            h.update(c)
                    return os.path.abspath(prog), h.hexdigest()
    except Exception:
        pass
    return None, None


def chat(payload):
    req = urllib.request.Request(
        BASE + "/v1/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as fh:
        return json.loads(fh.read())


def main(arm, runsd):
    # The normquant2 window used arms ctrl/var; this campaign uses base/nt. Any non-empty
    # arm name is accepted — the file names are the only thing the arm string controls.
    if not arm or arm.startswith("-"):
        sys.exit("REFUSE: arm must be a non-empty name (e.g. base|nt|ctrl|var)")
    gdir = os.path.join(runsd, "g2a")
    os.makedirs(gdir, exist_ok=True)
    resolve_model()          # the served id, not the stale default (404 otherwise)
    prog_path, prog_sha = sha_of_service_program()
    reps = []
    for i in range(1, REPS + 1):
        payload = {"model": MODEL, "messages": FIXED_MESSAGES}
        payload.update(FIXED_PARAMS)
        rec = None
        for attempt in range(RETRY_REPS + 1):
            t0 = time.time()
            try:
                d = chat(payload)
                ch = d["choices"][0]
                rec = {
                    "arm": arm, "rep": i, "attempt": attempt + 1,
                    "content": ch["message"].get("content", ""),
                    "reasoning": ch["message"].get("reasoning_content", ""),
                    "finish_reason": ch.get("finish_reason"),
                    "usage": d.get("usage"),
                    "wall_s": round(time.time() - t0, 2),
                    "service_program": prog_path,
                    "service_program_sha256": prog_sha,
                }
                break
            except Exception as e:
                if attempt == RETRY_REPS:
                    raise
                print("[g2a-probe] %s rep %d attempt %d failed: %r - retrying"
                      % (arm, i, attempt + 1, e), flush=True)
                time.sleep(5)
        with open(os.path.join(gdir, "%s_rep%d.json" % (arm, i)), "w") as fh:
            json.dump(rec, fh, indent=1)
        print("[g2a-probe] %s rep %d: finish=%s content_bytes=%d wall=%.1fs"
              % (arm, i, rec["finish_reason"],
                 len(rec["content"].encode()), rec["wall_s"]), flush=True)
        reps.append(rec)
    with open(os.path.join(gdir, arm + ".json"), "w") as fh:
        json.dump(reps, fh, indent=1)
    print("[g2a-probe] %s done: %d reps -> %s" % (arm, len(reps),
                                                  os.path.join(gdir, arm + ".json")))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
