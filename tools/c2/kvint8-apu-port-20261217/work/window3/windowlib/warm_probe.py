#!/usr/bin/env python3
"""warm_probe.py — the ONE warm-probe readiness preflight every timing window calls (W20-C).

The defect this closes (tools/c2/refbase-20261215/w19c-prefill-gap/REPORT.md): a ~6.6 s "host
gap" in TTFT was decomposed, and 89% of it (~5.95 s, spent BEFORE the first dispatch record —
capture record #0 is `g_prep_q8_0_q4_0`) is ONE-TIME first-request parameter activation, the
driver bringing the 17 384 951 808 B primary parameter set active. That cost appears ONLY in
windows that never served a completion before measuring (they polled /v1/models or /v1/status
only, or omitted the check entirely: profwin, W17-A phase P). Windows that do serve a completion
probe first measure TTFT 30.77-31.24 s against 30.555 s of device busy — 98-99% device-bound —
and the reference number they compared against (29.84 s) is a warm 3-session figure. So a cold
TTFT and a warm TTFT are different measurements; pooling them is the error W19-C was filed for.

The readiness helpers that already exist, and the part of the job each one leaves undone:

| helper | does | does not |
|---|---|---|
| `registration_poll.py` (this dir) | wait for `registration == ready`, fail fast on `failed`/`refused` | say anything about whether the parameters were ever activated |
| `lean-kernel/scripts/casper-serve-ready.sh` | poll registration, list models, run one real completion | record anything, report warm/cold, or run off that host |
| `tools/serve_deck.sh --probe-only`, `spanwin_*.py --phase probe` | serve → poll → one completion → restore → write a record | parse the activation state (and the casper-family drivers omit it: profwin) |
| `w6a_workload.py`, W10-A / W18-A soak drivers | a completion check inside their own driver | share one implementation or emit a comparable receipt |

The contract, on top of C1/C2/C3 of docs/WINDOW-LOAD-REHEARSAL.md:

**C4. Warm-probe before you measure, and record which state you measured.** A timing window's
preflight calls this helper and its receipt is the evidence that `parameters.primary.active` went
false→true BEFORE the first measured round; the window's records then carry `warm: true|false`
(and `activation_forced`). A cold TTFT is not comparable to a warm TTFT — 6.6 s of the difference
is activation, not host latency — so a number published without the field is unqualified.

Usage:
  warm_probe.py --mode live [options]                  # real service
  warm_probe.py --mode status-json --status-before F --status-after F
                 [--probe-rc N] [--probe-response F]   # dry run on saved /v1/status bodies
  warm_probe.py --selftest                             # offline, no network, exit 0 on success

  --mode            live (default) | status-json (offline replay of saved status bodies)
  --url             service base URL (default http://127.0.0.1:8402)                 [live]
  --model MODEL | --model-any          model entry to probe (default: the first one)
  --timeout S --interval S             forwarded to the registration poll (default 900 / 3)
  --prompt TEXT --max-tokens N --temperature F
                    the deterministic probe: "Reply with exactly: READY", 8 tokens out,
                    temperature 0 — the same prompt casper-serve-ready.sh uses, so both helpers
                    agree on what "this service answers" means                        [live]
  --endpoint PATH                      override the probe endpoint (default: the model entry's
                    own `loom.endpoint`, else /v1/chat/completions)                   [live]
  --probe-timeout S                    timeout of the completion call (default 120)   [live]
  --status-before F --status-after F   saved /v1/status bodies to parse         [status-json]
  --probe-rc N --probe-response F      replayed probe outcome for a dry run (default rc 0)
  --allow-cold                         exit 0 even when activation is unprovable
  --out PATH                           write the receipt here (also printed to stdout)
  --repo-root PATH                     repo root for --selftest fixtures (default: derived)
  --poller PATH                        path of registration_poll.py (default: next to this file)

Exit codes — named, so a driver branches on the reason, not just on 0/1:
  0   WARM                  registration ready, the probe served, the model is active
                            (variants: WARM-VIA-PROBE — no parameters block in this build;
                             NOT-WARM-ALLOWED — --allow-cold on a service that stayed cold)
  1   REGISTRATION-TIMEOUT  the poller timed out on a non-terminal state   (inherited rc 1)
  2   USAGE                 bad argument combination
  3   PROBE-FAILED          ready, but the completion failed (non-2xx / empty content)
  4   NOT-WARM              the probe served yet parameters.primary.active is still false
  5   BAD-STATUS            a status body is unreadable/unparsable or names no such model
  6   MISSING-POLLER        registration_poll.py is not where this file says it is
  10  REGISTRATION-TERMINAL `failed`/`refused`                              (inherited rc 10)

Stdlib-only and dependency-free like every windowlib tool: one file, the system python3 on
strix-play, casper or a worktree. The registration verdict is never re-implemented here (C3) —
live mode shells out to `registration_poll.py` and captures its rc plus its verbatim error block
into the receipt, status-json mode imports its `verdict()`/`model_entry()`/`paste_error_block()`
to read a saved body.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

try:  # the single implementation of the registration verdict (docs/WINDOW-LOAD-REHEARSAL.md C3)
    from registration_poll import model_entry, paste_error_block, verdict
except Exception as exc:  # noqa: BLE001 — a driver whose poller is missing aborts by design
    sys.stderr.write("warm_probe: MISSING-POLLER — cannot import registration_poll.py next to "
                     "%s: %s\n" % (os.path.abspath(__file__), exc))
    sys.exit(6)

REPO_ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
# The two saved /v1/status bodies the selftest parses: registered-but-inactive, and active.
EXAMPLE_STATUSES = {
    "inactive": "tools/c2/apu192k-20261203/attempts/attempt2/status-SMK-B.json",
    "active": "tools/c2/refbase-20261215/w18a-deck-deploy/evidence/casper-work/status_soak_r1.json",
}

EXIT_OK, EXIT_REG_TIMEOUT, EXIT_USAGE, EXIT_PROBE_FAILED = 0, 1, 2, 3
EXIT_NOT_WARM, EXIT_BAD_STATUS, EXIT_NO_POLLER, EXIT_REG_TERMINAL = 4, 5, 6, 10
TERMINAL = ("failed", "refused")

DEFAULT_URL = "http://127.0.0.1:8402"
DEFAULT_PROMPT = "Reply with exactly: READY"
DEFAULT_MAX_TOKENS = 8
DEFAULT_ENDPOINT = "/v1/chat/completions"

RECEIPT_FIELDS = ("ready", "warm", "activation_forced", "status_before", "status_after",
                  "probe_rc", "elapsed")


def utcnow():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


class StatusError(Exception):
    """A status body we cannot use: unreadable, unparsable, or naming no such model."""


# --------------------------------------------------------------------------- status parsing


def read_status_file(path):
    """(doc, raw) from a saved /v1/status body; StatusError if it is not one."""
    try:
        with open(path, "r") as fh:
            raw = fh.read()
    except OSError as exc:
        raise StatusError("unreadable: %s: %s" % (path, exc))
    try:
        return json.loads(raw), raw
    except ValueError as exc:
        raise StatusError("unparsable: %s: %s" % (path, exc))


def fetch_status_raw(url, timeout=10):
    """One live GET /v1/status -> (doc_or_None, raw, error). Never raises."""
    try:
        with urllib.request.urlopen(urllib.request.Request(
                url.rstrip("/") + "/v1/status", headers={"Accept": "application/json"}),
                timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001 — an unreachable service is a result, not a crash
        return None, "", "%s: %s" % (type(exc).__name__, exc)
    try:
        return json.loads(raw), raw, None
    except ValueError as exc:
        return None, raw, "unparseable body: %s" % exc


def activation_facts(doc, model=None, source="", raw=None):
    """Every activation field /v1/status exposes about one model, as one dict.

    Field set is exactly the W19-C list: `registration`, `preparation_duration_ns`,
    `parameter_operation`, `parameters.primary.{phase,active,pinned,backing,activations,
    deactivations,pins,admission.{waiting,count,duration_seconds,age_seconds},reserved_bytes,
    committed_bytes,pending_bytes,releasing_bytes}`, `status.{phase,queued_requests,
    active_requests,admission,held_requests,tokenizer_requests}` and server `held_requests`.
    A key the build does not publish is recorded as null, never guessed: a future serve that
    renames a field shows up as `"active": null` instead of a silent False.
    """
    entry, mid = model_entry(doc, model)
    if entry is None:
        raise StatusError("model-not-found: %r is not in this /v1/status body"
                          % (model if model else "<first model>"))
    loom = entry.get("loom") or {}
    primary = loom.get("parameters", {}).get("primary") if isinstance(loom.get("parameters"),
                                                                      dict) else None
    facts = {
        "source": source,
        "model_id": mid,
        "registration": loom.get("registration"),
        "preparation_duration_ns": loom.get("preparation_duration_ns"),
        "parameter_operation": loom.get("parameter_operation"),
        "has_parameters_block": isinstance(primary, dict),
        "active": None,
        "activations": None,
        "deactivations": None,
        "pins": None,
        "pinned": None,
        "backing": None,
        "phase": None,
        "reserved_bytes": None,
        "committed_bytes": None,
        "pending_bytes": None,
        "releasing_bytes": None,
        "admission": {"waiting": None, "count": None, "duration_seconds": None,
                      "age_seconds": None},
        "status_phase": None,
        "queued_requests": None,
        "active_requests": None,
        "request_admission": None,
        "held_requests": None,
        "tokenizer_requests": None,
        "server_held_requests": None,
        "raw_sha256": sha256_text(raw) if raw is not None else None,
    }
    if isinstance(primary, dict):
        adm = primary.get("admission")
        adm = adm if isinstance(adm, dict) else {}
        facts.update({
            "active": primary.get("active"),
            "activations": primary.get("activations"),
            "deactivations": primary.get("deactivations"),
            "pins": primary.get("pins"),
            "pinned": primary.get("pinned"),
            "backing": primary.get("backing"),
            "phase": primary.get("phase"),
            "reserved_bytes": primary.get("reserved_bytes"),
            "committed_bytes": primary.get("committed_bytes"),
            "pending_bytes": primary.get("pending_bytes"),
            "releasing_bytes": primary.get("releasing_bytes"),
            "admission": {k: adm.get(k) for k in
                          ("waiting", "count", "duration_seconds", "age_seconds")},
        })
    srv = loom.get("status")  # entry['status'] is the per-model request queue
    if isinstance(srv, dict):
        facts.update({
            "status_phase": srv.get("phase"),
            "queued_requests": srv.get("queued_requests"),
            "active_requests": srv.get("active_requests"),
            "request_admission": srv.get("admission"),
            "held_requests": srv.get("held_requests"),
            "tokenizer_requests": srv.get("tokenizer_requests"),
        })
    server = (doc or {}).get("server")
    if isinstance(server, dict):
        facts["server_held_requests"] = server.get("held_requests")
    return facts


def error_block_text(entry):
    """The poller's own verbatim error block, captured as text (no re-implementation)."""
    if entry is None:
        return None
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        paste_error_block(entry)
    return buf.getvalue()


def snapshot(doc, raw, model, source):
    """(state, entry, facts) from a status body; StatusError if it names no usable model.

    `state` is registration_poll's own verdict word: ready|failed|refused|pending|missing.
    """
    state, entry, mid = verdict(doc, model)
    if entry is None:
        raise StatusError("model-not-found (%s): %s"
                          % (source, model if model else "<first model>"))
    return state, entry, activation_facts(doc, mid, source=source, raw=raw)


# --------------------------------------------------------------------------- the probe


def resolve_endpoint(args, entry):
    """Where the probe goes: explicit --endpoint, else the model's own declared endpoint."""
    if args.endpoint:
        return args.endpoint
    ep = ((entry or {}).get("loom") or {}).get("endpoint")
    if isinstance(ep, str) and ep.startswith("/"):
        return ep
    return DEFAULT_ENDPOINT


def probe_body(args, endpoint, model):
    """The deterministic minimal completion: same prompt as casper-serve-ready.sh, 8 tokens out,
    temperature 0 (greedy) — reproducible on any tier, and cheap enough to run before every window."""
    if "embeddings" in endpoint:
        return {"model": model, "input": args.prompt}
    return {"model": model,
            "messages": [{"role": "user", "content": args.prompt}],
            "max_tokens": args.max_tokens,
            "temperature": args.temperature}


def completion_text(doc):
    """The completion text of a chat/completions, completions or embeddings response."""
    if not isinstance(doc, dict):
        return None
    choices = doc.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        c0 = choices[0]
        msg = c0.get("message") if isinstance(c0.get("message"), dict) else {}
        if isinstance(msg.get("content"), str):
            return msg["content"].strip()
        if isinstance(c0.get("text"), str):
            return c0["text"].strip()
        return None
    if isinstance(doc.get("data"), list) and doc["data"]:
        return "<embedding>"
    return None


def post_completion(url, endpoint, body, timeout):
    """POST the probe -> (rc, raw, doc_or_None, error). rc 0 means HTTP 2xx."""
    req = urllib.request.Request(url.rstrip("/") + endpoint,
                                 data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "application/json"},
                                 method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return 0, raw, _try_json(raw), None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace") if exc.fp else ""
        return exc.code, raw, _try_json(raw), "HTTP %s" % exc.code
    except Exception as exc:  # noqa: BLE001 — a refused connection is a probe outcome
        return 1, "", None, "%s: %s" % (type(exc).__name__, exc)


def _try_json(raw):
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return None


# --------------------------------------------------------------------------- the poller call


def delegate_poll(poller, url, model, timeout, interval, status_file=None):
    """Ask registration_poll.py for the verdict; return (rc, output).

    Live mode runs the real CLI, so the fail-fast contract, the terminal-rejection exit 10 and the
    verbatim error block all come from the one implementation. status-json mode uses the poller's
    own offline replay path (`--status-file`), which runs the identical verdict logic on a saved
    body — so a dry run proves the real call path, not a parallel copy of it.
    """
    cmd = [sys.executable, poller, "--url", url,
           "--timeout", str(timeout), "--interval", str(interval)]
    cmd += ["--model", model] if model else ["--model-any"]
    if status_file:
        cmd += ["--status-file", status_file]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return proc.returncode, (proc.stdout + proc.stderr).strip()


# --------------------------------------------------------------------------- verdict


def classify(state, poll_rc, before, after, probe_ok, allow_cold):
    """(verdict, exit_code) — the named outcome, per the table in the module docstring.

    The status body's own `registration` word wins over the poller's rc whenever we have a body:
    a body that names no such model is BAD-STATUS (5), a body stuck in `pending` is
    REGISTRATION-TIMEOUT (1), and only a service that answered nothing at all is judged by the
    poller's rc alone.
    """
    if state in TERMINAL or poll_rc == EXIT_REG_TERMINAL:
        return "REGISTRATION-TERMINAL", EXIT_REG_TERMINAL
    if state is None:  # no usable status body: fall back to what the poller reported
        if poll_rc == EXIT_USAGE:
            return "USAGE", EXIT_USAGE
        if poll_rc == EXIT_OK:
            return "BAD-STATUS", EXIT_BAD_STATUS
        if poll_rc == EXIT_NO_POLLER:
            return "MISSING-POLLER", EXIT_NO_POLLER
        return "REGISTRATION-TIMEOUT", EXIT_REG_TIMEOUT
    if state == "missing":
        return "BAD-STATUS", EXIT_BAD_STATUS
    if state != "ready":
        return "REGISTRATION-TIMEOUT", EXIT_REG_TIMEOUT
    if not probe_ok:
        return "PROBE-FAILED", EXIT_PROBE_FAILED
    if after is None:
        return "BAD-STATUS", EXIT_BAD_STATUS
    if not after["has_parameters_block"] or after["active"] is None:
        # Older serve builds publish no parameters block: the served completion is then the only
        # residency proof there is, so we say WARM-VIA-PROBE and never claim activation.
        return "WARM-VIA-PROBE", EXIT_OK
    if after["active"] is True:
        return "WARM", EXIT_OK
    return ("NOT-WARM-ALLOWED" if allow_cold else "NOT-WARM",
            EXIT_OK if allow_cold else EXIT_NOT_WARM)


def make_receipt(mode, url, model_requested, model_resolved, state, poll_rc, poll_output,
                 before, after, probe_rc, probe_detail, elapsed, allow_cold, code, verdict_name,
                 error_block=None):
    """The receipt a window record cites. The field set is the contract in WARM-PROBE.md §4."""
    warm = verdict_name in ("WARM", "WARM-VIA-PROBE")
    return {
        "tool": "warm_probe.py",
        "schema": "warm-probe/1",
        "utc": utcnow(),
        "mode": mode,
        "url": url,
        "model_requested": model_requested,
        "model_id": model_resolved,
        "registration": state,
        "registration_rc": poll_rc,
        "registration_output_head": (poll_output or "")[:1200],
        "verdict": verdict_name,
        "exit_code": code,
        "ready": bool(state == "ready"),
        "warm": bool(warm),
        "activation_forced": bool(
            before is not None and after is not None
            and before.get("has_parameters_block") and after.get("has_parameters_block")
            and before.get("active") is False and after.get("active") is True),
        "status_before": before,
        "status_after": after,
        "error_block": error_block,
        "probe_rc": probe_rc,
        "probe": probe_detail,
        "elapsed": round(elapsed, 3),
        "allow_cold": bool(allow_cold),
    }


# --------------------------------------------------------------------------- modes


def run_live(args, poller):
    """Poll registration (delegated) -> status snapshot -> deterministic probe -> status snapshot."""
    t0 = time.monotonic()
    poll_rc, poll_out = delegate_poll(poller, args.url, args.model, args.timeout, args.interval)
    doc, raw, err = fetch_status_raw(args.url)
    state, entry, before = (None, None, None)
    if doc is not None:
        try:
            state, entry, before = snapshot(doc, raw, args.model, "live:/v1/status post-poll")
        except StatusError as exc:
            state, entry, before = "missing", None, None
            poll_out = "%s\n(poll: %s)" % (exc, poll_out)
    model = args.model or (entry or {}).get("id") or (before or {}).get("model_id")
    if state not in ("ready",):
        # Nothing to probe: the poller already named why (terminal rejection or timeout).
        detail = {"skipped": "registration=%s (poll rc %s)" % (state, poll_rc), "rc": None}
        name, code = classify(state, poll_rc, before, None, False, args.allow_cold)
        return code, make_receipt("live", args.url, args.model, (entry or {}).get("id"), state,
                                  poll_rc, poll_out, before, None, None, detail,
                                  time.monotonic() - t0, args.allow_cold, code, name,
                                  error_block=error_block_text(entry))
    endpoint = resolve_endpoint(args, entry)
    tp = time.monotonic()
    p_rc, p_raw, p_doc, p_err = post_completion(args.url, endpoint,
                                                probe_body(args, endpoint, model),
                                                args.probe_timeout)
    probe_elapsed = time.monotonic() - tp
    text = completion_text(p_doc)
    probe_ok = p_rc == 0 and (text is not None or "embeddings" in endpoint)
    doc2, raw2, _ = fetch_status_raw(args.url)
    after = None
    if doc2 is not None:
        try:
            _, _, after = snapshot(doc2, raw2, model, "live:/v1/status post-probe")
        except StatusError:
            after = None
    detail = {"rc": p_rc, "endpoint": endpoint, "error": p_err,
              "content": (text or "")[:200], "response_head": p_raw[:400],
              "prompt": args.prompt, "max_tokens": args.max_tokens,
              "temperature": args.temperature, "elapsed_s": round(probe_elapsed, 3)}
    name, code = classify("ready", poll_rc, before, after, probe_ok, args.allow_cold)
    return code, make_receipt("live", args.url, args.model, model, "ready", poll_rc, poll_out,
                              before, after, p_rc, detail, time.monotonic() - t0,
                              args.allow_cold, code, name, error_block=error_block_text(entry))


def run_status_json(args, poller):
    """Dry run: parse two saved /v1/status bodies plus an optional saved probe response."""
    t0 = time.monotonic()
    before_doc, before_raw = read_status_file(args.status_before)
    after_doc, after_raw = read_status_file(args.status_after)
    # Readiness comes from the poller's own offline replay path, not from a local re-read.
    poll_rc, poll_out = delegate_poll(poller, args.url, args.model, args.timeout,
                                      args.interval, status_file=args.status_before)
    state, entry, before = snapshot(before_doc, before_raw, args.model,
                                    "file:%s" % args.status_before)
    model = args.model or entry.get("id")
    _, _, after = snapshot(after_doc, after_raw, args.model, "file:%s" % args.status_after)
    if args.probe_response:
        with open(args.probe_response) as fh:
            p_raw = fh.read()
        text = completion_text(_try_json(p_raw))
        probe_ok = bool(text) and args.probe_rc == 0
        detail = {"rc": args.probe_rc, "source": "file:%s" % args.probe_response,
                  "content": (text or "")[:200], "elapsed_s": None}
    else:  # no recorded probe body: a dry run trusts --probe-rc (default 0) and says so
        probe_ok = args.probe_rc == 0
        detail = {"rc": args.probe_rc, "source": "assumed (--probe-rc, no --probe-response)"}
    name, code = classify(state, poll_rc, before, after, probe_ok, args.allow_cold)
    return code, make_receipt("status-json", args.url, args.model, model, state, poll_rc,
                              poll_out, before, after, args.probe_rc, detail,
                              time.monotonic() - t0, args.allow_cold, code, name,
                              error_block=error_block_text(entry))


# --------------------------------------------------------------------------- selftest


def selftest(repo_root):
    """Offline proof — no network. Every case runs the real CLI via --mode status-json and reads
    the receipt back from --out, so the assertion covers the file on disk, not just stdout."""
    missing = [(k, os.path.join(repo_root, p)) for k, p in EXAMPLE_STATUSES.items()
               if not os.path.isfile(os.path.join(repo_root, p))]
    if missing:
        for kind, path in missing:
            sys.stderr.write("selftest FAIL: missing %s fixture %s "
                             "(pass --repo-root)\n" % (kind, path))
        return 1
    inactive = os.path.join(repo_root, EXAMPLE_STATUSES["inactive"])
    active = os.path.join(repo_root, EXAMPLE_STATUSES["active"])
    script = os.path.abspath(__file__)
    tmp = tempfile.mkdtemp(prefix="warm_probe_selftest.")

    def write_json(name, obj):
        path = os.path.join(tmp, name)
        with open(path, "w") as fh:
            json.dump(obj, fh)
        return path

    # synthetic fixture: the active example, registration flipped to `failed` + an error block
    failed_doc = json.loads(open(active).read())
    failed_doc["data"][0]["loom"]["registration"] = "failed"
    failed_doc["data"][0]["loom"]["error"] = {
        "code": 12,
        "message": "source operation 'buffer.alloca.init' is not representable in a portable "
                   "command schedule"}
    failed_path = write_json("status-failed.json", failed_doc)
    bad_path = os.path.join(tmp, "status-bad.json")
    with open(bad_path, "w") as fh:
        fh.write("{ not json")
    probe_ok_path = write_json("probe-ok.json", {
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "READY"},
                     "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 8, "completion_tokens": 8, "total_tokens": 16}})
    probe_empty_path = write_json("probe-empty.json",
                                  {"choices": [{"index": 0,
                                                "message": {"role": "assistant",
                                                            "content": ""}}]})
    embed_path = write_json("probe-embeddings.json",
                            {"data": [{"embedding": [0.0, 0.0]}], "object": "list"})

    def run(extra, want_rc, name, want_fields=None):
        out = os.path.join(tmp, "receipt-%s.json" % name)
        proc = subprocess.run([sys.executable, script] + list(extra) + ["--out", out],
                              capture_output=True, text=True)
        if proc.returncode != want_rc:
            return ["%s: rc want %d got %d (%s)" % (name, want_rc, proc.returncode,
                                                    (proc.stdout or proc.stderr)[:300])]
        if not os.path.isfile(out):
            return ["%s: no receipt written at %s" % (name, out)]
        try:
            receipt = json.load(open(out))
        except ValueError as exc:
            return ["%s: receipt unparsable: %s" % (name, exc)]
        absent = [f for f in RECEIPT_FIELDS if f not in receipt]
        if absent:
            return ["%s: receipt missing fields %s" % (name, absent)]
        for key, want in (want_fields or {}).items():
            got = json.dumps(receipt.get(key), sort_keys=True)
            if got != json.dumps(want, sort_keys=True):
                return ["%s: %s want %s got %s" % (name, key,
                                                   json.dumps(want, sort_keys=True)[:160],
                                                   got[:160])]
        if receipt != json.loads(proc.stdout):
            return ["%s: stdout receipt differs from the file on disk" % name]
        return []

    base = ["--mode", "status-json"]
    cases = [
        ("inactive-then-active",  # the W19-C case: activation forced by the probe
         base + ["--status-before", inactive, "--status-after", active], EXIT_OK,
         {"verdict": "WARM", "ready": True, "warm": True, "activation_forced": True,
          "probe_rc": 0, "registration": "ready", "mode": "status-json"}),
        ("active-then-active",    # already warm: the probe proves it, forces nothing
         base + ["--status-before", active, "--status-after", active], EXIT_OK,
         {"verdict": "WARM", "warm": True, "activation_forced": False}),
        ("inactive-then-inactive",  # cold: not comparable to a warm number
         base + ["--status-before", inactive, "--status-after", inactive], EXIT_NOT_WARM,
         {"verdict": "NOT-WARM", "warm": False, "activation_forced": False}),
        ("inactive-then-inactive-allow-cold",
         base + ["--status-before", inactive, "--status-after", inactive, "--allow-cold"],
         EXIT_OK, {"verdict": "NOT-WARM-ALLOWED", "warm": False}),
        ("registration-failed",    # terminal: the poller's rc 10 is inherited, error kept
         base + ["--status-before", failed_path, "--status-after", active], EXIT_REG_TERMINAL,
         {"ready": False, "warm": False, "verdict": "REGISTRATION-TERMINAL"}),
        ("probe-failed",
         base + ["--status-before", active, "--status-after", active, "--probe-rc", "500"],
         EXIT_PROBE_FAILED, {"verdict": "PROBE-FAILED", "probe_rc": 500, "warm": False}),
        ("probe-empty-content",
         base + ["--status-before", active, "--status-after", active,
                 "--probe-response", probe_empty_path], EXIT_PROBE_FAILED,
         {"verdict": "PROBE-FAILED", "probe_rc": 0}),
        ("probe-body-parsed",
         base + ["--status-before", active, "--status-after", active,
                 "--probe-response", probe_ok_path], EXIT_OK,
         {"verdict": "WARM", "probe_rc": 0,
          "probe": {"rc": 0, "source": "file:%s" % probe_ok_path, "content": "READY",
                    "elapsed_s": None}}),
        ("probe-body-parsed-explicit-model",  # --model pins which entry the receipt describes
         base + ["--status-before", active, "--status-after", active,
                 "--model", "inkling-4x192k-agent"], EXIT_OK,
         {"verdict": "WARM", "model_id": "inkling-4x192k-agent", "model_requested":
          "inkling-4x192k-agent"}),
        ("probe-body-embeddings",
         base + ["--status-before", active, "--status-after", active,
                 "--probe-response", embed_path], EXIT_OK,
         {"probe": {"rc": 0, "source": "file:%s" % embed_path, "content": "<embedding>",
                   "elapsed_s": None}}),
        ("model-mismatch",
         base + ["--status-before", active, "--status-after", active,
                 "--model", "no-such-model"], EXIT_BAD_STATUS, None),
        ("unparsable-status",
         base + ["--status-before", bad_path, "--status-after", active], EXIT_BAD_STATUS, None),
        ("missing-status-after", ["--mode", "status-json", "--status-before", active],
         EXIT_USAGE, None),
        ("live-flags-in-status-json",
         base + ["--status-before", active, "--status-after", active, "--prompt", "hi"],
         EXIT_USAGE, None),
        ("model-and-model-any",
         ["--mode", "status-json", "--status-before", active, "--status-after", active,
          "--model", "x", "--model-any"], EXIT_USAGE, None),
        ("missing-poller",
         base + ["--status-before", active, "--status-after", active,
                 "--poller", os.path.join(tmp, "absent-registration_poll.py")],
         EXIT_NO_POLLER, None),
    ]
    failures = []
    for name, extra, want_rc, want_fields in cases:
        failures += run(extra, want_rc, name, want_fields)

    # the parsed field VALUES, from the two real fixtures (not merely the classification)
    out = os.path.join(tmp, "receipt-fields.json")
    subprocess.run([sys.executable, script, "--mode", "status-json",
                    "--status-before", inactive, "--status-after", active, "--out", out],
                   capture_output=True, text=True)
    rec = json.load(open(out))
    checks = [
        ("status_before.model_id", rec["status_before"]["model_id"], "b192-int8"),
        ("status_before.registration", rec["status_before"]["registration"], "ready"),
        ("status_before.active", rec["status_before"]["active"], False),
        ("status_before.activations", rec["status_before"]["activations"], 0),
        ("status_before.committed_bytes", rec["status_before"]["committed_bytes"], 0),
        ("status_before.reserved_bytes", rec["status_before"]["reserved_bytes"], 17384951808),
        ("status_before.has_parameters_block", rec["status_before"]["has_parameters_block"],
         True),
        ("status_after.model_id", rec["status_after"]["model_id"], "inkling-4x192k-agent"),
        ("status_after.active", rec["status_after"]["active"], True),
        ("status_after.activations", rec["status_after"]["activations"], 1),
        ("status_after.deactivations", rec["status_after"]["deactivations"], 0),
        ("status_after.pinned", rec["status_after"]["pinned"], True),
        ("status_after.committed_bytes", rec["status_after"]["committed_bytes"], 17384951808),
        ("status_after.reserved_bytes", rec["status_after"]["reserved_bytes"], 17384951808),
        ("status_after.admission", rec["status_after"]["admission"],
         {"waiting": False, "count": 0, "duration_seconds": 0.0, "age_seconds": 0.0}),
        ("status_after.held_requests", rec["status_after"]["held_requests"], 0),
        ("status_after.tokenizer_requests", rec["status_after"]["tokenizer_requests"], 0),
        ("status_after.server_held_requests", rec["status_after"]["server_held_requests"], 0),
        ("status_after.request_admission", rec["status_after"]["request_admission"], "open"),
        ("status_after.status_phase", rec["status_after"]["status_phase"], "idle"),
        ("status_before.preparation_duration_ns",
         rec["status_before"]["preparation_duration_ns"], 6139698975),
        ("status_after.preparation_duration_ns",
         rec["status_after"]["preparation_duration_ns"], 4863984167),
    ]
    for name, got, want in checks:
        if got != want:
            failures.append("field %s: want %r got %r" % (name, want, got))

    # a build with no parameters block must not be reported as active: WARM-VIA-PROBE path
    noparam_path = write_json("status-noparams.json", {"object": "list",
                                                       "data": [{"id": "x", "loom":
                                                                 {"registration": "ready",
                                                                  "endpoint":
                                                                  "/v1/chat/completions"}}]})
    failures += run(base + ["--status-before", noparam_path, "--status-after", noparam_path],
                    EXIT_OK, "no-params-block",
                    {"verdict": "WARM-VIA-PROBE", "warm": True, "activation_forced": False})

    shutil.rmtree(tmp, ignore_errors=True)
    if failures:
        for line in failures:
            sys.stderr.write("selftest FAIL: %s\n" % line)
        return 1
    print("ALL EXPECTATIONS MET (%d CLI cases, %d field checks)"
          % (len(cases) + 1, len(checks)))
    return 0


# --------------------------------------------------------------------------- main


def emit(args, receipt):
    """Print the receipt and, when --out is given, write it (the artifact the window cites)."""
    text = json.dumps(receipt, indent=1, sort_keys=True)
    if args.out:
        with open(args.out, "w") as fh:
            fh.write(text + "\n")
    print(text)
    return text


def emit_and_exit(args, receipt, code):
    emit(args, receipt)
    return code


def build_parser():
    ap = argparse.ArgumentParser(
        prog="warm_probe.py",
        description="Warm-probe readiness preflight: wait for registration, force parameter "
                    "activation with one deterministic completion, capture /v1/status on both "
                    "sides and emit a receipt a window record can cite "
                    "(see WARM-PROBE.md, tools/c2/refbase-20261215/w19c-prefill-gap/REPORT.md).")
    ap.add_argument("--mode", choices=["live", "status-json"], default="live")
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--model", default=None)
    ap.add_argument("--model-any", action="store_true")
    ap.add_argument("--timeout", type=float, default=900.0)
    ap.add_argument("--interval", type=float, default=3.0)
    ap.add_argument("--prompt", default=DEFAULT_PROMPT)
    ap.add_argument("--max-tokens", dest="max_tokens", type=int, default=DEFAULT_MAX_TOKENS)
    ap.add_argument("--temperature", type=float, default=0.0)
    ap.add_argument("--endpoint", default=None)
    ap.add_argument("--probe-timeout", dest="probe_timeout", type=float, default=120.0)
    ap.add_argument("--status-before", dest="status_before", default=None)
    ap.add_argument("--status-after", dest="status_after", default=None)
    ap.add_argument("--probe-rc", dest="probe_rc", type=int, default=0,
                    help="replayed probe rc for --mode status-json (default 0)")
    ap.add_argument("--probe-response", dest="probe_response", default=None,
                    help="saved completion body to parse in --mode status-json")
    ap.add_argument("--allow-cold", dest="allow_cold", action="store_true",
                    help="exit 0 even when activation cannot be proven (NOT-WARM-ALLOWED)")
    ap.add_argument("--out", default=None, help="write the receipt JSON here")
    ap.add_argument("--repo-root", dest="repo_root", default=None)
    ap.add_argument("--poller", default=None, help="path to registration_poll.py")
    ap.add_argument("--selftest", action="store_true")
    return ap


def stub_receipt(args, verdict_name, code, reason):
    """A receipt for the paths that cannot assess anything (usage error, missing poller, an
    unreadable status body). Every named failure still leaves an artifact to cite."""
    r = make_receipt(getattr(args, "mode", None), getattr(args, "url", None),
                     getattr(args, "model", None), None, None, None, reason,
                     None, None, None, {"skipped": reason}, 0.0,
                     bool(getattr(args, "allow_cold", False)), code, verdict_name)
    return r


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.selftest:
        return selftest(args.repo_root or REPO_ROOT)
    if args.model is not None and args.model_any:
        return emit_and_exit(args, stub_receipt(args, "USAGE", EXIT_USAGE,
                                                "--model and --model-any are mutually exclusive"),
                            EXIT_USAGE)
    if args.mode == "status-json":
        bad_flag = None
        for flag, is_set in (("--prompt", args.prompt != DEFAULT_PROMPT),
                             ("--max-tokens", args.max_tokens != DEFAULT_MAX_TOKENS),
                             ("--endpoint", args.endpoint is not None),
                             ("--probe-timeout", args.probe_timeout != 120.0)):
            if is_set:
                bad_flag = flag
                break
        if bad_flag:
            return emit_and_exit(
                args, stub_receipt(args, "USAGE", EXIT_USAGE,
                                   "%s is a --mode live flag, invalid with status-json" % bad_flag),
                EXIT_USAGE)
        if not (args.status_before and args.status_after):
            return emit_and_exit(
                args, stub_receipt(args, "USAGE", EXIT_USAGE,
                                   "--mode status-json needs --status-before and --status-after"),
                EXIT_USAGE)
    elif args.status_before and not args.status_after:
        return emit_and_exit(
            args, stub_receipt(args, "USAGE", EXIT_USAGE,
                               "--status-before needs --status-after (or use --mode status-json)"),
            EXIT_USAGE)

    poller = args.poller or os.path.join(HERE, "registration_poll.py")
    if not os.path.isfile(poller):
        return emit_and_exit(
            args, stub_receipt(args, "MISSING-POLLER", EXIT_NO_POLLER,
                               "no registration_poll.py at %s — fail closed (windowlib C3: "
                               "drivers call the one poller, they do not carry their own)"
                               % poller),
            EXIT_NO_POLLER)

    if args.mode == "status-json":
        try:
            code, receipt = run_status_json(args, poller)
        except StatusError as exc:
            return emit_and_exit(args, stub_receipt(args, "BAD-STATUS", EXIT_BAD_STATUS, str(exc)),
                                 EXIT_BAD_STATUS)
    else:
        code, receipt = run_live(args, poller)
    emit(args, receipt)
    return code


if __name__ == "__main__":
    sys.exit(main())
