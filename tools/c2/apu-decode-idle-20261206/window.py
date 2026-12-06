#!/usr/bin/env python3
"""apu-decode-idle-20261206 - attribute the 41 % device idle of the BF decode on strix-play.

Window protocol (all in ONE on-box python process; every failure path restores production):

  preflight     units, program sha (854354a3...), registration, pool, dmesg fault baseline,
                game process state (benchmark invalid if a game holds the GPU), kfd holders,
                staged-kit sha verification.
  stop units    loom-pool-guard-apu then loom-serve-apu (TRAP armed from here: any
                exception / SIGINT / SIGTERM runs the full restore + verify).
  S1 dec stats  the kit `dec` scenario (400 tokens, the bf-profile shape) with the three
                required statistics flags. Reproduces the 58.9 %: busy_ms / wall_ms.
  S2 dec irpf   same shape, plus --device_profiling_output=dec-timeline.irpf. The timeline
                source: step period / intra-step gaps / inter-step gaps for one 400-token
                decode run.
  S3..S6 32k    single-row vs four-row decode at the same ~32k context, interleaved
                (1r, 4r, 1r, 4r) so drift cannot masquerade into a concurrency effect.
                Each arm: 128-token counting round, nonces keep the prefix cache cold per
                row, plus its own IRPF bundle.

  Flag combination: --print_device_statistics and --device_profiling_output are a HARD
  runtime error (INVALID_ARGUMENT at serve start, observed 2026-12-06 in the first S0
  attempt, log kept on-box). Bundle sessions therefore run without --print; their busy
  total comes from the bundle itself, and S1's HAL table (identical dec shape) is the
  cross-check for it.
  restore       serve_deck.sh <production deck> 64gib <tag> (the sanctioned restore path:
                unit backup, render, restart, ready + compile-errors + real-391 probe,
                revert on any failure), then the full verification battery.

Sessions are sequential (one serve at a time). Every serve session's stdout+stderr goes to
logs/<name>-serve.log; the HAL statistics block (if printed) is in that log.
"""
import json
import os
import re
import shlex
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

HOSTNAME = "strix-play"
BASE = Path.home() / "apu-decode-idle-20261206"
KIT = BASE / "kit" / "loom-benchmark" / "scripts"
DATA = BASE / "data"
LOGS = BASE / "logs"
RESULTS = BASE / "results"
STATE = BASE / "state"
PY = "/usr/bin/python3"
URL = "http://127.0.0.1:8402"
LISTEN = "127.0.0.1:8402"
MODEL = "inkling-apu-pool64"
SERVE_BIN = "/home/austinsr/loom03/bin/loom-serve"
SERVE_CWD = "/home/austinsr/loom03"
SERVE_LDP = "/home/austinsr/loom03/lib"
DEVICE = "amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295"
PROD_DECK = "/home/austinsr/loom-decks/inkling-apu-pool64.json"
SERVE_DECK_SH = "/home/austinsr/apu-scaling-20261203/serve_deck.sh"
SERVE_UNIT_F = "/etc/systemd/system/loom-serve-apu.service"
GUARD_UNIT_F = "/etc/systemd/system/loom-pool-guard-apu.service"
SERVE_UNIT = "loom-serve-apu"
GUARD_UNIT = "loom-pool-guard-apu"
BF_PREFIX = "854354a3"
DEADLINE_MIN = 30

# The staged kit must be the byte-identical kit copy with the one documented deviation
# (warmup/prefill max_tokens 2 -> 4, the +2 hidden thinking preamble; see the bf-profile NOTES).
KIT_SHA = {
    "profile_requests.py": "2edf01f402619a26351a58bcc70dad690b6f04616845f0bdad1d9c1ae183991b",
    "profile_stats.py": "37b4ea706632788880e9d7c8b275526f2de8614c09143f11d8c92f02104e9f1a",
    "bench_common.py": "1c3f49f708e00a94b5c4aecd041f082b5987b5fd6b72a9a0d3728941c16648ff",
    "profile_families.json": "681ae210ed531de8577d904402c4653409a364e9cffeeb13d39c69eca999c9bb",
}

t_start = time.time()
restored = False
restored_flag_armed = False


def run(cmd, timeout=300, input=None, cwd=None, env=None):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=input,
                           cwd=cwd, env=env)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = e.stderr.decode() if isinstance(e.stderr, bytes) else (e.stderr or "")
        return 124, out, err + "\nTIMEOUT"


def sh(s, timeout=300, input=None):
    return run(["bash", "-c", s], timeout=timeout, input=input)


def jdump(name, obj):
    RESULTS.mkdir(parents=True, exist_ok=True)
    with open(RESULTS / name, "w") as f:
        json.dump(obj, f, indent=1, sort_keys=True)


def http(path, timeout=10):
    import urllib.request
    try:
        with urllib.request.urlopen(URL + path, timeout=timeout) as r:
            return r.status, r.read().decode()
    except Exception as e:
        return 0, str(e)


def port_open():
    s = socket.socket()
    s.settimeout(2)
    try:
        s.connect(("127.0.0.1", 8402))
        return True
    except Exception:
        return False
    finally:
        s.close()


def deadline():
    if (time.time() - t_start) / 60 > DEADLINE_MIN:
        raise SystemExit("GLOBAL DEADLINE (%d min) exceeded - restoring" % DEADLINE_MIN)


def game_state():
    rc, out, err = sh("/usr/local/bin/strix-watch --print-game-state 2>/dev/null", timeout=30)
    return (out + err).strip()


def dmesg_faults():
    rc, out, err = sh("sudo -n dmesg 2>/dev/null | grep -cE 'page fault|GCVM|oom' || true", timeout=60)
    try:
        return int(out.strip() or 0)
    except ValueError:
        return -1


def kfd_holders():
    rc, out, err = sh("sudo -n fuser -v /dev/kfd 2>&1 || true", timeout=30)
    return (out + err).strip()


def serve_pid():
    # [l]oom bracket: without it, pgrep -f matches this check's own bash -c command line.
    rc, out, err = sh("pgrep -f '[l]oom-serve --device' || true", timeout=30)
    pids = out.split()
    return pids[0] if pids else None


def wait_port_free(sec=60):
    t0 = time.time()
    while port_open() and time.time() - t0 < sec:
        time.sleep(1)
    return not port_open()


# ---------------------------------------------------------------- units -------------------

def stop_units():
    global restored_flag_armed
    out = {}
    for u in (GUARD_UNIT, SERVE_UNIT):
        rc, o, e = sh("sudo -n systemctl stop %s 2>&1; echo rc=$?" % u, timeout=120)
        out[u] = (o + e).strip()
    deadline()
    t0 = time.time()
    while (port_open() or serve_pid()) and time.time() - t0 < 90:
        time.sleep(1)
    if serve_pid():
        sh("sudo -n pkill -9 -f '[l]oom-serve --device' 2>&1 || true", timeout=30)
        time.sleep(3)
    out["port_free"] = not port_open()
    out["serve_pid_gone"] = serve_pid() is None
    jdump("stop-units.json", out)
    restored_flag_armed = True
    return out


# ---------------------------------------------------------------- serve -------------------

FLAGS_MODE = "--device_profiling_mode=dispatch-events"
FLAGS_FLUSH = "--device_profiling_flush_interval_ms=100"
# Bundle sessions: the raw 4096-record ring is drained to the output file each flush. A
# single-row short-context decode emits ~44k dispatch records/s, so 100 ms would overflow
# the ring (the 12-03 4x192k bundle ran at ~18k/s and fit flush=200). 40 ms keeps the
# per-window count well under 4096; retention is verified after the fact with the reader.
FLAGS_FLUSH_BUNDLE = "--device_profiling_flush_interval_ms=40"
FLAGS_PRINT = "--print_device_statistics"


def serve_start(name, extra_flags, warmup=True):
    deadline()
    LOGS.mkdir(parents=True, exist_ok=True)
    log = LOGS / ("%s-serve.log" % name)
    cmd = [SERVE_BIN, "--device=" + DEVICE, "--model=" + PROD_DECK,
           "--pool_backing=elastic", "--parameter_idle_ms=0",
           "--memory_bytes=64gib", "--listen=" + LISTEN] + extra_flags
    env = dict(os.environ, LD_LIBRARY_PATH=SERVE_LDP)
    with open(log, "wb") as f:
        p = subprocess.Popen(cmd, cwd=SERVE_CWD, env=env, stdout=f, stderr=subprocess.STDOUT)
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / "perf-serve.pid").write_text(str(p.pid) + "\n")
    reg = None
    t0 = time.time()
    while time.time() - t0 < 600:
        if p.poll() is not None:
            tail = log.read_text(errors="replace")[-2500:]
            raise SystemExit("serve %s: process exited early (rc=%r) while waiting for ready.\n--- log tail ---\n%s"
                             % (name, p.returncode, tail))
        time.sleep(3)
        st, body = http("/v1/status", timeout=10)
        if st == 200:
            try:
                for m in json.loads(body).get("data", []):
                    if m.get("id") == MODEL:
                        reg = (m.get("loom") or {}).get("registration")
                        break
            except Exception:
                pass
        if reg == "ready":
            st2, _ = http("/readyz", timeout=10)
            if st2 == 200:
                break
    if reg != "ready":
        raise SystemExit("serve %s: registration=%r after %.0fs - aborting session" %
                         (name, reg, time.time() - t0))
    time.sleep(5)  # buffer before the first request (the bf-profile convention)
    if warmup:
        rc, o, e = sh("""python3 - <<'EOF'
import json, urllib.request
body={"model":%r,"messages":[{"role":"user","content":"Reply with the single word: ok"}],
      "max_tokens":8,"temperature":0.0,"stream":False}
req=urllib.request.Request(%r+"/v1/chat/completions",data=json.dumps(body).encode(),
                           headers={"Content-Type":"application/json"})
d=json.load(urllib.request.urlopen(req,timeout=300))
print("warmup", d.get("usage"), ((d.get("choices") or [{}])[0].get("finish_reason")))
EOF""" % (MODEL, URL), timeout=360)
    return p, log


def serve_stop(p, name):
    try:
        p.terminate()
    except Exception:
        pass
    t0 = time.time()
    while p.poll() is None and time.time() - t0 < 60:
        time.sleep(1)
    if p.poll() is None:
        p.kill()
        p.wait()
    wait_port_free(60)
    deadline()


def hal_stats(log):
    """The IREE HAL device statistics block of a serve log (header to EOF), or None.

    The per-kernel histogram in this block is COMPLETE even when dropped_records > 0:
    the drop count is from the raw 4096-record timeline ring, not from the histogram
    (verified against the bf-profile serve log: identical drop pattern, identical
    5580.2 ms total)."""
    txt = log.read_text(errors="replace")
    i = txt.find("IREE HAL device statistics:")
    return txt[i:] if i >= 0 else None


# ---------------------------------------------------------------- drivers -----------------

def kit_request(name, process_io):
    """Fire the kit `dec` requests at a RUNNING serve (must be before serve_stop)."""
    deadline()
    req = RESULTS / ("%s-req.json" % name)
    extra = ["--trace-gaps"] + (["--process-io"] if process_io else [])
    env = dict(os.environ, LOOM_SERVE_STATE=str(STATE))
    rc, o, e = run([PY, str(KIT / "profile_requests.py"), URL, MODEL, "dec"] + extra,
                   timeout=900, env=env, cwd=str(KIT))
    if rc != 0:
        raise SystemExit("kit dec %s failed rc=%d\n%s\n%s" % (name, rc, o[-2000:], e[-2000:]))
    req.write_text(o)
    return json.loads(o)


def render_table(name):
    """Render the HAL per-kernel table from a serve log (must be AFTER serve_stop -
    the IREE HAL statistics block is only emitted at process exit)."""
    deadline()
    req = RESULTS / ("%s-req.json" % name)
    table_md = RESULTS / ("table-%s.md" % name)
    tj = RESULTS / ("table-%s.json" % name)
    rc2, o2, e2 = run([PY, str(KIT / "profile_stats.py"), str(LOGS / ("%s-serve.log" % name)),
                       str(req), "--md", str(table_md), "--json", str(tj),
                       "--families", str(KIT / "profile_families.json")],
                      timeout=300, cwd=str(KIT))
    return json.loads(tj.read_text()) if rc2 == 0 and tj.exists() else {}


def gap_stats(gaps):
    if not gaps:
        return None
    xs = sorted(gaps)
    def pct(p):
        i = min(len(xs) - 1, int(p * len(xs)))
        return xs[i]
    return dict(n=len(xs), mean=round(sum(xs) / len(xs), 5), p50=pct(0.50),
                p90=pct(0.90), p99=pct(0.99), mx=round(xs[-1], 5), mn=round(xs[0], 5))


def rows32k(tag, rows):
    deadline()
    outj = RESULTS / ("rows32k-%s.json" % tag)
    rc, o, e = run([PY, str(BASE / "rows32k.py"), tag, str(rows), str(outj)], timeout=900)
    if rc != 0:
        raise SystemExit("rows32k %s failed rc=%d\n%s\n%s" % (tag, rc, o[-2000:], e[-2000:]))
    return json.loads(outj.read_text())


def file_info(path):
    p = Path(path)
    if not p.exists():
        return None
    import hashlib
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return dict(size=p.stat().st_size, sha256=h.hexdigest())


# ---------------------------------------------------------------- restore -----------------

def restore():
    global restored
    if restored:
        return
    restored = True
    tag = "decodeidle-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    rc, o, e = run(["bash", SERVE_DECK_SH, PROD_DECK, MODEL, "64gib", tag], timeout=1500)
    jdump("restore.json", dict(tag=tag, rc=rc,
                               out=o[-4000:], err=e[-2000:]))
    if rc != 0:
        raise SystemExit("RESTORE FAILED (serve_deck.sh rc=%d):\n%s" % (rc, o[-3000:]))


def verify_live():
    deadline()
    v = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    rc, out, err = sh("python3 - <<'EOF'\n"
                      "import json\n"
                      "d=json.load(open(%r))\n"
                      "print(d['model']['path'])\n"
                      "EOF" % PROD_DECK, timeout=60)
    mpath = out.strip()
    pkg = mpath.rsplit("/model.json", 1)[0]
    rc, out, err = sh("sha256sum %s/program/llm.loom 2>/dev/null | cut -d' ' -f1" % pkg, timeout=120)
    v["program_sha"] = out.strip()
    v["program_ok"] = v["program_sha"].startswith(BF_PREFIX)
    rc, out, err = sh("sha256sum %s 2>/dev/null | cut -d' ' -f1" % PROD_DECK, timeout=60)
    v["deck_sha"] = out.strip()
    st, body = http("/readyz", timeout=15)
    v["readyz"] = st
    st, body = http("/v1/status", timeout=15)
    v["status"] = st
    if st == 200:
        try:
            d = json.loads(body)
            for m in d.get("data", []):
                if m.get("id") == MODEL:
                    loom = m.get("loom") or {}
                    comp = loom.get("compilation") or {}
                    v["registration"] = loom.get("registration")
                    v["compile_errors"] = comp.get("errors")
                    v["ctx"] = m.get("context_length")
                    pools = ((d.get("server") or {}).get("resources") or {}).get("pools") or []
                    v["pool_limit"] = (pools[0].get("memory", {}).get("retained", {})
                                       .get("limit_bytes") if pools else None)
            v["models"] = [x.get("id") for x in (json.loads(body).get("models") or [])]
        except Exception as e:
            v["status_parse_error"] = str(e)
    rc, out, err = sh("systemctl is-active %s %s 2>&1" % (SERVE_UNIT, GUARD_UNIT), timeout=30)
    v["units"] = out.split()
    v["kfd"] = kfd_holders()
    v["dmesg_faults"] = dmesg_faults()
    # the real 391
    rc, out, err = sh("""python3 - <<'EOF'
import json, urllib.request
body={"model":%r,"messages":[{"role":"user","content":"What is 17 x 23? Reply with only the number."}],
      "max_tokens":64,"temperature":0.0,"stream":False}
req=urllib.request.Request(%r+"/v1/chat/completions",data=json.dumps(body).encode(),
                           headers={"Content-Type":"application/json"})
d=json.load(urllib.request.urlopen(req,timeout=600))
c=(((d.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
print(repr(c))
EOF""" % (MODEL, URL), timeout=660)
    v["probe391_raw"] = out.strip()
    v["probe391_ok"] = "391" in out
    jdump("verify-live.json", v)
    return v


# ---------------------------------------------------------------- main --------------------

def main():
    if os.uname().nodename != HOSTNAME:
        raise SystemExit("wrong host: %s" % os.uname().nodename)

    # ---- preflight
    pf = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "hostname": HOSTNAME}
    rc, out, err = sh("systemctl is-active %s %s 2>&1" % (SERVE_UNIT, GUARD_UNIT), timeout=30)
    pf["units"] = out.split()
    if pf["units"] != ["active", "active"]:
        raise SystemExit("units not active: %r - not running this window" % pf["units"])
    rc, out, err = sh("sha256sum %s | cut -d' ' -f1" % PROD_DECK, timeout=60)
    pf["deck_sha"] = out.strip()
    rc, out, err = sh("python3 -c \"import json;print(json.load(open('%s'))['model']['path'])\"" % PROD_DECK, timeout=60)
    mpath = out.strip()
    if not mpath.endswith("/model.json"):
        raise SystemExit("model path readback failed: %r (stderr: %r)" % (mpath, err.strip()))
    pkg = mpath.rsplit("/model.json", 1)[0]
    rc, out, err = sh("sha256sum %s/program/llm.loom | cut -d' ' -f1" % pkg, timeout=120)
    pf["program_sha"] = out.strip()
    if not pf["program_sha"].startswith(BF_PREFIX):
        raise SystemExit("program sha %r does not start with %s - aborting" %
                         (pf["program_sha"], BF_PREFIX))
    rc, out, err = sh("python3 -c \"import json;d=json.load(open('%s'))['definition'];print(json.dumps({k:d.get(k) for k in ('rows','draft_depth','prefix_cache_capacity','max_sessions','context_capacity','continuation_epochs')}))\"" % PROD_DECK, timeout=60)
    pf["deck_options"] = json.loads(out.strip())
    st, body = http("/readyz", timeout=15)
    pf["readyz"] = st
    st, body = http("/v1/status", timeout=15)
    if st == 200:
        for m in json.loads(body).get("data", []):
            if m.get("id") == MODEL:
                loom = m.get("loom") or {}
                pf["registration"] = loom.get("registration")
                pf["compile_errors"] = (loom.get("compilation") or {}).get("errors")
                pf["ctx"] = m.get("context_length")
    if pf.get("registration") != "ready":
        raise SystemExit("registration %r - not running this window" % pf.get("registration"))
    pf["dmesg_faults"] = dmesg_faults()
    pf["game"] = game_state()
    # The authoritative signal is the game PROCESS. strix-watch fails closed on
    # gameplay_active when it cannot capture the screen; over headless SSH that is always
    # (grim needs a display), so gate on the process + the GPU-busy sample, not on gameplay_active.
    m = re.search(r"^game_process_running=(\S+)", pf["game"], re.M)
    if m is None or m.group(1) != "no":
        raise SystemExit("game process state not 'no' (%r) - a game on the GPU invalidates the benchmark"
                         % pf["game"][:400])
    m = re.search(r"^gpu_busy_max=(\d+)", pf["game"], re.M)
    pf["gpu_busy_max"] = int(m.group(1)) if m else None
    if pf["gpu_busy_max"] is not None and pf["gpu_busy_max"] > 40:
        raise SystemExit("gpu_busy_max=%d with no game process - investigate before benchmarking" % pf["gpu_busy_max"])
    pf["kfd"] = kfd_holders()
    rc, out, err = sh("df -h $HOME | tail -1", timeout=30)
    pf["df"] = out.strip()
    rc, out, err = sh("free -g | head -2", timeout=30)
    pf["mem"] = out.strip().replace("\n", " | ")
    # the production unit, for the record (restore re-renders byte-identical units from it)
    rc, out, err = sh("sudo -n cat %s 2>/dev/null | grep -E '^(Description|ExecStart)='" % SERVE_UNIT_F, timeout=30)
    pf["serve_unit_exec"] = out.strip().replace("\n", " | ")
    # staged kit
    kit_ok, kit = True, {}
    for fn, want in KIT_SHA.items():
        got = (KIT / fn)
        if not got.exists():
            kit_ok = False
            break
        import hashlib
        h = hashlib.sha256(got.read_bytes()).hexdigest()
        kit[fn] = (h == want)
        kit_ok = kit_ok and (h == want)
    pf["kit"] = kit
    pf["kit_ok"] = kit_ok
    if not kit_ok:
        raise SystemExit("staged kit mismatch: %r" % kit)
    pf["doc32"] = (DATA / "doc_32000.txt").stat().st_size if (DATA / "doc_32000.txt").exists() else None
    if pf["doc32"] != 147758:
        raise SystemExit("doc_32000.txt missing/wrong size: %r" % pf["doc32"])
    jdump("preflight.json", pf)

    # ---- units down; trap armed
    signal.signal(signal.SIGTERM, lambda *a: (_ for _ in ()).throw(SystemExit("SIGTERM")))
    signal.signal(signal.SIGINT, lambda *a: (_ for _ in ()).throw(SystemExit("SIGINT")))
    stop_units()
    try:
        sessions = {}

        # S0 finding (recorded, not re-run): --print_device_statistics and
        # --device_profiling_output are a HARD runtime error -
        #   "INVALID_ARGUMENT; --print_device_statistics cannot be combined with --device_profiling_output"
        # The first attempt to serve with both exited before binding. So the bundle sessions run
        # without --print and take their busy total from the IRPF bundle itself; S1 (the identical
        # dec shape, with --print and no output) supplies the HAL table for the cross-check.
        sessions["s0"] = dict(
            combo_ok=False,
            finding=("--print_device_statistics cannot be combined with "
                     "--device_profiling_output (runtime INVALID_ARGUMENT at serve start)"),
            log="logs/s0-probe-serve.log (first attempt, on-box)")
        jdump("s0.json", sessions["s0"])

        # S1: reproduce the 58.9 % (statistics flags exactly as the bf-profile window).
        # Order matters: fire the requests while the serve is up, STOP it (the HAL block
        # is emitted at exit), then render the table from the log.
        p, log = serve_start("s1-dec-stats", [FLAGS_MODE, FLAGS_FLUSH, FLAGS_PRINT])
        req = kit_request("s1-dec-stats", process_io=True)
        serve_stop(p, "s1-dec-stats")
        table = render_table("s1-dec-stats")
        block = hal_stats(log)
        if not block:
            raise SystemExit("S1: no HAL statistics block in the log")
        (RESULTS / "s1-hal-block.txt").write_text(block)
        r = req["requests"][0]
        busy = table.get("busy_ms"); wall = table.get("wall_ms")
        if not busy:
            raise SystemExit("S1: table busy_ms is 0 - stats block not parsed")
        sessions["s1"] = dict(
            req=r, wall_ms=req.get("wall_ms"), busy_ms=busy,
            util_pct=round(100.0 * busy / wall, 3) if busy and wall else None,
            stream_gaps=gap_stats(req.get("stream_chunk_gaps_s") or []),
            process_counter_delta=req.get("process_counter_delta"),
            table_kernels=len(table.get("kernels", {})),
            dispatch_total=sum(v.get("count", 0) for v in table.get("kernels", {}).values()),
            busy_ms_table=busy, wall_ms_table=wall,
            draft=req.get("draft"))
        jdump("s1.json", sessions["s1"])
        print("S1 dec: busy=%sms wall=%sms util=%.3f%% dispatches=%s" %
              (busy, wall, sessions["s1"]["util_pct"], sessions["s1"]["dispatch_total"]),
              flush=True)

        # S2: the timeline (same shape, plus the bundle; NO --print - see S0 finding)
        s2ir = BASE / "dec-timeline.irpf"
        s2ir.unlink(missing_ok=True)
        s2flags = [FLAGS_MODE, FLAGS_FLUSH_BUNDLE, "--device_profiling_output=" + str(s2ir)]
        p, log = serve_start("s2-dec-irpf", s2flags)
        req = kit_request("s2-dec-irpf", process_io=False)
        serve_stop(p, "s2-dec-irpf")
        sessions["s2"] = dict(flags=s2flags, req=req["requests"][0],
                              irpf=file_info(s2ir),
                              stream_gaps=gap_stats(req.get("stream_chunk_gaps_s") or []))
        if sessions["s2"]["irpf"] is None:
            raise SystemExit("S2: no IRPF bundle written")
        jdump("s2.json", sessions["s2"])
        print("S2 irpf: %s" % sessions["s2"]["irpf"], flush=True)

        # S3..S6: 32k single-row vs four-row, interleaved (NO --print - bundle sessions)
        for tag, rows in (("s3-1r-a", 1), ("s4-4r-a", 4), ("s5-1r-b", 1), ("s6-4r-b", 4)):
            deadline()
            ir = BASE / ("rows32k-%s.irpf" % tag)
            ir.unlink(missing_ok=True)
            flags = [FLAGS_MODE, FLAGS_FLUSH_BUNDLE, "--device_profiling_output=" + str(ir)]
            p, log = serve_start(tag, flags)
            rd = rows32k(tag, rows)
            serve_stop(p, tag)
            entry = dict(rows=rows, rows32k=rd, irpf=file_info(ir),
                         round_wall_ms=round(rd.get("round_wall_s", 0) * 1000, 2))
            sessions[tag] = entry
            jdump(tag + ".json", entry)
            print("%s (%s rows): round_wall=%sms irpf=%s" %
                  (tag, rows, entry["round_wall_ms"], entry["irpf"]), flush=True)

        # ---- restore (units are down now)
        rc, out, err = sh("sudo -n systemctl stop %s %s 2>&1 || true" % (GUARD_UNIT, SERVE_UNIT), timeout=120)
        restore()
        v = verify_live()
    except BaseException as e:
        try:
            restore()
            verify_live()
        except BaseException as e2:
            print("RESTORE PATH ALSO FAILED: %s; original: %s" % (e2, e), file=sys.stderr)
            raise
        raise
    jdump("final.json", dict(sessions=sessions,
                             duration_s=round(time.time() - t_start, 1),
                             verify=v))
    print("WINDOW COMPLETE in %.1f min; program ok=%s registration=%s 391=%s" %
          ((time.time() - t_start) / 60, v["program_ok"], v.get("registration"),
           v.get("probe391_ok")), flush=True)


if __name__ == "__main__":
    main()
