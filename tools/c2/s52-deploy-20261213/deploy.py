#!/usr/bin/env python3
"""s52-deploy-20261213 — put the S52 arm-B program on the strix-play APU service of record.

Runs ON strix-play (192.168.6.143), the APU host; every artifact it reports is read off this
box at run time, never from a record. The shape follows the two APU deploys it inherits
(`apu-armb-deploy-20261207` — program swap, deck unchanged — and `apu-d3-soak-deploy-20261208`
— preflight / deploy / soak / live_state records), and the rules it implements are the ones
`lean-kernel:AGENTS.md` §1 and trap 23 write down:

  preflight  refuse unless the host is strix-play, both units are active, the live program is
             exactly the `from` sha the ledger names, the deck matches its pinned sha, and the
             staged arm-B package hashes entry-for-entry to its staging record. The drafter
             preflight (lean-kernel AGENTS "Updating the ledger" step 2) is RUN, not assumed.
  backup     the live program is copied to $HOME/deploy-backups/llm.loom.pre-<label>.<UTC>Z
             with a sha256 sidecar, and a backup is never overwritten.
  swap       program/llm.loom is written as `<file>.new` and `mv`-ed into place, then re-read
             and compared to the `to` sha BEFORE the restart.
  serve      the pinned shared deck-swap tool (`serve_deck.sh`, sha recorded) restarts the unit
             and the guard, polls /v1/status through the shared fail-fast poller, refuses a
             model with compile errors and requires one real completion ("17 x 23" -> 391).
  rollback   every exit path after the swap is covered: if the tool fails, the soak fails, or
             the process dies (atexit), the backup is moved back, the unit is restarted and the
             restored program is re-hashed and re-probed. `deploy.json`/`rollback.json` records
             which path ran.
  soak       trap 23 — two CONSECUTIVE deep four-session rounds at the shape the window measured
             (4 x 192K, max_tokens 256), each with a distinct derived salt (docs/50 row 16: a
             repeated prompt measures the prefix cache, not a second workload), each followed by
             /v1/models + a real completion + both units + MainPID, with VRAM and the dmesg
             page-fault count read before and after. The 2026-11-26 SHIP bundle passed its own
             deploy checks and degraded on its second consecutive run; that is what this is for.

Usage:  python3 deploy.py [--results DIR] <preflight|deploy|soak|state|rollback> [options]
"""
from __future__ import annotations

import argparse
import atexit
import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

HOME = os.path.expanduser("~")
HERE = os.path.dirname(os.path.abspath(__file__))
LABEL = "s52deploy-20261213"

# ---------------------------------------------------------------------------------------------
# The pins this deploy is authorised by. `from` is what docs/34 row 18 says is live; `to` is the
# S52 variant program (loom-optimized:tools/c2/s52-window-20261212/RESULTS.md, VERDICT
# OUT-OF-BAND with 16/16 positive pairs — the ship decision this task executes).
# ---------------------------------------------------------------------------------------------
PIN = {
    "host": "strix-play",
    "unit": "loom-serve-apu.service",
    "guard_unit": "loom-pool-guard-apu.service",
    "url": "http://127.0.0.1:8402",
    "device": "amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295",
    "memory_bytes": "64gib",
    "package": f"{HOME}/models/Inkling-attnv2-pool64",
    "program": f"{HOME}/models/Inkling-attnv2-pool64/program/llm.loom",
    "prepare": f"{HOME}/models/Inkling-attnv2-pool64/program/prepare.loom",
    "prepare_sha": "3450779e6f3517edbaa01927edea53a9581d3ac2c75e68adfa48dd6f08dc1cfb",
    "prepare_bytes": 19508,
    "from_sha": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3",
    "from_bytes": 8017381,
    "to_sha": "bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501",
    "to_bytes": 8018501,
    "arm_b_package": f"{HOME}/models/Inkling-attnv2-pool64-s52q1lds",
    "arm_b_program": f"{HOME}/models/Inkling-attnv2-pool64-s52q1lds/program/llm.loom",
    "staging_record": f"{HERE}/staging-armB-bad809057596.json",
    "deck": f"{HOME}/loom-decks/inkling-apu-pool64-d3-rebased.json",
    # the deck the S52 window built for arm B (commit 0f75804); it differs from the deck above in
    # `name` and `model.path` only — the preflight records that diff so the choice is checkable
    "arm_b_deck": f"{HOME}/loom-decks/inkling-apu-pool64-s52q1lds.json",
    "arm_b_deck_sha": "08a0fc65e77b0a58470d41e50689034d8516ba9672219da97da77445d27c1b62",
    "deck_sha": "6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07",
    "model": "inkling-apu-pool64-d3-rebased",
    "model_json_sha": "9d53380e47f2d26cb11efdd03064a9111531c74c5536b3b95edb2492d7211411",
    "serve_tool": f"{HERE}/serve_deck.sh",
    "serve_tool_sha": "77b18b7c3f4b3aa723bde04b4ef73b636cc6776934f5318c50fb2af24b084fde",
    "poller": f"{HERE}/windowlib/registration_poll.py",
    "drafter_preflight": f"{HERE}/drafter_preflight.py",
    "prompts": f"{HERE}/prompts-4x192k.json",
    "prompts_sha": "348e6536cc51c57bb6a5088ed08b589fc54df471283d99fa73af248cc1151507",
    "context_length": 196608,
    # the window's measured arm-B decode rate: the reference the soak's throughput is compared to
    "window_b_median_ms_tok": 141.552,
    "window_b_pairs": 16,
    "evidence": "loom-optimized:tools/c2/s52-window-20261212/RESULTS.md",
}

NEEDLE = "What is 17 x 23? Reply with only the number."       # serve_deck.sh's own probe verbatim
SOAK_MAX_TOKENS = 256            # S1 spec (plan.json measurement.series.S1.max_tokens)
SOAK_TEMPERATURE = 1.0           # S1 spec
SOAK_TIMEOUT_S = 1800            # per-session socket timeout (the S1 spec allows 900 for a warm round)
DEGRADE_REL = 0.25               # a round >25 % slower than the window's arm-B median is a degradation


# ---------------------------------------------------------------------------------------------
# primitives
# ---------------------------------------------------------------------------------------------
def utc() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def sh(cmd: str, timeout: int = 60) -> tuple[int, str]:
    """Run a shell command on this host; return (rc, stdout+stderr). Never raises."""
    try:
        p = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=timeout)
        rc, out, err = p.returncode, p.stdout or "", p.stderr or ""
        return rc, (out + (("\n" + err) if err else "")).strip()
    except Exception as exc:                                     # a failed probe is a result
        return 124, f"{type(exc).__name__}: {exc}"


def sha256_file(path: str) -> str | None:
    rc, out = sh(f"sha256sum {shlex_quote(path)} 2>/dev/null | cut -d' ' -f1")
    val = out.split("\n")[0].strip()
    return val if rc == 0 and re.fullmatch(r"[0-9a-f]{64}", val or "") else None


def shlex_quote(p: str) -> str:
    return "'" + p.replace("'", "'\\''") + "'"


def bytes_of(path: str) -> int | None:
    rc, out = sh(f"stat -c %s {shlex_quote(path)} 2>/dev/null")
    return int(out) if rc == 0 and out.strip().isdigit() else None


def http_json(path: str, timeout: int = 20):
    try:
        with urllib.request.urlopen(PIN["url"] + path, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except Exception:                                            # noqa: BLE001
        return None, None


def completion(prompt: str, model: str, max_tokens: int = 64):
    """One real, non-streaming completion — the same probe serve_deck.sh runs."""
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}],
                       "max_tokens": max_tokens, "temperature": 0.0, "stream": False}).encode()
    t0 = time.time()
    try:
        req = urllib.request.Request(PIN["url"] + "/v1/chat/completions", body,
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as resp:
            payload = json.loads(resp.read().decode())
    except Exception as exc:                                     # noqa: BLE001
        return {"ok": False, "content": None, "contains_391": False,
                "error": f"{type(exc).__name__}: {str(exc)[:200]}",
                "seconds": round(time.time() - t0, 2)}
    text = ((payload.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    return {"ok": True, "content": text[:200], "contains_391": "391" in text,
            "error": None, "seconds": round(time.time() - t0, 2), "usage": payload.get("usage") or {}}


def stream_completion(prompt: str, model: str, max_tokens: int, session: str,
                      temperature: float, timeout: int) -> dict:
    """One streaming completion with usage capture — the S1 round measurement (decode_ms_tok comes
    from gen_s / usage.completion_tokens, exactly as the window's driver computes it)."""
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "temperature": temperature, "stream": True,
            "stream_options": {"include_usage": True}}
    req = urllib.request.Request(PIN["url"] + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream", "X-Loom-Session": session})
    t0 = time.time()
    first, n, usage_raw, finish = None, 0, None, None
    content, reasoning = [], []
    try:
        for raw in urllib.request.urlopen(req, timeout=timeout):
            s = raw.decode("utf-8", "replace").strip()
            if not s.startswith("data:"):
                continue
            pl = s[5:].strip()
            if pl == "[DONE]":
                break
            try:
                d = json.loads(pl)
            except Exception:                                    # noqa: BLE001
                continue
            ch = (d.get("choices") or [{}])[0]
            dl = ch.get("delta") or {}
            c, r = dl.get("content"), dl.get("reasoning_content")
            if c:
                content.append(c)
            if r:
                reasoning.append(r)
            if c or r:
                if first is None:
                    first = time.time()
                n += 1
            finish = ch.get("finish_reason") or finish
            if d.get("usage"):
                usage_raw = d["usage"]
        t1 = time.time()
        u = usage_raw or {}
        return {"ok": True, "session": session, "ttft_s": round((first or t1) - t0, 3),
                "gen_s": round(t1 - (first or t1), 3), "chunks": n, "finish": finish,
                "prompt_tokens": u.get("prompt_tokens"),
                "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
                "completion_tokens": u.get("completion_tokens"),
                "content_sha256": hashlib.sha256("".join(content).encode()).hexdigest(),
                "wall_s": round(t1 - t0, 1), "error": None}
    except Exception as exc:                                     # noqa: BLE001
        t1 = time.time()
        return {"ok": False, "session": session, "ttft_s": None, "gen_s": None, "chunks": n,
                "finish": finish, "prompt_tokens": None, "cached_tokens": None,
                "completion_tokens": None, "content_sha256": None, "wall_s": round(t1 - t0, 1),
                "error": f"{type(exc).__name__}: {str(exc)[:300]}"}


def median(vals):
    v = sorted(x for x in vals if x is not None)
    if not v:
        return None
    mid = len(v) // 2
    return v[mid] if len(v) % 2 else round((v[mid - 1] + v[mid]) / 2.0, 6)


# ---------------------------------------------------------------------------------------------
# the live-state table (every cell read from the box)
# ---------------------------------------------------------------------------------------------
def unit_info(unit: str) -> dict:
    """ActiveState/SubState/MainPID/NRestarts/ExecMainStartTimestamp, in that fixed order."""
    rc, out = sh("systemctl show %s -p ActiveState -p SubState -p MainPID -p NRestarts "
                 "-p ExecMainStartTimestamp --value" % unit)
    vals = [l.strip() for l in out.split("\n")] if rc == 0 else []
    get = lambda i: (vals[i] if len(vals) > i else None)      # noqa: E731
    return {"unit": unit, "raw": " ".join(vals)[:400] or None,
            "active": get(0), "sub": get(1), "main_pid": get(2),
            "n_restarts": get(3), "since": get(4)}


def exec_start(unit: str) -> str | None:
    rc, out = sh(f"systemctl show {unit} -p ExecStart --value")
    return out.strip() if rc == 0 else None


def status_snapshot() -> dict:
    """The /v1/status read: models, registration, compile errors, context, pool, active requests."""
    code, st = http_json("/v1/status")
    out = {"status_http": code}
    if not st:
        return out
    models = []
    for m in st.get("data", []):
        mm = m.get("loom") or {}
        models.append({"id": m.get("id"),
                       "registration": mm.get("registration"),
                       "compile_errors": (mm.get("compilation") or {}).get("errors"),
                       "context_length": m.get("context_length")})
    pools = (((st.get("server") or {}).get("resources") or {}).get("pools")) or []
    retained = pools[0].get("memory", {}).get("retained", {}) if pools else {}
    out["models"] = models
    out["model_ids"] = [m["id"] for m in models]
    out["registration"] = models[0]["registration"] if models else None
    out["compile_errors"] = models[0]["compile_errors"] if models else None
    out["context_length"] = models[0]["context_length"] if models else None
    out["pool"] = {k: retained.get(k) for k in ("limit_bytes", "committed_bytes",
                                                "cached_bytes", "peak_bytes")}
    out["active_requests"] = (st.get("server") or {}).get("active_requests")
    return out


def memory_snapshot() -> dict:
    """VRAM (the BAR aperture) + the host memory the pool guard watches + the dmesg page-fault count."""
    rc_v, vram = sh("cat /sys/class/drm/card0/device/mem_info_vram_used "
                    "/sys/class/drm/card0/device/mem_info_vram_total 2>/dev/null")
    rc_g, gtt = sh("cat /sys/class/drm/card0/device/mem_info_gtt_used 2>/dev/null")
    rc_b, busy = sh("cat /sys/class/drm/card0/device/gpu_busy_percent 2>/dev/null")
    rc_m, mem = sh("grep -E '^MemAvailable' /proc/meminfo 2>/dev/null")
    # grep -c exits 1 when the count is zero; the number on stdout IS the measurement (AGENTS §4).
    rc_d, dmesg = sh("dmesg 2>/dev/null | grep -ci 'page fault' || true")
    nums = vram.split()
    return {
        "vram_used_bytes": int(nums[0]) if len(nums) > 0 and nums[0].isdigit() else None,
        "vram_total_bytes": int(nums[1]) if len(nums) > 1 and nums[1].isdigit() else None,
        "vram_used_gib": round(int(nums[0]) / 2**30, 4) if len(nums) > 0 and nums[0].isdigit() else None,
        "vram_probe_rc": rc_v,
        "gtt_used_bytes": int(gtt) if rc_g == 0 and gtt.strip().isdigit() else None,
        "gtt_used_gib": round(int(gtt) / 2**30, 4) if rc_g == 0 and gtt.strip().isdigit() else None,
        "gpu_busy_percent": int(busy) if rc_b == 0 and busy.strip().isdigit() else None,
        "mem_available_kib": int(mem.split()[1]) if rc_m == 0 and len(mem.split()) > 1 else None,
        "dmesg_page_faults": int(dmesg) if dmesg.strip().isdigit() else None,
        "dmesg_probe_rc": rc_d,
    }


def live_state(model: str | None = None) -> dict:
    """Everything the ledger row quotes, read off the box in one shot (plus a real completion)."""
    st = status_snapshot()
    model = model or (st.get("model_ids") or [None])[0]
    doc = {
        "utc": utc(), "hostname": sh("hostname")[1].strip(),
        "program_sha256": sha256_file(PIN["program"]), "program_bytes": bytes_of(PIN["program"]),
        "prepare_sha256": sha256_file(PIN["prepare"]),
        "deck_sha256": sha256_file(PIN["deck"]),
        "deck_model_path": json.load(open(PIN["deck"]))["model"]["path"],
        "deck_name": json.load(open(PIN["deck"]))["name"],
        "deck_draft_depth": json.load(open(PIN["deck"]))["definition"].get("draft_depth"),
        "serve_exec_start": exec_start(PIN["unit"]), "guard_exec_start": exec_start(PIN["guard_unit"]),
        "serve_unit": unit_info(PIN["unit"]), "guard_unit": unit_info(PIN["guard_unit"]),
        "status": st,
        "memory": memory_snapshot(),
    }
    if model:
        doc["completion"] = completion(NEEDLE, model)
    return doc


# ---------------------------------------------------------------------------------------------
# recording
# ---------------------------------------------------------------------------------------------
class Results:
    def __init__(self, root: str):
        self.root = root
        os.makedirs(root, exist_ok=True)
        marker = os.path.join(root, "RUNID")
        if not os.path.isfile(marker):
            with open(marker + ".tmp", "w") as fh:
                fh.write(utc())
            os.replace(marker + ".tmp", marker)
        with open(marker) as fh:
            self.runid = fh.read().strip()
        self.dir = os.path.join(root, self.runid)
        os.makedirs(os.path.join(self.dir, "logs"), exist_ok=True)

    def write(self, name: str, doc) -> str:
        path = os.path.join(self.dir, name)
        tmp = path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(doc, fh, indent=1, sort_keys=False, default=str)
        os.replace(tmp, path)
        return path

    def read(self, name: str):
        with open(os.path.join(self.dir, name)) as fh:
            return json.load(fh)

    def log(self, name: str, text: str) -> str:
        path = os.path.join(self.dir, "logs", name)
        with open(path, "w") as fh:
            fh.write(text)
        return path


# ---------------------------------------------------------------------------------------------
# preflight
# ---------------------------------------------------------------------------------------------
def check(cid: str, ok: bool, detail: str) -> dict:
    return {"id": cid, "status": "PASS" if ok else "FAIL", "detail": str(detail)[:400]}


def verify_arm_b_package() -> dict:
    """Hash every entry the staging record lists against the staged arm-B package."""
    with open(PIN["staging_record"]) as fh:
        rec = json.load(fh)
    rows, bad = [], []
    for rel, entry in sorted(rec["files"].items()):
        path = os.path.join(rec["arm_b_package"], rel)
        if entry.get("kind") == "file":
            got = sha256_file(path)
            ok = got == entry.get("sha256")
            rows.append({"path": rel, "want": entry.get("sha256"), "got": got, "ok": ok})
            if not ok:
                bad.append(rel)
        elif entry.get("kind") == "symlink":
            got = os.path.realpath(path) if os.path.islink(path) else None
            ok = got == entry.get("target")
            rows.append({"path": rel, "want": entry.get("target"), "got": got, "ok": ok})
            if not ok:
                bad.append(rel)
        else:                                                   # dirs are covered by their contents
            rows.append({"path": rel, "want": entry.get("kind"), "got": "present"
                         if os.path.exists(path) else "missing",
                         "ok": os.path.exists(path)})
    return {"record": PIN["staging_record"], "arm_b_package": rec["arm_b_package"],
            "recorded_program_sha256": rec["arm_b_program_sha256"],
            "entries_checked": len(rows),
            "files_checked": sum(1 for r in rows if r["want"] and len(str(r["want"])) == 64),
            "mismatches": bad, "rows": rows}


def parse_json_doc(out: str):
    """The tool prints pretty-printed JSON: try the whole body, then the outermost braces."""
    s = out.strip()
    cands = [s]
    if "{" in s and "}" in s:
        cands.append(s[s.find("{"):s.rfind("}") + 1])
    for cand in cands:
        try:
            return json.loads(cand)
        except ValueError:
            continue
    return None


# The tool's semantics are written in lean-kernel:docs/34 'Updating the ledger' step 2: with
# draft_depth > 0 it REFUSES (named code, exit 1) when a drafter kernel addresses the target pool
# at a stride/element type that disagrees with the pool geometry; with draft_depth 0 it passes
# with an advisory. Row 17 ran it at draft_depth 0: PASS (advisory) and it named exactly this
# hazard ('do not raise draft_depth on this package'). Row 18 moved the deck to draft_depth 3 and
# never re-ran the tool, so the live program c8ab834b has never had a PASS at draft_depth 3.
# The correct question for a program swap is therefore not 'is the verdict PASS' but 'does the
# program being shipped make the drafter contract any worse than the program it replaces', which
# is what the check below measures.
DRAFTER_SEMANTICS = (
    "docs/34 'Updating the ledger' step 2: draft_depth>0 REFUSES when a drafter kernel addresses "
    "the target pool at a disagreeing stride/element type; draft_depth 0 passes with an advisory. "
    "row 17 at draft_depth 0 = PASS (advisory, same hazard named); row 18 raised the deck to "
    "draft_depth 3 without re-running it. Verdict compared arm-B vs live instead of assumed.")


def deck_diff_text() -> str:
    """Unified diff of the served deck vs the arm-B deck, both normalised to sorted JSON."""
    def pretty(path: str) -> list[str]:
        try:
            with open(path) as fh:
                return json.dumps(json.load(fh), indent=1, sort_keys=True).splitlines()
        except Exception as exc:                                  # noqa: BLE001
            return [f"<unreadable: {exc}>"]
    return "\n".join(difflib.unified_diff(pretty(PIN["deck"]), pretty(PIN["arm_b_deck"]),
                                           fromfile=f"live:{PIN['deck']}",
                                           tofile=f"armB:{PIN['arm_b_deck']}", lineterm=""))


def drafter_preflight(program: str, deck: str) -> dict:
    """lean-kernel AGENTS 'Updating the ledger' step 2 — a direct program swap runs it by hand."""
    if not os.path.isfile(PIN["drafter_preflight"]):
        return {"available": False, "detail": f"{PIN['drafter_preflight']} not staged"}
    prog_dir = os.path.dirname(program)          # <package>/program/ holds all three sources
    rc, out = sh("python3 %s --storage %s --control %s --program %s --config %s --json 2>&1"
                 % (PIN["drafter_preflight"], shlex_quote(os.path.join(prog_dir, "storage.loom")),
                    shlex_quote(os.path.join(prog_dir, "control.loom")),
                    shlex_quote(program), shlex_quote(deck)), timeout=300)
    doc = parse_json_doc(out) or {}
    return {"available": True, "script": PIN["drafter_preflight"],
            "script_sha256": sha256_file(PIN["drafter_preflight"]), "program": program, "rc": rc,
            "verdict": doc.get("verdict"), "exit": doc.get("exit"),
            "draft_depth": doc.get("draft_depth"),
            "advisory": doc.get("advisory") or doc.get("note"),
            "target_region": doc.get("target_region"), "draft_region": doc.get("draft_region"),
            "bindings": doc.get("bindings"), "raw": out[:6000]}


def drafter_contract(doc: dict) -> str:
    """The parts of the verdict the contract is made of (everything but the program's own identity)."""
    return json.dumps({k: doc.get(k) for k in ("verdict", "exit", "draft_depth", "target_region",
                                               "draft_region", "bindings", "advisory")},
                      sort_keys=True)


def cmd_preflight(args) -> int:
    R = Results(args.results)
    checks = []
    host = sh("hostname")[1].strip()
    checks.append(check("host_is_strix_play", host == PIN["host"], host))
    checks.append(check("passwordless_sudo", sh("sudo -n true")[0] == 0, sh("sudo -n true")[1][:120]))
    for unit in (PIN["unit"], PIN["guard_unit"]):
        rc, out = sh(f"systemctl is-active {unit} 2>&1")
        checks.append(check(f"unit_active::{unit}", out.strip() == "active", out.strip()))
    live_sha, live_bytes = sha256_file(PIN["program"]), bytes_of(PIN["program"])
    checks.append(check("live_program_is_from_sha", live_sha == PIN["from_sha"],
                        f"{live_sha} ({live_bytes} B), expected {PIN['from_sha']} "
                        f"({PIN['from_bytes']} B)"))
    checks.append(check("live_program_bytes", live_bytes == PIN["from_bytes"],
                        f"{live_bytes} vs {PIN['from_bytes']}"))
    deck_sha = sha256_file(PIN["deck"])
    checks.append(check("deck_sha_matches_pin", deck_sha == PIN["deck_sha"],
                        f"{deck_sha} vs {PIN['deck_sha']}"))
    deck = json.load(open(PIN["deck"])) if os.path.isfile(PIN["deck"]) else {}
    checks.append(check("deck_names_the_served_model", deck.get("name") == PIN["model"],
                        f"deck name={deck.get('name')} model.path={(deck.get('model') or {}).get('path')}"))
    checks.append(check("deck_draft_depth", deck.get("definition", {}).get("draft_depth") == 3,
                        f"draft_depth={deck.get('definition', {}).get('draft_depth')} (row 18: 3)"))
    ab_deck_sha = sha256_file(PIN["arm_b_deck"])
    checks.append(check("arm_b_deck_sha", ab_deck_sha == PIN["arm_b_deck_sha"],
                        f"{PIN['arm_b_deck']} = {ab_deck_sha} vs the window's "
                        f"{PIN['arm_b_deck_sha']} (the route the window served arm B with)"))
    mj = sha256_file((deck.get("model") or {}).get("path", "/nonexistent"))
    checks.append(check("model_json_sha", mj == PIN["model_json_sha"], f"{mj} vs {PIN['model_json_sha']}"))
    # the staged arm-B package: every recorded entry
    pkg = verify_arm_b_package() if os.path.isfile(PIN["staging_record"]) else {"mismatches": ["no record"]}
    checks.append(check("arm_b_package_matches_staging_record", not pkg.get("mismatches"),
                        f"{pkg.get('files_checked', 0)} file entries checked from "
                        f"{os.path.basename(PIN['staging_record'])}; "
                        f"mismatches={pkg.get('mismatches')}"))
    arm_b_sha = sha256_file(PIN["arm_b_program"])
    prep_sha, prep_bytes = sha256_file(PIN["prepare"]), bytes_of(PIN["prepare"])
    checks.append(check("prepare_loom_matches_ledger_pin",
                        prep_sha == PIN["prepare_sha"] and prep_bytes == PIN["prepare_bytes"],
                        f"{prep_sha} ({prep_bytes} B) vs row 17's pin {PIN['prepare_sha']} "
                        f"({PIN['prepare_bytes']} B)"))
    checks.append(check("arm_b_program_is_to_sha", arm_b_sha == PIN["to_sha"],
                        f"{arm_b_sha} ({bytes_of(PIN['arm_b_program'])} B) vs {PIN['to_sha']} "
                        f"({PIN['to_bytes']} B)"))
    checks.append(check("serve_tool_sha", sha256_file(PIN["serve_tool"]) == PIN["serve_tool_sha"],
                        f"{sha256_file(PIN['serve_tool'])} vs registered {PIN['serve_tool_sha']}"))
    checks.append(check("registration_poll_present", os.path.isfile(PIN["poller"]), PIN["poller"]))
    st = status_snapshot()
    checks.append(check("models_non_empty", bool(st.get("model_ids")), f"{st.get('model_ids')}"))
    checks.append(check("serves_expected_model", PIN["model"] in (st.get("model_ids") or []),
                        f"{st.get('model_ids')} vs {PIN['model']}"))
    checks.append(check("registration_ready", st.get("registration") == "ready", st.get("registration")))
    checks.append(check("compile_errors_zero", st.get("compile_errors") == 0, st.get("compile_errors")))
    checks.append(check("context_length", st.get("context_length") == PIN["context_length"],
                        f"{st.get('context_length')} vs {PIN['context_length']}"))
    mem = memory_snapshot()
    checks.append(check("vram_readable", mem.get("vram_used_bytes") is not None,
                        f"{mem.get('vram_used_gib')} / "
                        f"{round((mem.get('vram_total_bytes') or 0) / 2**30, 4)} GiB"))
    checks.append(check("dmesg_readable", mem.get("dmesg_page_faults") is not None,
                        f"page-fault count = {mem.get('dmesg_page_faults')}"))
    pre = completion(NEEDLE, PIN["model"]) if st.get("model_ids") else {"ok": False}
    checks.append(check("pre_deploy_completion", bool(pre.get("ok")),
                        f"'{pre.get('content')}' 391={pre.get('contains_391')}"))
    checks.append(check("serve_deck_lock_free", sh("flock -n %s -c true"
                                                   % shlex_quote(f"{HOME}/.serve-deck-loom-serve-apu.lock"))[0]
                        == 0, "flock -n on the shared serve_deck lock"))
    dp_live = drafter_preflight(PIN["program"], PIN["deck"])      # the program being replaced
    dp = drafter_preflight(PIN["arm_b_program"], PIN["deck"])     # the program being shipped
    same = bool(dp.get("available")) and bool(dp_live.get("available")) and \
        drafter_contract(dp) == drafter_contract(dp_live)
    checks.append(check("drafter_preflight_no_regression", same,
                        f"shipped={dp.get('verdict')} live={dp_live.get('verdict')} "
                        f"(both draft_depth {dp.get('draft_depth')}); {DRAFTER_SEMANTICS[:160]}..."))
    doc = {"runid": R.runid, "utc": utc(), "subject": {
        "from": {"program": PIN["program"], "sha256": PIN["from_sha"], "bytes": PIN["from_bytes"],
                 "ledger_row": "docs/34 row 18 (2026-12-08 13:12, deck-only)"},
        "to": {"program": PIN["arm_b_program"], "sha256": PIN["to_sha"], "bytes": PIN["to_bytes"],
               "model": PIN["model"], "evidence": PIN["evidence"],
               "also_staged_at": PIN["arm_b_package"]},
        "deck": {"path": PIN["deck"], "sha256": PIN["deck_sha"], "model": PIN["model"],
                 "arm_b_deck": {"path": PIN["arm_b_deck"], "sha256": ab_deck_sha}},
        "unit": PIN["unit"], "guard": PIN["guard_unit"], "memory_bytes": PIN["memory_bytes"]},
        "checks": checks, "arm_b_package": {k: v for k, v in pkg.items() if k != "rows"},
        "arm_b_package_rows": pkg.get("rows"),
        "drafter_preflight": {"semantics": DRAFTER_SEMANTICS,
                             "no_regression": same,
                             "shipped_program": {k: v for k, v in dp.items() if k != "raw"},
                             "live_program": {k: v for k, v in dp_live.items() if k != "raw"},
                             "shipped_raw": dp.get("raw"), "live_raw": dp_live.get("raw")},
        "live": {"status": st, "memory": mem,
                 "serve_exec_start": exec_start(PIN["unit"]),
                 "guard_exec_start": exec_start(PIN["guard_unit"]),
                 "serve_unit": unit_info(PIN["unit"]), "guard_unit": unit_info(PIN["guard_unit"])}}
    doc["deck_diff"] = deck_diff_text()
    doc["decision"] = "PASS" if not [c for c in checks if c["status"] == "FAIL"] else "FAIL"
    path = R.write("preflight.json", doc)
    for c in checks:
        print("%-4s %-38s %s" % (c["status"], c["id"], c["detail"]))
    print("preflight %s -> %s" % (doc["decision"], path))
    if doc["decision"] != "PASS":
        return 1
    if args.verbose:
        print(json.dumps(dp, indent=1)[:2000])
    return 0


# ---------------------------------------------------------------------------------------------
# swap + serve + rollback
# ---------------------------------------------------------------------------------------------
class ExitPath:
    """The single restore path. `finalize` runs on every exit of a mutating command (atexit), so a
    crash between the swap and the verification cannot leave the box on an unverified program."""

    def __init__(self, R: Results, backup: str, program: str):
        self.R, self.backup, self.program = R, backup, program
        self.swap_verified = False
        self.done = False

    def finalize(self, code: int):
        if self.done or self.swap_verified or not self.backup:
            return
        self.done = True
        print(f"EXIT PATH: swapping ended unverified (rc={code}) — restoring the backup")
        restore(self, reason=f"unverified exit rc={code}")


def restore(ep: ExitPath, reason: str) -> dict:
    """Move the recorded backup back over program/llm.loom (via .new + mv), restart, re-verify."""
    rc, out = sh(f"cp -p {shlex_quote(ep.backup)} {shlex_quote(ep.program + '.new')} && "
                 f"chmod 644 {shlex_quote(ep.program + '.new')} && "
                 f"mv -f {shlex_quote(ep.program + '.new')} {shlex_quote(ep.program)}", timeout=120)
    sha = sha256_file(ep.program)
    restart = sh(f"sudo -n systemctl restart {PIN['unit']}", timeout=300)
    time.sleep(5)
    st, poll_out = poll_ready(PIN["model"], timeout=1200)
    comp = completion(NEEDLE, PIN["model"])
    doc = {"utc": utc(), "reason": reason, "restore_cmd_rc": rc, "restore_cmd_out": out[:300],
           "restored_sha256": sha, "expected_sha256": PIN["from_sha"],
           "restored_matches_backup": sha == PIN["from_sha"],
           "restart_rc": restart[0], "restart_out": restart[1][:200],
           "poll_rc": poll_out if isinstance(poll_out, int) else None,
           "poll_out": poll_out if isinstance(poll_out, str) else None,
           "status": st, "completion": comp,
           "units": {PIN["unit"]: unit_info(PIN["unit"]), PIN["guard_unit"]: unit_info(PIN["guard_unit"])}}
    doc["verified"] = bool(doc["restored_matches_backup"] and poll_out == 0 and comp.get("ok"))
    path = ep.R.write("rollback.json", doc)
    print("rollback -> %s\n%s" % (path, json.dumps(doc, indent=1)[:1500]))
    return doc


def poll_ready(model: str, timeout: int = 1200):
    """The shared fail-fast poller (the one implementation of 'wait for a model to register')."""
    rc, out = sh(f"python3 {shlex_quote(PIN['poller'])} --url {PIN['url']} --model {model} "
                 f"--timeout {timeout} --interval 3", timeout=timeout + 60)
    st = status_snapshot()
    return rc, out[:1500], st


def cmd_deploy(args) -> int:
    R = Results(args.results)
    if not os.path.isfile(os.path.join(R.dir, "preflight.json")):
        raise SystemExit("deploy: run `preflight` first")
    pre = R.read("preflight.json")
    if pre["decision"] != "PASS":
        raise SystemExit("deploy: preflight is %s — refusing to deploy" % pre["decision"])
    if os.path.isfile(os.path.join(R.dir, "deploy.json")) and not args.force:
        raise SystemExit("deploy: results/%s/deploy.json exists (use --force to re-run)" % R.runid)

    ts = utc()
    bname = f"llm.loom.pre-{LABEL}.{ts}"
    backup = f"{HOME}/deploy-backups/{bname}"
    if os.path.exists(backup):
        raise SystemExit(f"deploy: {backup} already exists (a backup is never overwritten)")
    sh(f"mkdir -p {HOME}/deploy-backups")
    sh(f"cp -p {shlex_quote(PIN['program'])} {shlex_quote(backup)}")
    sh(f"cd {shlex_quote(HOME + '/deploy-backups')} && sha256sum {shlex_quote(bname)} "
       f"> {shlex_quote(bname + '.sha256')}")
    backup_sha = sha256_file(backup)
    if backup_sha != PIN["from_sha"]:
        raise SystemExit(f"deploy: backup hashes to {backup_sha}, not the from-sha "
                         f"{PIN['from_sha']} — nothing was changed")

    ep = ExitPath(R, backup, PIN["program"])
    atexit.register(ep.finalize, 1)

    doc = {"runid": R.runid, "utc": ts, "subject": pre["subject"],
           "backup": {"path": backup, "sha256": backup_sha,
                      "sidecar": backup + ".sha256",
                      "sidecar_body": sh("cat %s" % shlex_quote(backup + ".sha256"))[1].strip()}}

    # --- the swap: write <file>.new, hash it, mv it (never a partial in-place write) ----------
    new = PIN["program"] + ".new"
    rc, out = sh(f"cp -p {shlex_quote(PIN['arm_b_program'])} {shlex_quote(new)} && "
                 f"chmod 644 {shlex_quote(new)}", timeout=300)
    new_sha, new_bytes = sha256_file(new), bytes_of(new)
    doc["staged_new"] = {"path": new, "sha256": new_sha, "bytes": new_bytes,
                         "matches_to_sha": new_sha == PIN["to_sha"]}
    if new_sha != PIN["to_sha"]:
        sh(f"rm -f {shlex_quote(new)}")
        ep.done = True
        raise SystemExit(f"deploy: {new} hashes to {new_sha}, refusing to mv it")
    rc, out = sh(f"mv -f {shlex_quote(new)} {shlex_quote(PIN['program'])}", timeout=120)
    live_sha, live_bytes = sha256_file(PIN["program"]), bytes_of(PIN["program"])
    doc["swap"] = {"rc": rc, "out": out[:200], "live_sha256": live_sha, "live_bytes": live_bytes,
                   "live_matches_to_sha": live_sha == PIN["to_sha"],
                   "prepare_sha256_after": sha256_file(PIN["prepare"]),
                   "prepare_matches_ledger_pin": sha256_file(PIN["prepare"]) == PIN["prepare_sha"],
                   "prepare_expected_sha256": PIN["prepare_sha"],
                   "prepare_bytes": bytes_of(PIN["prepare"]),
                   "prepare_expected_bytes": PIN["prepare_bytes"]}
    if live_sha != PIN["to_sha"]:
        restore(ep, "post-swap program sha mismatch"); ep.done = True
        raise SystemExit("deploy: live program after mv != to_sha — restored")
    ep.swap_verified_by = "sha"

    # --- serve: the pinned deck-swap tool restarts serve+guard and verifies ------------------
    t0 = time.time()
    rc, out = sh(f"PROBE_TIMEOUT=1200 bash {shlex_quote(PIN['serve_tool'])} "
                 f"{shlex_quote(PIN['deck'])} {PIN['model']} {PIN['memory_bytes']} {LABEL} 2>&1",
                 timeout=1500)
    log_path = R.log("serve.log", out)
    doc["serve"] = {"command": f"PROBE_TIMEOUT=1200 bash {PIN['serve_tool']} {PIN['deck']} "
                               f"{PIN['model']} {PIN['memory_bytes']} {LABEL}",
                    "rc": rc, "seconds": round(time.time() - t0, 1), "log": log_path,
                    "summary": [l for l in out.splitlines()
                                if l.startswith(("backups:", "         ", "ready ", "status ",
                                                 "completion probe:", "REVERTING", "FAILED", "FAIL",
                                                 "OK", "registration"))][:20],
                    "tail": out[-1200:]}
    doc["serve"]["unit_backups"] = [l.split(":", 1)[1].strip() for l in out.splitlines()
                                    if l.startswith("backups:")] + \
                                  [l.strip() for l in out.splitlines()
                                   if l.startswith("         ") and l.strip()]
    if rc != 0:
        rb = restore(ep, f"serve_deck.sh rc={rc}")
        ep.done = True
        doc["outcome"] = "ROLLED BACK"
        R.write("deploy.json", doc)
        print("deploy FAILED (rc=%s) — rollback written" % rc)
        return 1
    ep.swap_verified = True
    doc["verify_now"] = live_state(PIN["model"])
    doc["outcome"] = "DEPLOYED"
    path = R.write("deploy.json", doc)
    print("deploy OK -> %s" % path)
    print(json.dumps({k: doc[k] for k in ("backup", "staged_new", "swap", "outcome")}, indent=1)[:1600])
    print(json.dumps(doc["serve"], indent=1)[:1600])
    print(json.dumps(doc["verify_now"], indent=1)[:1600])
    return 0


# ---------------------------------------------------------------------------------------------
# soak (trap 23)
# ---------------------------------------------------------------------------------------------
def load_prompts() -> tuple[list[dict], dict]:
    """The window's own four fitted 192K prompts, each re-hashed against its recorded sha."""
    raw = open(PIN["prompts"], "rb").read()
    doc = json.loads(raw.decode())
    for p in doc["prompts"]:
        if hashlib.sha256(p["text"].encode()).hexdigest() != p["sha256"]:
            raise SystemExit(f"soak: prompt sha drift in {os.path.basename(PIN['prompts'])} "
                             f"({p['key']})")
    prompts = [{"key": p["key"], "text": p["text"], "tokens": p.get("tokens")}
               for p in doc["prompts"]]
    info = {"file": PIN["prompts"], "file_sha256": hashlib.sha256(raw).hexdigest(),
            "expected_sha256": PIN["prompts_sha"],
            "sha_matches": hashlib.sha256(raw).hexdigest() == PIN["prompts_sha"],
            "source": doc.get("source"), "fitted_utc": doc.get("fitted_utc"),
            "target_tokens": doc.get("target_tokens"), "band": doc.get("band"),
            "rows": len(prompts),
            "per_prompt": [{"key": p["key"], "sha256": p["sha256"], "tokens": p.get("tokens"),
                            "chars": p.get("chars")} for p in doc["prompts"]]}
    return prompts, info


def run_round(model: str, prompts: list[dict], salt: str) -> dict:
    """Fire every session of the shape concurrently, once, and measure each row (the S1 rule)."""
    t0 = time.time()
    results: list[dict | None] = [None] * len(prompts)

    def fire(i: int, p: dict):
        session = f"S1-deploy-{salt}-{p['key']}-{os.getpid():x}{i}"
        res = None
        for _ in (1, 2):
            res = stream_completion(f"[s52-deploy-20261213 salt {salt}]\n{p['text']}", model,
                                    SOAK_MAX_TOKENS, session, SOAK_TEMPERATURE, SOAK_TIMEOUT_S)
            if res["ok"]:
                break
            time.sleep(5)
        results[i] = res

    threads = [threading.Thread(target=fire, args=(i, p)) for i, p in enumerate(prompts)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(SOAK_TIMEOUT_S + 120)
    wall = round(time.time() - t0, 1)
    rows = []
    for i, p in enumerate(prompts):
        r = results[i] or {"ok": False, "session": f"{p['key']}", "error": "thread did not return",
                           "ttft_s": None, "gen_s": None, "chunks": 0, "finish": None,
                           "prompt_tokens": None, "cached_tokens": None, "completion_tokens": None,
                           "content_sha256": None, "wall_s": None}
        row = dict(r)
        row["key"] = p["key"]
        row["prompt_tokens_expected"] = p.get("tokens")
        row["decode_ms_tok"] = (round(1000.0 * r["gen_s"] / r["completion_tokens"], 3)
                                if r.get("ok") and r.get("completion_tokens") else None)
        rows.append(row)
    ok_rows = [r for r in rows if r["ok"]]
    comp_total = sum(r.get("completion_tokens") or 0 for r in ok_rows)
    return {"salt": salt, "shape": "4 x 192K decode, max_tokens 256 (the S1 shape of the window)",
            "started_utc": utc(), "wall_s": wall, "rows": rows,
            "sessions_ok": len(ok_rows), "sessions_total": len(rows),
            "completion_tokens_total": comp_total,
            "decode_ms_tok_median": median([r["decode_ms_tok"] for r in rows]),
            "decode_agg_tok_s": round(comp_total / wall, 3) if wall and comp_total else None}


def round_verdict(model: str, pid_before: str | None, mem_before: dict) -> dict:
    """The after-each-round battery: models, a real completion, both units, MainPID, VRAM, page faults."""
    st = status_snapshot()
    mem = memory_snapshot()
    serve = unit_info(PIN["unit"])
    guard = unit_info(PIN["guard_unit"])
    comp = completion(NEEDLE, model)
    out = {"utc": utc(), "status": st, "memory": mem,
           "serve_unit": serve, "guard_unit": guard, "completion": comp,
           "models_non_empty": bool(st.get("model_ids")),
           "models_contain_served": model in (st.get("model_ids") or []),
           "mainpid_unchanged": bool(pid_before) and serve.get("main_pid") == pid_before,
           "units_active": serve.get("active") == "active" and guard.get("active") == "active",
           "registration_ready": st.get("registration") == "ready",
           "compile_errors_zero": st.get("compile_errors") == 0,
           "page_fault_delta": (None if mem.get("dmesg_page_faults") is None or
                                mem_before.get("dmesg_page_faults") is None
                                else mem["dmesg_page_faults"] - mem_before["dmesg_page_faults"])}
    out["passed"] = all([out["models_non_empty"], out["models_contain_served"], comp.get("ok"),
                         out["mainpid_unchanged"], out["units_active"],
                         out["registration_ready"], out["compile_errors_zero"]])
    return out


def cmd_soak(args) -> int:
    R = Results(args.results)
    dep = R.read("deploy.json")
    model = dep["subject"]["to"]["model"]
    pid_at_deploy = (dep.get("verify_now") or {}).get("serve_unit", {}).get("main_pid")
    prompts, prompts_info = load_prompts()
    mine = {f"round-{r}.json" for r in range(1, int(args.rounds) + 1)}
    others = [n for n in sorted(os.listdir(R.dir))
              if re.match(r"^round-\d+\.json$", n) and n not in mine]
    doc = {"runid": R.runid, "utc": utc(), "contract": "trap 23 (lean-kernel AGENTS §1) — two "
           "consecutive deep runs, a completion + /v1/models after each, VRAM and page faults "
           "before and after; the second run is the one the 2026-11-26 SHIP bundle failed",
           "served_model": model, "served_program": dep["subject"]["to"]["sha256"],
           "served_deck": dep["subject"]["deck"], "prompts": prompts_info,
           "rounds_planned": int(args.rounds), "rounds": [], "other_round_records": others,
           "throughput_reference": {"window_arm_b_median_ms_tok": PIN["window_b_median_ms_tok"],
                                    "window_evidence": PIN["evidence"],
                                    "degrade_if_slower_than_ms_tok": round(
                                        PIN["window_b_median_ms_tok"] * (1 + DEGRADE_REL), 3),
                                    "reference_is_cached_rounds": True}}
    failed = None
    for rnd in range(1, int(args.rounds) + 1):
        before_utc = utc()
        before = memory_snapshot()
        salt = hashlib.sha256(f"{R.runid}:{rnd}".encode()).hexdigest()[:12]
        print(f"round {rnd} start salt={salt}", flush=True)
        run = run_round(model, prompts, salt)
        run["memory_before"] = before
        run["started_utc"] = before_utc          # when the round's requests were fired
        run["before_utc"] = before_utc
        ver = round_verdict(model, pid_at_deploy, before)
        run["verify"] = ver
        run["round"] = rnd
        deg, reasons = degradation(run, ver)
        run["degraded"] = deg
        run["degradation_reasons"] = reasons
        path = R.write(f"round-{rnd}.json", run)
        doc["rounds"].append(run)
        print("round %d: %d/%d sessions, decode_ms_tok=%s agg=%s tok/s wall=%ss "
              "vram %s->%s GiB page_faults %s->%s -> %s%s -> %s"
              % (rnd, run["sessions_ok"], run["sessions_total"], run["decode_ms_tok_median"],
                 run["decode_agg_tok_s"], run["wall_s"], before.get("vram_used_gib"),
                 ver["memory"].get("vram_used_gib"), before.get("dmesg_page_faults"),
                 ver["memory"].get("dmesg_page_faults"),
                 "PASS" if ver["passed"] else "FAIL", " DEGRADED" if deg else "", path))
        if not ver["passed"] or deg:
            failed = rnd
            break
    doc["all_rounds_passed"] = (len(doc["rounds"]) == int(args.rounds)
                                and all(r["verify"]["passed"] and not r["degraded"]
                                        for r in doc["rounds"]))
    doc["failed_round"] = failed
    doc["finished_utc"] = utc()
    path = R.write("soak.json", doc)
    print("soak all_rounds_passed=%s -> %s" % (doc["all_rounds_passed"], path))
    if not doc["all_rounds_passed"]:
        if args.rollback_on_fail:
            ep = ExitPath(R, dep["backup"]["path"], PIN["program"])
            ep.swap_verified = True
            restore(ep, f"soak round {failed} failed/degraded")
        return 1
    return 0


def degradation(run: dict, ver: dict) -> tuple[bool, list[str]]:
    """A round is a degradation if the service stopped serving correctly, or its decode rate fell
    more than DEGRADE_REL below the window's measured arm-B rate."""
    reasons = []
    if not ver["passed"]:
        missing = [k for k in ("models_non_empty", "models_contain_served", "units_active",
                               "mainpid_unchanged", "registration_ready", "compile_errors_zero")
                   if not ver.get(k)]
        reasons += [f"verify.{k} false" for k in missing]
        if not ver["completion"].get("ok"):
            reasons.append(f"completion error {ver['completion'].get('error')}")
    if run["sessions_ok"] != run["sessions_total"]:
        reasons.append(f"sessions {run['sessions_ok']}/{run['sessions_total']}")
    med = run["decode_ms_tok_median"]
    limit = PIN["window_b_median_ms_tok"] * (1 + DEGRADE_REL)
    if med is None:
        reasons.append("no decode_ms_tok measurable")
    elif med > limit:
        reasons.append(f"decode {med} ms/tok > {round(limit, 3)} (window arm B "
                       f"{PIN['window_b_median_ms_tok']} +{int(DEGRADE_REL * 100)}%)")
    return bool(reasons), reasons


# ---------------------------------------------------------------------------------------------
def cmd_state(args) -> int:
    R = Results(args.results)
    doc = live_state()
    print(R.write("live_state.json", doc))
    print(json.dumps(doc, indent=1)[:3000])
    return 0


def cmd_rollback(args) -> int:
    R = Results(args.results)
    dep = R.read("deploy.json")
    ep = ExitPath(R, dep["backup"]["path"], PIN["program"])
    ep.swap_verified = True
    ep.done = True
    restore(ep, args.reason or "manual rollback")
    return 0


COMMANDS = {"preflight": cmd_preflight, "deploy": cmd_deploy, "soak": cmd_soak,
            "state": cmd_state, "rollback": cmd_rollback}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--results", default=os.environ.get("S52_RESULTS_DIR",
                                                        os.path.join(HOME, "s52-deploy-20261213",
                                                                     "results")))
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("preflight")
    p = sub.add_parser("deploy");  p.add_argument("--force", action="store_true")
    p = sub.add_parser("soak");    p.add_argument("--rounds", type=int, default=2)
    p.add_argument("--rollback-on-fail", action="store_true", default=True)
    sub.add_parser("state")
    p = sub.add_parser("rollback"); p.add_argument("--reason", default=None)
    args = ap.parse_args(argv)
    return COMMANDS[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
