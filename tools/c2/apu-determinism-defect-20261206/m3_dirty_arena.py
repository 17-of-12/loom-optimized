#!/usr/bin/env python3
"""m3_dirty_arena.py — apu-determinism-defect-20261206 / M3 dirty-arena control.

Executes M3-PREREG-20261207.md (the pre-registration; read it first — this file decides nothing
that the pre-registration did not already fix). Shape, quoted there:

    3 reps of the graded prompt  ->  2 x ~60K high-entropy prefill  ->  3 more reps
    (condition PRE)                   (the pattern bytes)               (condition POST)

on ONE arm-B service incarnation, with the live deck, no restart. Observable per rep (A.5 #1):
sha256(reasoning + "\\n===REASONING===\\n" + content) plus completion_tokens, finish_reason and
cached_tokens. Rule M3-A / M3-B / M3-C: M3-PREREG-20261207.md §3.

Usage (run from venus; the service is reachable at 192.168.6.143:8402):

    python3 m3_dirty_arena.py                 # preflight -> run -> restore, all phases
    python3 m3_dirty_arena.py --only-pre 2    # partial rehearsal (writes to results/<runid>-pre)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))

DEFAULTS = {
    "url": "http://192.168.6.143:8402",
    "ssh": "austinsr@192.168.6.143",
    "model": "inkling-apu-pool64",
    "program": "/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom",
    "deck": "/home/austinsr/loom-decks/inkling-apu-pool64.json",
    "expect_program_sha": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3",
    "expect_deck_sha": "890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d",
}
PROMPTS_FIT = os.path.normpath(os.path.join(HERE, "..", "apu-determinism-20261203", "results",
                                            "prompts-fit.json"))
PROMPT_32K_SHA = "87a94251db5946e4b67c0dbec7a3fe5ab8cf681eaad8918ca147a418bcf16569"
FILL_PAYLOAD_SHA = "a652dbc476183b29710e4de63eb8aae10ac69150d49d804718cc5b627a17a847"

MAX_TOKENS = 256          # PLAN.md §3.2, fixed (M3-PREREG P4)
TEMPERATURE = 0           # PLAN.md §3.2, fixed
REQUEST_TIMEOUT_S = 900   # M3-PREREG P9


def now_utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def log(msg):
    print("[%s] %s" % (now_utc(), msg), flush=True)


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Driver:
    def __init__(self, a):
        self.a = a
        self.runid = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        self.out = os.path.join(HERE, "results", self.runid)
        os.makedirs(self.out, exist_ok=True)
        self.rows = []
        self.state = {}

    # ---------------------------------------------------------------- plumbing
    def ssh(self, cmd, timeout=60):
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
                            self.a["ssh"], cmd], capture_output=True, text=True,
                           timeout=timeout + 15)
        if r.returncode != 0:
            raise RuntimeError("ssh rc=%d %s: %s" % (r.returncode, cmd, r.stderr.strip()[:400]))
        return r.stdout.strip()

    def http(self, path, body=None, timeout=60):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.a["url"] + path, data=data,
                                     headers={"Content-Type": "application/json"},
                                     method="POST" if data is not None else "GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))

    def save(self, name, obj):
        with open(os.path.join(self.out, name), "w") as fh:
            json.dump(obj, fh, indent=1, sort_keys=True)

    def add_row(self, row):
        self.rows.append(row)
        with open(os.path.join(self.out, "rows.jsonl"), "a") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")

    # ---------------------------------------------------------------- preflight
    def preflight(self):
        pf = {"utc": now_utc(), "runid": self.runid, "url": self.a["url"],
              "ssh": self.a["ssh"]}
        pf["hostname"] = self.ssh("hostname")
        pf["program_sha_on_box"] = self.ssh("sha256sum %s" % self.a["program"]).split()[0]
        pf["deck_sha_on_box"] = self.ssh("sha256sum %s" % self.a["deck"]).split()[0]
        pf["prompt_32k_sha_local"] = sha256_text(self.prompt_text())
        st = self.http("/v1/status", timeout=30)
        m = (st.get("data") or [{}])[0]
        pf["registration"] = (m.get("loom") or {}).get("registration")
        pf["incarnation"] = (m.get("loom") or {}).get("incarnation")
        pf["context_length"] = m.get("context_length")
        pf["service_mainpid"] = self.ssh(
            "systemctl show loom-serve-apu.service -p MainPID --value")
        pf["units_active"] = self.ssh(
            "systemctl is-active loom-serve-apu.service loom-pool-guard-apu.service").split()
        pf["checks"] = {
            "hostname_is_strix_play": pf["hostname"] == "strix-play",
            "program_sha_matches_arm_B": pf["program_sha_on_box"] == self.a["expect_program_sha"],
            "deck_sha_matches_pin": pf["deck_sha_on_box"] == self.a["expect_deck_sha"],
            "prompt_sha_matches_pin": pf["prompt_32k_sha_local"] == PROMPT_32K_SHA,
            "registration_ready": pf["registration"] == "ready",
            "both_units_active": pf["units_active"] == ["active", "active"],
        }
        pf["ok"] = all(pf["checks"].values())
        self.state["preflight.json"] = pf
        self.save("preflight.json", pf)
        if not pf["ok"]:
            raise RuntimeError("preflight refused: %s"
                               % json.dumps({k: v for k, v in pf["checks"].items() if not v}))
        log("preflight ok host=%s program=%s… deck=%s… reg=%s mainpid=%s"
            % (pf["hostname"], pf["program_sha_on_box"][:8], pf["deck_sha_on_box"][:8],
               pf["registration"], pf["service_mainpid"]))
        return pf

    def live_program_sha(self):
        """G4: re-read before EVERY request (the det.py --phase run pattern)."""
        return self.ssh("sha256sum %s" % self.a["program"]).split()[0]

    # ---------------------------------------------------------------- prompts
    def prompt_text(self):
        if not hasattr(self, "_text"):
            with open(PROMPTS_FIT) as fh:
                d = json.load(fh)
            t = d["depths"]["32k"]["text"]
            if sha256_text(t) != PROMPT_32K_SHA:
                raise RuntimeError("32k prompt sha != pin")
            self._text = t
        return self._text

    def fill_content(self, cond):
        # M3-PREREG P5: "<tag> " + text32 + "\n\n" + text32 ; body payload sha a652dbc4…
        return "M3D-FILL-%s-%s %s" % (cond.upper(), self.runid,
                                      self.prompt_text() + "\n\n" + self.prompt_text())

    # ---------------------------------------------------------------- requests
    def stream_chat(self, content, session, max_tokens=MAX_TOKENS):
        body = {"model": self.a["model"], "messages": [{"role": "user", "content": content}],
                "max_tokens": max_tokens, "temperature": TEMPERATURE, "stream": True,
                "stream_options": {"include_usage": True}}
        req = urllib.request.Request(self.a["url"] + "/v1/chat/completions",
                                     data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json",
                                              "Accept": "text/event-stream",
                                              "X-Loom-Session": session})
        t0 = time.time()
        first, n, usage, finish = None, 0, None, None
        content_parts, reasoning = [], []
        try:
            for raw in urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S):
                s = raw.decode("utf-8", "replace").strip()
                if not s.startswith("data:"):
                    continue
                pl = s[5:].strip()
                if pl == "[DONE]":
                    break
                try:
                    d = json.loads(pl)
                except ValueError:
                    continue
                ch = (d.get("choices") or [{}])[0]
                dl = ch.get("delta") or {}
                c, r = dl.get("content"), dl.get("reasoning_content")
                if c:
                    content_parts.append(c)
                if r:
                    reasoning.append(r)
                if c or r:
                    if first is None:
                        first = time.time()
                    n += 1
                finish = ch.get("finish_reason") or finish
                if d.get("usage"):
                    u = d["usage"]
                    usage = {"prompt": u.get("prompt_tokens"),
                             "completion": u.get("completion_tokens"),
                             "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens")}
            t1 = time.time()
            ct, rt = "".join(content_parts), "".join(reasoning)
            return {"ok": True, "session": session, "ttft_s": round((first or t1) - t0, 3),
                    "wall_s": round(t1 - t0, 3), "chunks": n, "finish": finish,
                    "usage": usage, "content": ct, "reasoning": rt}
        except Exception as exc:  # a refused request is a result, not a crash
            ct, rt = "".join(content_parts), "".join(reasoning)
            return {"ok": False, "session": session, "ttft_s": None, "wall_s": round(time.time() - t0, 3),
                    "chunks": n, "finish": finish, "usage": None, "content": ct, "reasoning": rt,
                    "error": ("%s: %s" % (type(exc).__name__, exc))[:400]}

    def unary_chat(self, content, session, max_tokens=1):
        body = {"model": self.a["model"], "messages": [{"role": "user", "content": content}],
                "max_tokens": max_tokens, "temperature": TEMPERATURE, "stream": False}
        t0 = time.time()
        try:
            d = self.http("/v1/chat/completions", body, timeout=REQUEST_TIMEOUT_S)
            u = d.get("usage") or {}
            ch = (d.get("choices") or [{}])[0]
            msg = ch.get("message") or {}
            return {"ok": True, "session": session, "wall_s": round(time.time() - t0, 3),
                    "finish": ch.get("finish_reason"),
                    "usage": {"prompt": u.get("prompt_tokens"),
                              "completion": u.get("completion_tokens"),
                              "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens")},
                    "content": msg.get("content") or "", "reasoning": msg.get("reasoning_content") or ""}
        except Exception as exc:
            return {"ok": False, "session": session, "wall_s": round(time.time() - t0, 3),
                    "error": ("%s: %s" % (type(exc).__name__, exc))[:400]}

    # ---------------------------------------------------------------- one row
    def row(self, condition, slot, res, prompt_sha):
        ct, rt = res.get("content", ""), res.get("reasoning", "")
        r = {"utc": now_utc(), "runid": self.runid, "condition": condition, "slot": slot,
             "session": res.get("session"), "prompt_sha256": prompt_sha,
             "h_a5": (sha256_text(rt + "\n===REASONING===\n" + ct) if res.get("ok") else None),
             "h_det20261203": (sha256_text(ct + "\n===REASONING===\n" + rt) if res.get("ok") else None),
             "sha_reasoning": sha256_text(rt), "sha_content": sha256_text(ct),
             "len_reasoning": len(rt), "len_content": len(ct),
             "completion_tokens": (res.get("usage") or {}).get("completion"),
             "prompt_tokens": (res.get("usage") or {}).get("prompt"),
             "cached_tokens": (res.get("usage") or {}).get("cached"),
             "finish_reason": res.get("finish"), "ok": res.get("ok")}
        r.update({k: v for k, v in res.items()
                  if k in ("ttft_s", "wall_s", "chunks", "error", "usage")})
        self.add_row(r)
        log("%-4s %-5s ok=%s finish=%-6s completion=%-4s cached=%-6s len(r)=%-5d len(c)=%-4d h=%s"
            % (condition, slot, r["ok"], r["finish_reason"], r["completion_tokens"],
               r["cached_tokens"], r["len_reasoning"], r["len_content"],
               (r["h_a5"] or "")[:16]))
        return r

    # ---------------------------------------------------------------- run
    def run(self, only_pre=False):
        self.preflight()
        sha_pin = self.a["expect_program_sha"]

        def checked(condition, slot, res):
            live = self.live_program_sha()
            if live != sha_pin:
                raise RuntimeError("G4 program sha drift before %s/%s: %s" % (condition, slot, live))
            return self.row(condition, slot, res, sha256_text(self.prompt_text())
                            if condition != "FILL" else FILL_PAYLOAD_SHA)

        P, Q = [], []
        for i in (1, 2, 3):
            if only_pre and i > 1:
                break
            P.append(checked("PRE", "r%d" % i,
                             self.stream_chat(self.prompt_text(), "m3d-B-32k-pre-r%d" % i))["h_a5"])
        if not only_pre:
            for cond in ("A", "B"):
                checked("FILL", cond,
                        self.unary_chat(self.fill_content(cond), "m3d-B-fill-%s" % cond.lower()))
            for i in (1, 2, 3):
                Q.append(checked("POST", "r%d" % i,
                                 self.stream_chat(self.prompt_text(), "m3d-B-32k-post-r%d" % i))["h_a5"])
        self.summarize(P, Q, partial=only_pre)
        self.restore()

    def summarize(self, P, Q, partial=False):
        s = {"utc": now_utc(), "runid": self.runid, "partial": partial,
             "P_pre_hashes": P, "Q_post_hashes": Q,
             "distinct_pre": len({h for h in P if h}), "distinct_post": len({h for h in Q if h}),
             "overlap": sorted({h for h in P if h} & {h for h in Q if h})}
        if partial:
            s["rule"] = "not evaluated (rehearsal: PRE only)"
        else:
            guards = {}
            for r in self.rows:
                if r["condition"] in ("PRE", "POST"):
                    guards["%s/%s" % (r["condition"], r["slot"])] = {
                        "G1_reasoning_nonempty": r["len_reasoning"] > 0,
                        "G2_finish_present": bool(r["finish_reason"]),
                        "request_ok": r["ok"]}
            for r in self.rows:
                if r["condition"] == "FILL":
                    guards["FILL/%s" % r["slot"]] = {
                        "G3_fill_ok": r["ok"],
                        "G3_cached_zero": r["cached_tokens"] == 0,
                        "prompt_tokens": r["prompt_tokens"]}
            s["guards"] = guards
            guards_ok = all(v.get("G1_reasoning_nonempty", True) and
                            v.get("G2_finish_present", True) and
                            v.get("request_ok", True) and
                            v.get("G3_cached_zero", True) for v in guards.values())
            s["guards_ok"] = guards_ok
            setP, setQ = {h for h in P if h}, {h for h in Q if h}
            if not guards_ok:
                s["rule"] = "M3-C (a guard tripped; see guards)"
            elif not (setP & setQ):
                s["rule"] = "M3-A  (P ∩ Q empty -> M3 CONFIRMED)"
            elif setP == setQ:
                s["rule"] = "M3-B  (Q == P -> M3 REFUTED)"
            else:
                s["rule"] = "M3-C  (partial overlap %d/3 -> UNDETERMINED)" % len(setP & setQ)
        self.save("summary.json", s)
        log("summary %s" % json.dumps({k: s[k] for k in ("rule", "distinct_pre", "distinct_post")
                                       if k in s}))

    def restore(self):
        r = {"utc": now_utc(), "runid": self.runid}
        r["program_sha_on_box"] = self.ssh("sha256sum %s" % self.a["program"]).split()[0]
        r["deck_sha_on_box"] = self.ssh("sha256sum %s" % self.a["deck"]).split()[0]
        r["service_mainpid"] = self.ssh("systemctl show loom-serve-apu.service -p MainPID --value")
        r["units_active"] = self.ssh(
            "systemctl is-active loom-serve-apu.service loom-pool-guard-apu.service").split()
        r["models"] = [m.get("id") for m in (self.http("/v1/models", timeout=30).get("data") or [])]
        probe = self.unary_chat("What is 17 x 23? Reply with only the number.",
                                "m3d-restore-probe", max_tokens=64)
        r["completion_probe"] = {"ok": probe.get("ok"),
                                 "text": (probe.get("content") or "")[:120].strip()}
        st = self.http("/v1/status", timeout=30)
        m = (st.get("data") or [{}])[0]
        r["registration"] = (m.get("loom") or {}).get("registration")
        r["checks"] = {
            "program_is_arm_B": r["program_sha_on_box"] == self.a["expect_program_sha"],
            "deck_unchanged": r["deck_sha_on_box"] == self.a["expect_deck_sha"],
            "service_never_restarted": (r["service_mainpid"] ==
                                        self.state.get("preflight.json", {}).get("service_mainpid")),
            "registration_ready": r["registration"] == "ready",
            "models_non_empty": bool(r["models"]),
            "both_units_active": r["units_active"] == ["active", "active"],
        }
        r["ok"] = all(r["checks"].values())
        self.save("restore.json", r)
        log("restore ok=%s program=%s… mainpid=%s probe=%r"
            % (r["ok"], r["program_sha_on_box"][:8], r["service_mainpid"],
               r["completion_probe"]["text"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=DEFAULTS["url"])
    ap.add_argument("--ssh", default=DEFAULTS["ssh"])
    ap.add_argument("--model", default=DEFAULTS["model"])
    ap.add_argument("--program", default=DEFAULTS["program"])
    ap.add_argument("--deck", default=DEFAULTS["deck"])
    ap.add_argument("--expect-program-sha", default=DEFAULTS["expect_program_sha"])
    ap.add_argument("--expect-deck-sha", default=DEFAULTS["expect_deck_sha"])
    ap.add_argument("--only-pre", type=int, default=0,
                    help="rehearsal: fire N PRE reps (1..3), no fill, no POST, rule not evaluated")
    a = vars(ap.parse_args())
    d = Driver(a)
    try:
        d.run(only_pre=bool(a["only_pre"]))
    except Exception as exc:
        log("ABORT %s" % exc)
        if d.rows:
            d.summarize([r["h_a5"] for r in d.rows if r["condition"] == "PRE"],
                        [r["h_a5"] for r in d.rows if r["condition"] == "POST"],
                        partial=not any(r["condition"] == "POST" and r["ok"] for r in d.rows))
        sys.exit(1)


if __name__ == "__main__":
    main()
