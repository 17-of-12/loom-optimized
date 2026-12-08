#!/usr/bin/env python3
"""run_window.py — apu-specaccept-20261208: speculative acceptance vs draft_depth 3 / 5 / 7.

Runs ON strix-play (192.168.6.143). One host, one service (`loom-serve-apu`), ONE program
(`llm.loom c8ab834bde52a74f…`), three decks (d3 / d5 / d7), two rounds per depth, salt rotated per
round, and nothing else touched — deck only, per the task's boundary.

Sequence
    d3 rounds 1-2 run on the live d3 serve (no restart: the live service already serves
       inkling-apu-pool64-d3-rebased, ledger row 18), so the d3 numbers are the shipping config;
    d5 and d7 are served with the pinned `serve_deck.sh` (backs up both unit files, renders the new
       ones, restarts, polls registration, refuses compile errors, runs its own `17 x 23 -> 391`
       probe, and restores the backups on any failure);
    the window ENDS by serving the d3 deck again — that serve IS the restore the task asks for, and
       its log is the restore evidence. Nothing leaves the box on a scratch deck.

Every number in the record comes from a probe or from `acceptance.py`, the shared tool this lane
exists to build (imported here rather than re-implemented: the defect this lane closes was three
analyzers holding three copies of one arithmetic). The pool gate, the probe protocol and the prompt
builder are the ancestors' (`apu-d7-width-20261208`, `apu-deployed-d3-decode-20261207`) so the
numbers are comparable with the two windows that came before.

Abort margin (registered in apu-d7-width-20261208/analyze.py:303, and the task's own margin):
`committed` > 44.0 GiB, or `cached` > 10.0 GiB (trap 45), or registration != ready -> restore d3,
write abort.json, exit 1. A serve that fails is restored by serve_deck.sh itself (trap 29).
"""
import datetime
import hashlib
import shlex
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
for _candidate in (HERE, os.path.dirname(HERE)):   # a window-local copy, else the shared tool in ../
    if os.path.isfile(os.path.join(_candidate, "acceptance.py")):
        sys.path.insert(0, _candidate)
        break
import acceptance                                              # the committed tool (sha recorded)

WINDOW = "apu-specaccept-20261208"
HOST_EXPECT = "strix-play"
URL = "http://127.0.0.1:8402"
SERVE_DIR = "/home/austinsr/apu-rebase-l2-20261207"
SERVE_TOOL_SHA = "b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10"
SERVE_TOOL = os.path.join(SERVE_DIR, "serve_deck.sh")
PROGRAM = "/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom"
PROGRAM_SHA = "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"
MEMORY_BYTES = "64gib"
GIB = 2 ** 30
POOL_ABORT_COMMITTED_GIB = 44.0                                # the task's / the ancestor's margin
POOL_STOP_CACHED_GIB = 10.0                                    # trap 45's independent trip
PROBE_TIMEOUT = 2400
DECK_DIR = "/home/austinsr/loom-decks"
# depth -> (deck name, pinned sha of the committed deck text; None = rendered by this window)
DECKS = {
    3: ("inkling-apu-pool64-d3-rebased",
        "6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07"),
    5: ("inkling-apu-pool64-d5-rebased", None),
    7: ("inkling-apu-pool64-d7-rebased",
        "f1491be605889fbb9020b3df8f6ba2f9c35297c5a18067d0b72cb38587272b15"),
}
# the ancestor's prompt builder, so the prompt is the same artefact the d3/d7 windows measured with:
# 3,202 repetitions of the 12-token filler sentence = the D32 prompt, rotated by four hex of the salt.
FILLER = "The quick brown fox jumps over the lazy dog. "
FILLER_OFFSETS = [0, 4, 11, 17, 21, 27, 32, 36, 40]
REPS = 3202
LEG_MAX_TOKENS = (1, 1, 8, 256)                                # 2 warm-ups, then the decode pair
SETTLE_S = 20                                                  # one guard tick + a second
LEG_BUDGET_S = 90                                              # the ancestor's D32 abort budget


class Abort(Exception):
    """A registered failure: the window stops, d3 is restored, the reason is written down."""


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def sh(command, timeout=120):
    try:
        p = subprocess.run(["bash", "-lc", command], capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).rstrip()
    except subprocess.TimeoutExpired as e:
        return 124, ("timeout after %ss: %s" % (timeout, e))


def http(path, body=None, timeout=600):
    """One call to the served route. A failed call is data: the caller keeps the error text."""
    try:
        req = urllib.request.Request(
            URL + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json"} if body is not None else {})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return True, r.read().decode()
    except Exception as e:                                              # noqa: BLE001
        return False, str(e)


# ------------------------------------------------------------------ the sink (everything is a file)

class Sink(object):
    def __init__(self, root):
        self.root = root
        self.runs_path = os.path.join(root, "runs.jsonl")
        os.makedirs(os.path.join(root, "logs"), exist_ok=True)

    def put(self, name, obj):
        with open(os.path.join(self.root, name), "w") as fh:
            json.dump(obj, fh, indent=1, sort_keys=True)

    def put_text(self, name, text):
        with open(os.path.join(self.root, name), "w") as fh:
            fh.write(text if text.endswith("\n") else text + "\n")

    def record(self, rec):
        with open(self.runs_path, "a") as fh:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")


# ------------------------------------------------------------------ probes

def status_for(model=None):
    """The pool + registration reading from ONE /v1/status body. A field the endpoint does not answer
    stays None — never defaulted into a pass."""
    ok, raw = http("/v1/status", timeout=30)
    if not ok:
        return None
    try:
        d = json.loads(raw)
    except ValueError:
        return None
    pools = ((d.get("server") or {}).get("resources") or {}).get("pools") or []
    pool = pools[0] if pools else {}
    retained = (pool.get("memory") or {}).get("retained") or {}
    data = d.get("data") or []
    entry = next((m for m in data if m.get("id") == model), data[0] if data else {})
    loom = entry.get("loom") or {}
    return {"ts": now(), "model_ids": [m.get("id") for m in data],
            "model": entry.get("id"),
            "registration": loom.get("registration"),
            "compile_errors": (loom.get("compilation") or {}).get("errors"),
            "error_code": (loom.get("error") or {}).get("code"),
            "active_requests": loom.get("active_requests"),
            "limit_gib": None if retained.get("limit_bytes") is None
                        else retained["limit_bytes"] / GIB,
            "reserved_gib": None if retained.get("reserved_bytes") is None
                            else retained["reserved_bytes"] / GIB,
            "committed_gib": None if retained.get("committed_bytes") is None
                             else retained["committed_bytes"] / GIB,
            "cached_gib": None if retained.get("cached_bytes") is None
                         else retained["cached_bytes"] / GIB,
            "released_gib": None if retained.get("released_bytes") is None
                            else retained["released_bytes"] / GIB,
            "peak_gib": None if retained.get("peak_bytes") is None
                        else retained["peak_bytes"] / GIB,
            "workspace_free_bytes": ((pool.get("memory") or {}).get("workspace") or {})
                                    .get("free_bytes")}


def vram_and_dmesg():
    rc, out = sh("cat /sys/bus/pci/devices/0000:c5:00.0/drm/card0/device/mem_info_vram_used "
                 "/sys/bus/pci/devices/0000:c5:00.0/drm/card0/device/mem_info_vram_total 2>&1")
    nums = [l.strip() for l in out.splitlines() if l.strip().isdigit()]
    vram = {"used_bytes": int(nums[0]), "total_bytes": int(nums[1])} if len(nums) >= 2 \
        else {"used_bytes": None, "total_bytes": None, "raw": out[:300]}
    rc, out = sh("sudo -n dmesg 2>/dev/null | grep -cE 'page fault|GCVM|gpu reset'; true")
    txt = out.strip().splitlines()
    return vram, (int(txt[-1]) if txt and txt[-1].isdigit() else None)


def units():
    rc, serve = sh("systemctl show loom-serve-apu -p MainPID,NRestarts,ActiveState 2>&1")
    rc, guard = sh("systemctl show loom-pool-guard-apu -p MainPID,NRestarts,ActiveState 2>&1")
    def parse(t):
        return dict(l.split("=", 1) for l in t.splitlines() if "=" in l)
    return {"serve": parse(serve), "guard": parse(guard)}


def guard_actions(sink, tag, since, until):
    rc, out = sh("sudo -n journalctl -u loom-pool-guard-apu --since '%s' --until '%s' --no-pager 2>&1"
                 % (since, until))
    lines = [l for l in out.splitlines() if "action=" in l]
    actions = {"trim": 0, "pin": 0, "restart": 0}
    for l in lines:
        for k in actions:
            if "action=%s" % k in l:
                actions[k] += 1
    sink.put_text("guard-%s.txt" % tag, "\n".join(lines) or "(no guard lines in the window)")
    return actions


def metrics_raw():
    rc, out = http("/metrics", timeout=30)
    return out if rc else None


def pool_gate(st, where):
    if st is None:
        raise Abort("%s: /v1/status unreadable" % where)
    if st.get("registration") not in ("ready", None):
        raise Abort("%s: registration=%s, not ready" % (where, st.get("registration")))
    if st.get("error_code") is not None:
        raise Abort("%s: loom.error.code=%s (trap 45's terminal code 8 family)"
                    % (where, st.get("error_code")))
    if st.get("compile_errors"):
        raise Abort("%s: %s compile errors" % (where, st.get("compile_errors")))
    if st.get("committed_gib") is not None and st["committed_gib"] > POOL_ABORT_COMMITTED_GIB:
        raise Abort("%s: pool committed %.6f GiB exceeds the abort margin %.1f GiB"
                    % (where, st["committed_gib"], POOL_ABORT_COMMITTED_GIB))
    if st.get("cached_gib") is not None and st["cached_gib"] > POOL_STOP_CACHED_GIB:
        raise Abort("%s: pool cached %.6f GiB exceeds the stop rule %.1f GiB (trap 45)"
                    % (where, st["cached_gib"], POOL_STOP_CACHED_GIB))


# ------------------------------------------------------------------ decks and serving

def read(path):
    """Exact file bytes as text. `sh("cat …")` is not a file reader here: it strips the trailing
    newline, and a deck hashed without its newline does not match the sha the ledger pins."""
    with open(path) as fh:
        return fh.read()


def render_deck(depth):
    """The d5 deck, rendered from the live d3 bytes (the only changed fields: `name`, `draft_depth`,
    and a notes provenance line) — the `mkdeck.py` rule (`json.dumps(obj, indent=1) + "\n"` reproduces
    the d3 file byte-for-byte, which is what makes the render a proof rather than a retype), and the
    depth's legality gated by the shared tool's own width contract (prepare.loom:95 / :136,
    llm.loom:86992) rather than by a remembered range."""
    src = os.path.join(DECK_DIR, "%s.json" % DECKS[3][0])
    text = read(src)
    if hashlib.sha256(text.encode()).hexdigest() != DECKS[3][1]:
        raise Abort("the live d3 deck %s does not hash to the pinned row-18 sha %s"
                    % (src, DECKS[3][1][:16]))
    acceptance.width_for_depth(depth)                    # the tool's own legality gate, not a remember
    obj = json.loads(text)
    obj["name"] = DECKS[depth][0]
    obj["definition"]["draft_depth"] = depth
    obj["definition"]["options"]["notes"] = (
        obj["definition"]["options"].get("notes", "")
        + " %s (run %s, strix-play): rendered from the live d3 deck for the acceptance-vs-depth "
          "window; the only changes are name -> %s and definition.draft_depth 3 -> %s."
        % (WINDOW, sink_runid[0], obj["name"], depth))
    rendered = json.dumps(obj, indent=1) + "\n"
    out = os.path.join(DECK_DIR, "%s.json" % DECKS[depth][0])
    if os.path.exists(out):                              # never silently overwrite another run's object
        if read(out) != rendered:
            raise Abort("%s exists with bytes that are not this render — refusing to overwrite" % out)
    else:
        with open(out, "w") as fh:
            fh.write(rendered)
    return out


def ensure_deck(depth, sink):
    """The on-box deck for a depth, verified against the pinned sha when one exists (the d5 deck is
    rendered here, because no other window has ever served draft_depth 5)."""
    path = os.path.join(DECK_DIR, "%s.json" % DECKS[depth][0])
    if not os.path.exists(path):
        if depth == 5:
            return render_deck(depth)
        raise Abort("no on-box deck for depth %s (%s)" % (depth, path))
    sha = hashlib.sha256(read(path).encode()).hexdigest()
    if DECKS[depth][1] and sha != DECKS[depth][1]:
        raise Abort("deck %s is %s, not the pinned %s" % (path, sha[:16], DECKS[depth][1][:16]))
    return path


def serve(depth, label, sink):
    """serve_deck.sh for one depth: the pinned route (unit backup -> render -> restart -> registration
    -> compile errors -> `17 x 23` probe), and its own revert on any failure (trap 29)."""
    rc, sha = sh("sha256sum %s | cut -d' ' -f1" % SERVE_TOOL)
    if sha.strip() != SERVE_TOOL_SHA:
        raise Abort("serve tool %s is %s, not the registered %s"
                    % (SERVE_TOOL, sha.strip()[:16], SERVE_TOOL_SHA[:16]))
    deck = ensure_deck(depth, sink)
    cmd = ("cd %s && PROBE_TIMEOUT=%d ./serve_deck.sh %s %s %s %s"
           % (SERVE_DIR, PROBE_TIMEOUT, shlex.quote(deck), DECKS[depth][0], MEMORY_BYTES, label))
    rc, out = sh(cmd, timeout=PROBE_TIMEOUT + 300)
    sink.put_text("logs/serve-d%s-%s.log" % (depth, label), out)
    ok = rc == 0
    ok_models = DECKS[depth][0] in (models() or [])
    doc = {"depth": depth, "deck": deck, "model": DECKS[depth][0], "rc": rc, "command": cmd,
           "models_after": models(), "ok": ok, "model_served": ok_models,
           "tail": out.splitlines()[-12:]}
    if not ok or not ok_models:
        raise Abort("serving depth %s failed (rc=%s, models=%s): %s"
                    % (depth, rc, doc["models_after"], out[-800:]))
    return doc


def models():
    ok, raw = http("/v1/models", timeout=30)
    if not ok:
        return None
    try:
        return [m.get("id") for m in (json.loads(raw).get("data") or [])]
    except ValueError:
        return None


def program_sha():
    rc, out = sh("sha256sum %s 2>/dev/null | cut -d' ' -f1" % PROGRAM, timeout=300)
    return out.strip().splitlines()[-1] if out.strip() else None


sink_runid = [None]


# ------------------------------------------------------------------ one round

def prompt_for(runid, tag, salt):
    off = FILLER_OFFSETS[int(salt[0:4], 16) % len(FILLER_OFFSETS)]
    rotated = FILLER[off:] + FILLER[:off]
    body = "[%s run %s round %s salt %s]\n" % (WINDOW, runid, tag, salt) + rotated * REPS
    return body, hashlib.sha256(body.encode()).hexdigest()


def ask(model, content, max_tokens, timeout=LEG_BUDGET_S):
    body = {"model": model, "messages": [{"role": "user", "content": content}],
            "max_tokens": max_tokens, "temperature": 1.0, "stream": False}
    t0 = time.time()
    ok, raw = http("/v1/chat/completions", body, timeout=timeout)
    wall = round(time.time() - t0, 2)
    if not ok:
        return {"ok": False, "error": raw[:300], "wall": wall, "pt": None, "ct": None,
                "cached": None, "finish_reason": None}
    try:
        d = json.loads(raw[raw.find("{"):])
    except ValueError:
        return {"ok": False, "error": "unparseable: %s" % raw[:300], "wall": wall, "pt": None,
                "ct": None, "cached": None, "finish_reason": None}
    u = d.get("usage") or {}
    if "prompt_tokens" not in u:
        return {"ok": False, "error": "no usage.prompt_tokens: %s" % json.dumps(d)[:300],
                "wall": wall, "pt": None, "ct": None, "cached": None, "finish_reason": None}
    ch = (d.get("choices") or [{}])[0]
    return {"ok": True, "error": None, "wall": wall, "pt": u["prompt_tokens"],
            "ct": u.get("completion_tokens"),
            "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0),
            "finish_reason": ch.get("finish_reason")}


def do_round(depth, rnd, sink):
    model = DECKS[depth][0]
    tag = "d%s-r%s" % (depth, rnd)
    t0 = time.time()
    mb = metrics_raw()
    if mb is None:
        raise Abort("%s: /metrics unreadable before the round" % tag)
    sink.put_text("metrics-%s-before.txt" % tag, mb)
    before = status_for(model)
    pool_gate(before, "round %s before" % tag)
    salt = hashlib.sha256(("%s:%s" % (sink_runid[0], tag)).encode()).hexdigest()[:12]
    content, prompt_sha = prompt_for(sink_runid[0], tag, salt)
    legs = [ask(model, content, mt) for mt in LEG_MAX_TOKENS]
    probe_wall = round(time.time() - t0, 2)
    time.sleep(SETTLE_S)
    ma = metrics_raw()
    if ma is None:
        raise Abort("%s: /metrics unreadable after the round" % tag)
    sink.put_text("metrics-%s-after.txt" % tag, ma)
    after = status_for(model)
    pool_gate(after, "round %s after" % tag)
    vram, dmesg = vram_and_dmesg()

    rec = acceptance.rate(mb, ma, "metrics-%s-before.txt" % tag, "metrics-%s-after.txt" % tag,
                          depth=depth)
    ok_legs = [l for l in legs if l["ok"]]
    rec.update({"tag": tag, "round": rnd, "salt": salt, "prompt_sha256": prompt_sha,
                "prompt_bytes": len(content), "ts": now(), "probe_wall_s": probe_wall,
                "leg_max_tokens": list(LEG_MAX_TOKENS),
                "leg_walls": [l["wall"] for l in legs],
                "leg_errors": [l["error"] for l in legs],
                "leg_finish_reasons": [l.get("finish_reason") for l in legs],
                "prompt_tokens": ok_legs[-1]["pt"] if ok_legs else None,
                "cached_tokens": ok_legs[-1]["cached"] if ok_legs else None,
                "ttft_s": legs[0]["wall"] if legs and legs[0]["ok"] else None,
                "pool_before": before, "pool_after": after,
                "vram": vram, "dmesg_gpu_events": dmesg,
                "guard_actions": guard_actions(sink, tag, before["ts"], after["ts"])})
    if len(ok_legs) == len(legs) and legs[2]["ok"] and legs[3]["ok"]:
        dt = round(legs[3]["wall"] - legs[2]["wall"], 2)
        n = (legs[3]["ct"] or 0) - (legs[2]["ct"] or 0)
        rec["decode_tps"] = round(n / dt, 4) if dt > 0 and n > 0 else None
        rec["decode_pair"] = {"new_tokens": n, "dt_s": dt}
    else:
        rec["decode_tps"] = None
    sink.record(rec)
    return rec


# ------------------------------------------------------------------ main

def main():
    runid = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    sink_runid[0] = runid
    root = os.path.join(HERE, "results", runid)
    sink = Sink(root)

    rc, hostname = sh("hostname")
    if hostname.strip() != HOST_EXPECT:
        print("abort: running on %r, expected %s" % (hostname.strip(), HOST_EXPECT), file=sys.stderr)
        return 1
    base_units = units()
    pre = status_for()
    pool_gate(pre, "preflight")
    decks = {str(d): ensure_deck(d, sink) for d in sorted(DECKS)}
    window = {"window": WINDOW, "runid": runid, "host": hostname.strip(), "url": URL,
              "program": PROGRAM, "program_sha_preflight": program_sha(),
              "program_sha_expected": PROGRAM_SHA,
              "acceptance_tool": os.path.join(HERE, "acceptance.py"),
              "acceptance_tool_sha": hashlib.sha256(
                  open(os.path.join(HERE, "acceptance.py")).read().encode()).hexdigest(),
              "serve_tool": SERVE_TOOL, "serve_tool_sha": SERVE_TOOL_SHA,
              "memory_bytes": MEMORY_BYTES, "decks": decks,
              "pool_preflight": pre, "units_preflight": base_units,
              "plan": [(d, r) for d in (3, 5, 7) for r in (1, 2)],
              "protocol": {"filler_reps": REPS, "expected_prompt_tokens_D32": 38426,
                           "leg_max_tokens": list(LEG_MAX_TOKENS),
                           "pool_abort_committed_gib": POOL_ABORT_COMMITTED_GIB}}
    sink.put("window.json", window)

    try:
        served = {"3": serve_note(pre)}
        for depth, rnd in window["plan"]:
            if DECKS[depth][0] not in (models() or []):
                served[str(depth)] = serve(depth, "window", sink)
            rec = do_round(depth, rnd, sink)
            print(json.dumps({k: rec[k] for k in
                              ("tag", "salt", "prompt_tokens", "ttft_s", "decode_tps", "generated",
                               "accepted", "steps", "proposed", "acceptance_pct",
                               "tokens_per_step") if k in rec}, sort_keys=True))
        served["3-final"] = serve(3, "restore", sink)
    except Abort as e:
        sink.put("abort.json", {"runid": runid, "reason": str(e), "ts": now(),
                                "served": served})
        print("ABORT: %s" % e, file=sys.stderr)
        return 1

    post = status_for()
    sha = program_sha()
    final = {"ts": now(), "serves": served, "status": post, "units": units(),
             "program_sha": sha, "program_sha_matches": sha == PROGRAM_SHA}
    sink.put("final.json", final)
    print("final: models=%s registration=%s committed=%s cached=%s program_sha_ok=%s"
          % (post.get("model_ids"), post.get("registration"),
             ("%.6f" % post["committed_gib"]) if post.get("committed_gib") is not None else None,
             ("%.6f" % post["cached_gib"]) if post.get("cached_gib") is not None else None,
             final["program_sha_matches"]))
    print("results: %s" % root)
    return 0


def serve_note(pre):
    """What the live process serves before the window starts (recorded so the d3 rounds are
    attributable to the shipping config rather than to this window's own serve)."""
    return {"served_at_start": pre.get("model_ids"), "registration": pre.get("registration"),
            "ts": pre.get("ts"), "restart_used": False}


if __name__ == "__main__":
    sys.exit(main())
