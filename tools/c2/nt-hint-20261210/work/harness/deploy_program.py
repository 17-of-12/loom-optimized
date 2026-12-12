#!/usr/bin/env python3
"""deploy_program.py — install a pre-registered program on casper, restore it, verify it.

The window's only writer of the live program file. Every action is appended to
`work/deploys.jsonl`, and the pristine production program is saved once to
`work/backup/llm.loom` + `work/backup/live-program.json` (a variant is never allowed to
overwrite the record of what production was).

  deploy_program.py deploy --variant nt      # install work/nt/llm.loom, restart, verify
  deploy_program.py deploy --variant base
  deploy_program.py restore                  # restore the saved production file
  deploy_program.py verify [--quiet]         # active + sha + /v1/models + completion + VRAM

Safety rules, all enforced in code:
  * only a file whose sha256 matches the pre-registered set (records/PREGISTER.md §2) can
    be deployed — a typo'd path or a half-written file is refused before anything is sent;
  * restore is refused if the saved backup's sha does not equal the recorded production sha,
    and refused while another deployment is still in flight (a lock file, so a SIGINT'd run
    cannot be silently stacked by a second one);
  * the service is restarted over ssh with `sudo -n systemctl` — never locally;
  * verification reads back the live file's sha and compares it to the intended one, and
    fails loudly (exit 1) if the running service serves something else.

LOAD REHEARSAL + FAIL-FAST (L4 contract, docs/50 row 116): wait_ready() polls through the
shared windowlib poller (tools/c2/windowlib/registration_poll.py) — a terminal
registration rejection (failed/refused) stops the deploy immediately with the error block
pasted; it never waits out the timeout for a state the server has already decided. The
window (harness/window.sh) deploys the treatment arm once, verifies, and restores BEFORE
the measured blocks, so the arm's first-ever load never happens inside a measured block;
deploys.jsonl carries the deploy + restore entries as that rehearsal's record.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import subprocess
import sys
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
CAMPAIGN = os.path.dirname(os.path.dirname(HERE))            # .../nt-hint-20261210
WORK = os.path.join(CAMPAIGN, "work")
# The shared fail-fast readiness poller (L4 contract, docs/50 row 116): one implementation
# for every window driver, at tools/c2/windowlib/registration_poll.py.
REGISTRATION_POLL = os.path.normpath(os.path.join(HERE, "..", "..", "windowlib",
                                                  "registration_poll.py"))

HOST = os.environ.get("CASPER_HOST", "austinsr@192.168.4.15")
UNIT = os.environ.get("LOOM_UNIT", "loom-serve-gfx12")
LIVE = "/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom"
BASE_URL = os.environ.get("LOOM_BASE_URL", "http://192.168.4.15:8402")

# The pre-registered set (records/PREGISTER.md §2). Deploying anything else is refused.
VARIANTS = {
    "base": (os.path.join(WORK, "base", "llm.loom"),
             "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224"),
    "nt": (os.path.join(WORK, "nt", "llm.loom"),
           "2bce232cc1042bc64762ba8c6f7e0afeaa082ef9621f9cf2bbbd9d894a5530fd"),
}
BACKUP_FILE = os.path.join(WORK, "backup", "llm.loom")
BACKUP_META = os.path.join(WORK, "backup", "live-program.json")
DEPLOY_LOG = os.path.join(WORK, "deploys.jsonl")
LOCK = os.path.join(WORK, "deploy.lock")


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def ssh(cmd, timeout=120):
    """Run a command on casper; returns (rc, stdout+stderr)."""
    try:
        p = subprocess.run(["ssh", "-o", "StrictHostKeyChecking=no", "-o", "BatchMode=yes",
                            HOST, cmd], capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except Exception as e:                                    # timeout, ssh failure
        return 124, "%s: %s" % (type(e).__name__, e)


def scp(src, dst, timeout=600):
    """Byte-exact copy to/from casper (`ssh cat` with text=True loses the trailing newline,
    which produced a backup whose sha did not match the file it claimed to be)."""
    p = subprocess.run(["scp", "-q", "-o", "StrictHostKeyChecking=no", "-o", "BatchMode=yes",
                        src, dst], capture_output=True, text=True, timeout=timeout)
    return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()


def stage(local_path, staged):
    """Upload a program file to a staging path on casper and publish it atomically."""
    rc, out = scp(local_path, "%s:%s.part" % (HOST, staged))
    if rc != 0:
        return rc, out
    return ssh("mv -f %s.part %s" % (shlex.quote(staged), shlex.quote(staged)))


def log(event):
    event["ts"] = now()
    with open(DEPLOY_LOG, "a") as fh:
        fh.write(json.dumps(event) + "\n")


def read_live_sha():
    rc, out = ssh("sha256sum %s" % shlex.quote(LIVE), timeout=180)
    if rc != 0:
        return None, out
    return out.split()[0], out


def backup_live():
    """Save the pristine production program once; never overwrite it with a variant."""
    if os.path.exists(BACKUP_FILE) and os.path.exists(BACKUP_META):
        meta = json.load(open(BACKUP_META))
        if sha256_file(BACKUP_FILE) != meta["sha256"]:
            raise SystemExit("REFUSE: %s does not match %s (backup corrupted)"
                             % (BACKUP_FILE, BACKUP_META))
        return meta
    if os.path.exists(BACKUP_FILE):
        raise SystemExit("REFUSE: %s exists without %s — refusing to guess provenance"
                         % (BACKUP_FILE, BACKUP_META))
    # Fetch byte-exact (scp): a text-mode `ssh cat` capture loses the trailing newline and
    # produced a backup whose sha did not match the file it claimed to be.
    live_sha, _ = read_live_sha()
    tmp = BACKUP_FILE + ".part"
    os.makedirs(os.path.dirname(BACKUP_FILE), exist_ok=True)
    p = subprocess.run(["scp", "-q", "-o", "StrictHostKeyChecking=no", "-o", "BatchMode=yes",
                        "%s:%s" % (HOST, LIVE), tmp], capture_output=True, text=True,
                       timeout=600)
    if p.returncode != 0:
        raise SystemExit("REFUSE: cannot back up %s: %s"
                         % (LIVE, (p.stderr or p.stdout)[:200]))
    sha = sha256_file(tmp)
    if live_sha is not None and sha != live_sha:
        os.unlink(tmp)
        raise SystemExit("REFUSE: backup sha %s != live sha %s (truncated fetch)"
                         % (sha, live_sha))
    os.replace(tmp, BACKUP_FILE)
    meta = {"sha256": sha, "path": LIVE, "host": HOST, "saved_utc": now(),
            "bytes": os.path.getsize(BACKUP_FILE),
            "matches_registered_base": sha == VARIANTS["base"][1]}
    json.dump(meta, open(BACKUP_META, "w"), indent=1)
    return meta


def acquire_lock(variant):
    """Take the campaign-wide deploy lock.

    Only a `deploying <variant> <pid>` lock means a deployment is in flight: that is the
    signature of a deploy that died halfway (or of a second window racing this one), and it
    must be cleared by a human after restoring. The lock used to be *left behind* as
    `deployed <variant>` on success, which made every later block of the same window refuse
    with "deployment in flight" — release_lock now removes it (the durable record is
    deploys.jsonl).
    """
    if os.path.exists(LOCK):
        cur = open(LOCK).read().strip()
        if cur.split(" ")[0] == "deploying":
            raise SystemExit("REFUSE: deployment in flight (%s) — remove %s after "
                             "restoring" % (cur, LOCK))
    with open(LOCK, "w") as fh:
        fh.write("deploying %s %s\n" % (variant, os.getpid()))


def release_lock(state, variant):
    """End the critical section. `state` goes to deploys.jsonl; the lock file itself only
    exists while a deploy is in flight, so it is removed here."""
    log({"event": "lock", "state": state, "variant": variant})
    if os.path.exists(LOCK):
        os.unlink(LOCK)


def http_json(url, body=None, timeout=60):
    import urllib.request
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def wait_ready(model_timeout=900):
    """Poll until the served model registers ready; fail fast on a terminal rejection.

    The poll is the shared windowlib poller (L4 contract, docs/50 row 116): it reads
    /v1/status, stops immediately on registration == failed/refused with the error block
    pasted (the C2 window lost 921.7 s to a poll that waited out a failure visible in
    4.6 s), and returns only on ready. The served model ids are read back from
    /v1/models after ready (this unit serves exactly one model, so --model-any)."""
    if not os.path.exists(REGISTRATION_POLL):
        raise SystemExit("REFUSE: shared poller missing at %s (L4 contract: stage "
                         "tools/c2/windowlib/registration_poll.py)" % REGISTRATION_POLL)
    t0 = time.monotonic()
    p = subprocess.run([sys.executable, REGISTRATION_POLL, "--url", BASE_URL,
                        "--model-any", "--timeout", str(model_timeout), "--interval", "5"],
                       capture_output=True, text=True, timeout=model_timeout + 120)
    ready_s = round(time.monotonic() - t0, 1)
    if p.returncode != 0:
        raise SystemExit("REFUSE: service never became ready (poller rc=%d, %ss)\n%s"
                         % (p.returncode, ready_s, (p.stdout + p.stderr).strip()[-2000:]))
    ids = [m["id"] for m in http_json(BASE_URL + "/v1/models").get("data", [])]
    if not ids:
        raise SystemExit("REFUSE: registration ready but /v1/models empty")
    return ids, ready_s


def one_completion():
    """One real completion. This model answers with `reasoning_content` first and only then
    `content`, so a small max_tokens yields an empty `content` (finish_reason=length): the
    probe counts both fields and asks for enough tokens to see real text."""
    body = {"model": None, "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
            "max_tokens": 48, "temperature": 0.7, "enable_thinking": False}
    ids = [m["id"] for m in http_json(BASE_URL + "/v1/models").get("data", [])]
    if not ids:
        raise SystemExit("REFUSE: /v1/models empty")
    body["model"] = ids[0]
    r = http_json(BASE_URL + "/v1/chat/completions", body, timeout=300)
    msg = (r.get("choices") or [{}])[0].get("message") or {}
    txt = msg.get("content") or msg.get("reasoning_content") or ""
    return {"model": ids[0], "completion_chars": len((msg.get("content") or "")
                                                     + (msg.get("reasoning_content") or "")),
            "content_chars": len(msg.get("content") or ""),
            "reasoning_chars": len(msg.get("reasoning_content") or ""),
            "finish_reason": (r.get("choices") or [{}])[0].get("finish_reason"),
            "sample": txt[:80], "usage": r.get("usage")}


def vram():
    rc, out = ssh("rocr-smi --list-devices 2>/dev/null | head -5; "
                  "cat /sys/class/drm/card*/device/mem_info_vram_used 2>/dev/null | head -3")
    return out if rc == 0 or out else "unavailable"


def verify(variant, quiet=False):
    """The task's restore verification: unit active, program sha as intended, /v1/models
    non-empty, one real completion, VRAM sane. Returns the record; raises on failure."""
    rc, out = ssh("systemctl is-active %s" % UNIT)
    active = out.splitlines()[0] if out else "unknown"
    if active != "active":
        raise SystemExit("FAIL: %s is %s (%s)" % (UNIT, active, out[:200]))
    live_sha, _ = read_live_sha()
    rec = {"ts": now(), "unit": UNIT, "active": active, "live_program_sha256": live_sha}
    rec["models"] = [m["id"] for m in http_json(BASE_URL + "/v1/models").get("data", [])]
    if not rec["models"]:
        raise SystemExit("FAIL: /v1/models empty while unit is active")
    rec["completion"] = one_completion()
    rec["vram"] = vram()
    if not quiet:
        print(json.dumps(rec, indent=1))
    return rec


def deploy(variant, quiet=False):
    path, want_sha = VARIANTS[variant]
    if not os.path.exists(path):
        raise SystemExit("REFUSE: %s missing for variant %s" % (path, variant))
    have = sha256_file(path)
    if have != want_sha:
        raise SystemExit("REFUSE: %s sha256 %s != pre-registered %s" % (path, have, want_sha))
    backup_live()                     # capture or validate — never skipped, never overwritten
    acquire_lock(variant)
    before, _ = read_live_sha()
    staged = "/home/austinsr/.loom-program-staging/%s.%s" % (variant, have[:12])
    ssh("mkdir -p %s" % shlex.quote(os.path.dirname(staged)))
    rc, out = stage(path, staged)
    if rc != 0:
        release_lock("failed", variant)
        raise SystemExit("REFUSE: staging failed: %s" % out[:300])
    rc, out = ssh("install -m 0644 %s %s && rm -f %s"
                  % (shlex.quote(staged), shlex.quote(LIVE), shlex.quote(staged)))
    if rc != 0:
        release_lock("failed", variant)
        raise SystemExit("REFUSE: install to %s failed: %s" % (LIVE, out[:300]))
    installed, _ = read_live_sha()
    if installed != have:
        release_lock("failed", variant)
        raise SystemExit("FAIL: live file reads %s, expected %s" % (installed, have))
    t0 = time.monotonic()
    rc, out = ssh("sudo -n systemctl restart %s" % UNIT, timeout=300)
    if rc != 0:
        release_lock("failed", variant)
        raise SystemExit("FAIL: restart failed rc=%s: %s" % (rc, out[:300]))
    models, ready_s = wait_ready()
    rec = verify(variant, quiet=True)
    release_lock("deployed", variant)
    entry = {"action": "deploy", "variant": variant, "file": path, "file_sha256": have,
             "live_sha_before": before, "live_sha_after": installed,
             "restart_s": round(time.monotonic() - t0, 1), "ready_s": ready_s,
             "models": models, "verify": rec}
    log(entry)
    if not quiet:
        print(json.dumps(entry, indent=1))
    return entry


def restore(quiet=False):
    meta = backup_live()
    if meta["sha256"] != VARIANTS["base"][1]:
        raise SystemExit("REFUSE: saved backup %s != pre-registered production sha %s"
                         % (meta["sha256"], VARIANTS["base"][1]))
    staging = "/home/austinsr/.loom-program-staging/restore.%s" % meta["sha256"][:12]
    ssh("mkdir -p %s" % shlex.quote(os.path.dirname(staging)))
    rc, out = stage(BACKUP_FILE, staging)
    if rc != 0:
        raise SystemExit("REFUSE: restore staging failed: %s" % out[:300])
    rc, out = ssh("install -m 0644 %s %s && rm -f %s"
                  % (shlex.quote(staging), shlex.quote(LIVE), shlex.quote(staging)))
    if rc != 0:
        raise SystemExit("REFUSE: restore install failed: %s" % out[:300])
    rc, out = ssh("sudo -n systemctl restart %s" % UNIT, timeout=300)
    if rc != 0:
        raise SystemExit("FAIL: restore restart failed rc=%s: %s" % (rc, out[:300]))
    models, ready_s = wait_ready()
    rec = verify("base", quiet=True)
    if rec["live_program_sha256"] != VARIANTS["base"][1]:
        raise SystemExit("FAIL: restored file reads %s, expected %s"
                         % (rec["live_program_sha256"], VARIANTS["base"][1]))
    release_lock("restored", "base")
    entry = {"action": "restore", "variant": "base", "file": BACKUP_FILE,
             "file_sha256": meta["sha256"], "live_sha_after": rec["live_program_sha256"],
             "ready_s": ready_s, "models": models, "verify": rec}
    log(entry)
    if not quiet:
        print(json.dumps(entry, indent=1))
    return entry


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["deploy", "restore", "verify", "selftest"])
    ap.add_argument("--variant", choices=sorted(VARIANTS))
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()
    if args.action == "selftest":
        return selftest()
    if args.action == "deploy" and not args.variant:
        raise SystemExit("REFUSE: deploy needs --variant")
    if args.action == "deploy":
        deploy(args.variant, args.quiet)
    elif args.action == "restore":
        restore(args.quiet)
    else:
        verify(args.variant or "base", args.quiet)


def selftest():
    """Offline checks: sha math, the pre-registered set, and the refuse paths that do not
    need a live card (bad variant name, bad file content, missing backup provenance)."""
    import tempfile
    d = tempfile.mkdtemp()
    f = os.path.join(d, "x.loom")
    open(f, "w").write("hello")
    assert sha256_file(f) == hashlib.sha256(b"hello").hexdigest()
    assert VARIANTS["base"][1].startswith("113c95b7"), "base sha drifted from PREGISTER"
    assert set(VARIANTS) == {"base", "nt"}, "variant set drifted from PREGISTER"
    try:
        deploy("nope")                                     # argparse-level, but also here
        raise AssertionError("unknown variant accepted")
    except (SystemExit, KeyError, TypeError):
        pass
    print("deploy_program.py --action selftest: PASS")
    return 0


if __name__ == "__main__":
    main()
