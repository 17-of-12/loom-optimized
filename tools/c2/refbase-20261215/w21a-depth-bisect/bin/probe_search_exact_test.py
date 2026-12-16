#!/usr/bin/env python3
# probe_search_exact_test.py — regression test for the wave-21 exact-depth probe search.
#
# Context: the W21-A depth bisect (records/w21a-depth-verdict-20261216.json) used a
# +-2 tolerance in its probe search, so the nominal 1024/1025 arms landed at
# 1026/1027 and the claimed 1,024 straddle was never measured (filed by W21-B).
# Fix under test (both drivers, byte-identical heredocs):
#   - acceptance is usage.prompt_tokens == target (no tolerance);
#   - the achieved token count is pinned per prompt in offsets.json (arm identity);
#   - fail closed (PROBE_INEXACT / PROBE_BUDGET_EXHAUSTED) when the exact depth is
#     not pinnable, so no round can run at a non-target depth.
#
# Method: extract the <<'PY' heredoc from each driver, assert the two are
# byte-identical (drift guard), then exec the core in-process against a local
# fake streaming /v1/chat/completions server whose tokenizer is a deterministic
# function of text length. No card, no network, stdlib only.
#
# Run: python3 probe_search_exact_test.py   (exit 0 = pass)
import http.server
import json
import os
import re
import shutil
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
WAVE = os.path.abspath(os.path.join(HERE, "..", ".."))
DRIVERS = [
    os.path.join(WAVE, "w21a-depth-bisect", "bin", "w21a-depth-driver.sh"),
    os.path.join(WAVE, "w20a-ablation-window", "bin", "w20a-scan.sh"),
]
OVERHEAD = 15  # constant chat-template overhead, mirrors the W22-A measured +15
FAILURES = []


def extract_py(path):
    src = open(path).read()
    matches = re.findall(r"<<'PY'\n(.*?)\nPY\n", src, re.S)
    if len(matches) != 1:
        raise SystemExit("FAIL: %s has %d <<'PY' heredocs, expected exactly 1" % (path, len(matches)))
    return matches[0]


def make_prompts():
    return ["Report %d of four. " % (k + 1) + ("x" * 59 + "y") * 340 for k in range(4)]


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        text = body["messages"][0]["content"]
        mode = self.server.tokmode
        if mode == "step1":
            pt = OVERHEAD + len(text) // 6          # monotone, step 1: every depth reachable
        else:
            pt = OVERHEAD + (len(text) // 6) * 3    # jumps by 3: many depths unreachable
        chunk = {"choices": [{"delta": {}}],
                 "usage": {"prompt_tokens": pt, "completion_tokens": 1, "total_tokens": pt + 1}}
        payload = ("data: " + json.dumps(chunk) + "\n\n" "data: [DONE]\n\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def run_core(core, target, prompts, mode):
    """Exec the probe-search core against a fake server. Returns (exit_code, exit_msg, tmpdir)."""
    tmp = tempfile.mkdtemp(prefix="probe-search-test-")
    ppath = os.path.join(tmp, "prompts_base.json")
    json.dump(prompts, open(ppath, "w"))
    outdir = os.path.join(tmp, "pin")
    os.mkdir(outdir)
    plog = os.path.join(tmp, "probe.log")
    open(plog, "w").close()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.tokmode = mode
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    code, msg = 0, ""
    try:
        sys.argv = ["probe_search.py", str(target), ppath, outdir, str(srv.server_address[1]),
                    "fake-model", plog]
        try:
            exec(compile(core, "probe_search", "exec"), {"__name__": "__main__"})
        except SystemExit as e:
            code = 0 if e.code in (0, None) else 1
            msg = str(e.code)
    finally:
        srv.shutdown()
    return code, msg, tmp


def check(name, cond, detail=""):
    if cond:
        print("ok - %s" % name)
    else:
        print("FAIL - %s %s" % (name, detail))
        FAILURES.append(name)


def main():
    cores = [extract_py(p) for p in DRIVERS]
    check("two drivers byte-identical probe-search core", cores[0] == cores[1])
    core = cores[0]
    prompts = make_prompts()
    plen = len(prompts[0])
    full_pt_step1 = OVERHEAD + plen // 6

    # 1. exact pin at 512 (W21-A landed 510 under the +-2 tolerance)
    code, msg, tmp = run_core(core, 512, prompts, "step1")
    check("target 512 exit 0", code == 0, msg)
    oj = json.load(open(os.path.join(tmp, "pin", "offsets.json")))
    check("512 tolerance field is 0", oj.get("tolerance") == 0)
    check("512 achieved pinned per prompt", all(o["achieved_prompt_tokens"] == 512 for o in oj["offsets"]))
    check("512 top-level achieved list", oj.get("achieved_prompt_tokens") == [512] * 4)
    pj = json.load(open(os.path.join(tmp, "pin", "prompts.json")))
    check("512 four distinct cuts", len(set(pj)) == 4)
    check("512 cuts re-measure to 512", all(OVERHEAD + len(t) // 6 == 512 for t in pj))
    nlines = len(open(os.path.join(tmp, "probe.log")).readlines())
    check("512 probe budget <= 26 per prompt", nlines <= 4 * 26, "lines=%d" % nlines)
    shutil.rmtree(tmp)

    # 2. exact pin at 1025 — the arm W21-A never hit (landed 1026/1027)
    code, msg, tmp = run_core(core, 1025, prompts, "step1")
    oj = json.load(open(os.path.join(tmp, "pin", "offsets.json")))
    check("target 1025 exit 0", code == 0, msg)
    check("1025 achieved == 1025 per prompt", all(o["achieved_prompt_tokens"] == 1025 for o in oj["offsets"]))
    pj = json.load(open(os.path.join(tmp, "pin", "prompts.json")))
    check("1025 cuts re-measure to 1025", all(OVERHEAD + len(t) // 6 == 1025 for t in pj))
    shutil.rmtree(tmp)

    # 3. full-prompt target: one probe per prompt, offset == full length
    code, msg, tmp = run_core(core, full_pt_step1, prompts, "step1")
    oj = json.load(open(os.path.join(tmp, "pin", "offsets.json")))
    check("full-prompt target exit 0", code == 0, msg)
    check("full-prompt offsets == len", all(o["offset"] == plen for o in oj["offsets"]))
    check("full-prompt achieved", all(o["achieved_prompt_tokens"] == full_pt_step1 for o in oj["offsets"]))
    shutil.rmtree(tmp)

    # 4. fail closed: tokenizer jumps by 3, target 1025 (1025 % 3 != 0 mod OVERHEAD) unreachable
    code, msg, tmp = run_core(core, 1025, prompts, "step3")
    check("unreachable target exits nonzero", code != 0)
    check("unreachable target named PROBE_INEXACT", msg.startswith("PROBE_INEXACT"), msg)
    check("unreachable target wrote no prompts.json",
          not os.path.exists(os.path.join(tmp, "pin", "prompts.json")))
    shutil.rmtree(tmp)

    # 5. fail closed: target above the full-prompt depth
    code, msg, tmp = run_core(core, full_pt_step1 + 1000, prompts, "step1")
    check("over-full target exits nonzero", code != 0)
    check("over-full target named PROBE_INEXACT", msg.startswith("PROBE_INEXACT"), msg)
    shutil.rmtree(tmp)

    if FAILURES:
        print("probe_search_exact_test: %d failure(s): %s" % (len(FAILURES), FAILURES))
        return 1
    print("probe_search_exact_test: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
