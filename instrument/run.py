#!/usr/bin/env python3
"""run.py — run instrument tasks against an OpenAI-compatible chat endpoint.

Drives a /v1/chat/completions endpoint (and /v1/models for the residency
check) and scores each completion with instrument/score.py. The transport is
injectable so the whole flow is testable offline: --selftest uses a stub
transport and never touches the network.

Flow per task:
  1. build the deep-context prompt with instrument/depth.py (est. tokens =
     chars/4);
  2. POST it to the endpoint (X-Loom-Session header when --session-id is set);
  3. WRITE THE ROW (task id, family, depth, placement, wall time, completion
     tokens, finish_reason, content) to the results file BEFORE scoring — a
     scoring crash never loses the completion;
  4. extract the family artifact from the final content (extract_artifact:
     last fenced block with a family-matching language tag, else the last
     fenced block, else the whole content) and score it via
     score.py <task_id> --output-dir DIR; fill in score_exit / pass_fail
     (PASS rc 0, FAIL rc 1, SKIP rc 3, SCORE_FAILED otherwise).

Reasoning handling: the live endpoint reports the model's reasoning in
message.reasoning_content, a separate field from message.content. The runner
only ever reads content — the reasoning never enters the row or the scorer —
but the final content itself is often a markdown wrapper (preamble prose
around a fenced code block), which is why step 4 extracts rather than
writing the raw content to the artifact file.

Model residency is checked ONCE before any task runs, against GET /v1/models:
an empty `data` array (the capwin-20261129 trap) or a model id that is not
listed -> every row is MODEL_NOT_RESIDENT and no chat call is made.

Named errors (row["error"]):
  ENDPOINT_UNREACHABLE  connection-level failure / HTTP error / model not resident... no:
  MODEL_NOT_RESIDENT    /v1/models returned empty `data`, or the model id is
                        not in the (non-empty) list;
  RUN_TIMEOUT           the chat call timed out;
  SCORE_FAILED          the score.py step crashed or returned an unexpected
                        exit code (the row and content are already written).

CLI:
  python3 instrument/run.py --base-url URL --model ID --tasks repair_01,lean_02 \
      --depth 32000 --out results.jsonl [--variant tail] [--session-id SID] \
      [--timeout 300] [--seed 1337]
  python3 instrument/run.py --selftest

Exit code: 0 if every row completed a chat round-trip (scoring FAIL/SKIP is a
measurement result, not a runner failure); 1 if any row carries a named
error.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCORE_PY = HERE / "score.py"

sys.path.insert(0, str(HERE))
import depth as depth_mod  # noqa: E402

DEFAULT_DEPTH = 8000
DEFAULT_VARIANT = "tail"
DEFAULT_TIMEOUT = 300.0
DEFAULT_SEED = depth_mod.DEFAULT_SEED

ARTIFACT = {"repair": "solution.py", "lean": "answer.lean", "retrieval": "answer.txt"}

ERR_ENDPOINT = "ENDPOINT_UNREACHABLE"
ERR_MODEL = "MODEL_NOT_RESIDENT"
ERR_TIMEOUT = "RUN_TIMEOUT"
ERR_SCORE = "SCORE_FAILED"


class RunError(Exception):
    """A named runner error; .code is one of the named error strings."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


# ---------------------------------------------------------------------------
# transports
# ---------------------------------------------------------------------------

def make_headers(session_id: str | None) -> dict:
    h = {"Content-Type": "application/json"}
    if session_id:
        h["X-Loom-Session"] = session_id
    return h


class UrlTransport:
    """Default transport over urllib (stdlib only)."""

    def list_models(self, base_url: str, timeout: float, session_id: str | None):
        req = urllib.request.Request(base_url.rstrip("/") + "/v1/models",
                                     headers=make_headers(session_id))
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def chat(self, base_url: str, model: str, prompt: str, timeout: float,
             session_id: str | None):
        body = json.dumps({
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
        }).encode("utf-8")
        req = urllib.request.Request(base_url.rstrip("/") + "/v1/chat/completions",
                                     data=body, headers=make_headers(session_id))
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))


def guard(call):
    """Run a transport call, mapping low-level failures to named errors."""
    try:
        return call()
    except TimeoutError as e:
        raise RunError(ERR_TIMEOUT, f"chat timed out: {e}") from e
    except urllib.error.HTTPError as e:
        raise RunError(ERR_ENDPOINT, f"HTTP {e.code} from endpoint") from e
    except urllib.error.URLError as e:
        raise RunError(ERR_ENDPOINT, f"endpoint unreachable: {e.reason}") from e
    except (ConnectionError, OSError) as e:
        raise RunError(ERR_ENDPOINT, f"endpoint unreachable: {e}") from e


# ---------------------------------------------------------------------------
# scoring
# ---------------------------------------------------------------------------

def score_completion(task_id: str, artifact: str, timeout_s: float = 600.0) -> int:
    """Write the extracted artifact to the family answer file and run score.py.

    `artifact` is the output of extract_artifact() — the raw final content is
    NEVER written verbatim (a markdown wrapper is not a valid solution.py).

    Returns score.py's exit code (0 PASS, 1 FAIL, 3 environment skip, 2 named
    input error). Raises ScoreCrash when the scorer itself cannot run."""
    class ScoreCrash(RunError):
        pass

    task = depth_mod.load_task(task_id)
    fam = task["family"]
    if fam not in ARTIFACT:
        raise ScoreCrash(ERR_SCORE, f"no artifact mapping for family {fam!r}")
    with tempfile.TemporaryDirectory(prefix="run_score_") as td:
        (Path(td) / ARTIFACT[fam]).write_text(artifact, encoding="utf-8")
        try:
            cp = subprocess.run(
                [sys.executable, str(SCORE_PY), task_id, "--output-dir", td],
                capture_output=True, text=True, timeout=timeout_s)
        except subprocess.TimeoutExpired as e:
            raise ScoreCrash(ERR_SCORE, "score.py timed out") from e
        except OSError as e:
            raise ScoreCrash(ERR_SCORE, f"could not run score.py: {e}") from e
    return cp.returncode


# ---------------------------------------------------------------------------
# artifact extraction
# ---------------------------------------------------------------------------

# Lowercased fence language tags that identify each family's artifact when
# the model wraps its answer in a fenced code block.
FENCE_LANGS = {
    "repair": ("python", "py"),
    "lean": ("lean", "lean4"),
    "retrieval": (),  # plain-text answer: no family tag
}

_FENCE_RE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})[ \t]*(\S*)[ \t]*")


def fenced_blocks(content: str) -> list[tuple[str, str]]:
    """Parse fenced code blocks out of content.

    Returns [(language, text), ...] in document order; language is the
    lowercased first word of the opening fence's info string ("" when absent).
    A fence that is never closed (e.g. a completion cut off by the max_tokens
    cap) still yields its block, extending to the end of content."""
    blocks: list[tuple[str, str]] = []
    open_fence: tuple[str, int, str] | None = None  # (char, len, language)
    lines: list[str] = []
    for line in content.splitlines():
        m = _FENCE_RE.match(line)
        if open_fence is None:
            if m:
                open_fence = (m.group(1)[0], len(m.group(1)), m.group(2).lower())
                lines = []
        else:
            fc, flen, _lang = open_fence
            # Closing fence: same character, at least as long, no info string.
            if (m and m.group(1)[0] == fc and len(m.group(1)) >= flen
                    and not m.group(2)):
                blocks.append((_lang, "\n".join(lines)))
                open_fence = None
            else:
                lines.append(line)
    if open_fence is not None:  # unterminated trailing fence
        blocks.append((open_fence[2], "\n".join(lines)))
    return blocks


def extract_artifact(content: str | None, family: str) -> str:
    """Extract the family's artifact from a completion's final content.

    The endpoint keeps the model's reasoning in message.reasoning_content
    (separate from content), so reasoning never enters here; but the final
    content itself is often a markdown wrapper — preamble prose around a
    fenced code block — and a wrapped module is not a valid solution.py.
    Preference: the LAST fenced block whose language tag matches the family
    (repair: python/py; lean: lean/lean4), else the last fenced block, else
    the whole content. Result is stripped of surrounding whitespace."""
    if not content:
        return ""
    blocks = fenced_blocks(content)
    wanted = FENCE_LANGS.get(family, ())
    if wanted:
        for lang, text in reversed(blocks):
            if lang in wanted:
                return text.strip()
    if blocks:
        return blocks[-1][1].strip()
    return content.strip()


# ---------------------------------------------------------------------------
# runner
# ---------------------------------------------------------------------------

def new_row(task_id: str, family: str, depth: int, placement: str) -> dict:
    return {
        "task_id": task_id,
        "family": family,
        "depth": depth,
        "placement": placement,
        "wall_time_s": None,
        "completion_tokens": None,
        "finish_reason": None,
        "score_exit": None,
        "pass_fail": None,
        "error": None,
        "content": "",
    }


def flush_rows(out_path: Path, rows: list[dict]) -> None:
    """Persist all rows (atomic rewrite). Called BEFORE scoring so a scoring
    crash never loses the completion."""
    out_path = Path(out_path)
    if out_path.parent and str(out_path.parent) not in ("", "."):
        out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(out_path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(tmp, out_path)


def check_residency(transport, base_url: str, model: str, timeout: float,
                    session_id: str | None) -> str | None:
    """Fetch /v1/models once. Returns None if the model is resident, else the
    named error string for every row."""
    try:
        resp = guard(lambda: transport.list_models(base_url, timeout, session_id))
    except RunError as e:
        return e.code
    data = resp.get("data")
    if not isinstance(data, list) or len(data) == 0:
        # Empty `data` — the capwin-20261129 trap: the endpoint answers but
        # lists no models. Not a flaky network; do not retry the chat call.
        return ERR_MODEL
    ids = [d.get("id") for d in data if isinstance(d, dict)]
    if model not in ids:
        return ERR_MODEL
    return None


def run_tasks(base_url: str, model: str, task_ids: list[str], depth: int,
              placement: str, out_path: Path, transport, session_id: str | None,
              timeout: float = DEFAULT_TIMEOUT, seed: int = DEFAULT_SEED,
              verbose: bool = True) -> tuple[list[dict], int]:
    """Run all tasks. Returns (rows, exit_code)."""
    rows: list[dict] = []

    blocked = check_residency(transport, base_url, model, timeout, session_id)
    if blocked is not None:
        for tid in task_ids:
            task = depth_mod.load_task(tid)
            row = new_row(tid, task["family"], depth, placement)
            row["error"] = blocked
            rows.append(row)
        flush_rows(out_path, rows)
        if verbose:
            print(f"run.py: {blocked} — no chat calls made; "
                  f"{len(rows)} rows written to {out_path}")
        return rows, 1

    for tid in task_ids:
        task = depth_mod.load_task(tid)
        row = new_row(tid, task["family"], depth, placement)
        t0 = time.monotonic()
        try:
            prompt, _rep = depth_mod.build_prompt(task, depth, placement, seed)
            resp = guard(lambda: transport.chat(base_url, model, prompt,
                                                timeout, session_id))
        except RunError as e:
            row["wall_time_s"] = round(time.monotonic() - t0, 3)
            row["error"] = e.code
            rows.append(row)
            flush_rows(out_path, rows)  # row (without a completion) is safe
            if verbose:
                print(f"run.py: {tid}: {row['error']}", file=sys.stderr)
            continue

        try:
            choice = resp["choices"][0]
            content = choice["message"].get("content") or ""
        except (KeyError, IndexError, TypeError) as e:
            row["wall_time_s"] = round(time.monotonic() - t0, 3)
            row["error"] = ERR_ENDPOINT
            row["content"] = json.dumps(resp)[:500]
            rows.append(row)
            flush_rows(out_path, rows)
            if verbose:
                print(f"run.py: {tid}: {ERR_ENDPOINT}: malformed response "
                      f"({e})", file=sys.stderr)
            continue

        row["wall_time_s"] = round(time.monotonic() - t0, 3)
        row["completion_tokens"] = (resp.get("usage") or {}).get("completion_tokens")
        row["finish_reason"] = choice.get("finish_reason")
        row["content"] = content
        rows.append(row)
        # ---- the row is persisted BEFORE scoring (crash-safe) ----
        flush_rows(out_path, rows)

        try:
            rc = score_completion(tid, extract_artifact(content, task["family"]))
        except RunError as e:
            row["error"] = e.code
            flush_rows(out_path, rows)
            if verbose:
                print(f"run.py: {tid}: {e}", file=sys.stderr)
            continue
        row["score_exit"] = rc
        row["pass_fail"] = {0: "PASS", 1: "FAIL", 3: "SKIP"}.get(rc)
        if rc not in (0, 1, 3):
            row["error"] = ERR_SCORE
        flush_rows(out_path, rows)
        if verbose:
            print(f"run.py: {tid}: {row['pass_fail']} "
                  f"(score_exit={rc}, wall={row['wall_time_s']}s, "
                  f"completion_tokens={row['completion_tokens']})")

    exit_code = 1 if any(r["error"] is not None for r in rows) else 0
    return rows, exit_code


# ---------------------------------------------------------------------------
# selftest (stub transport — no network)
# ---------------------------------------------------------------------------

class StubTransport:
    """Offline transport. chat() returns the task's reference answer (parsed
    from the '===== TASK <id> =====' label in the prompt) unless chat_exc /
    chat_response are set. Records every session id it is called with."""

    def __init__(self, models_response: dict | None = None, chat_exc: Exception | None = None,
                 chat_response: dict | None = None):
        self.models_response = models_response or {"data": [{"id": "stub-model"}]}
        self.chat_exc = chat_exc
        self.chat_response = chat_response
        self.sessions: list[str | None] = []
        self.chat_calls = 0

    def list_models(self, base_url, timeout, session_id):
        return self.models_response

    def chat(self, base_url, model, prompt, timeout, session_id):
        self.chat_calls += 1
        self.sessions.append(session_id)
        if self.chat_exc is not None:
            raise self.chat_exc
        if self.chat_response is not None:
            return self.chat_response
        # Line-anchored: the preamble quotes the label mid-line, so only the
        # real, standalone task block matches.
        m = re.search(r"^===== TASK (\S+) =====$", prompt, re.M)
        tid = m.group(1) if m else "unknown"
        ref = json.loads((HERE / "references" / f"{tid}.json").read_text())
        content = next(iter(ref.values()))
        return {
            "choices": [{"message": {"role": "assistant", "content": content},
                         "finish_reason": "stop"}],
            "usage": {"completion_tokens": 42},
        }


def _selftest() -> int:
    failures = 0

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        if not ok:
            failures += 1
        line = f"{'PASS' if ok else 'FAIL'} {name}"
        if detail and not ok:
            line += f" ({detail})"
        print(line)

    with tempfile.TemporaryDirectory(prefix="run_selftest_") as td:
        td = Path(td)

        # (a) normal run: repair -> PASS, lean -> SKIP (no lean binary here),
        # retrieval -> PASS; rows carry the measured fields.
        out = td / "a.jsonl"
        transport = StubTransport()
        rows, rc = run_tasks("http://stub.invalid", "stub-model",
                             ["repair_01", "lean_01", "retrieval_01"],
                             8000, "tail", out, transport, None,
                             verbose=False)
        by_id = {r["task_id"]: r for r in rows}
        check("a: one row per task", len(rows) == 3 and rc == 0,
              f"rows={len(rows)} rc={rc}")
        check("a: repair_01 PASS", by_id["repair_01"]["pass_fail"] == "PASS"
              and by_id["repair_01"]["score_exit"] == 0,
              f"{by_id['repair_01']}")
        check("a: lean_01 SKIP (LEAN_BINARY_MISSING)", by_id["lean_01"]["pass_fail"] == "SKIP"
              and by_id["lean_01"]["score_exit"] == 3,
              f"{by_id['lean_01']}")
        check("a: retrieval_01 PASS", by_id["retrieval_01"]["pass_fail"] == "PASS"
              and by_id["retrieval_01"]["score_exit"] == 0,
              f"{by_id['retrieval_01']}")
        check("a: rows carry depth/placement/wall/tokens/finish_reason",
              all(r["depth"] == 8000 and r["placement"] == "tail"
                  and r["wall_time_s"] is not None
                  and r["completion_tokens"] == 42
                  and r["finish_reason"] == "stop" for r in rows))
        check("a: completion content persisted in the row",
              "PASS repair_01" in by_id["repair_01"]["content"]
              or len(by_id["repair_01"]["content"]) > 0)
        check("a: file has one JSON row per task",
              len(out.read_text().strip().splitlines()) == 3)

        # (b) the row is written BEFORE scoring: a crashing scorer must not
        # lose the completion.
        orig_score = score_completion
        out_b = td / "b.jsonl"

        def crashing_score(task_id, artifact, timeout_s=600.0):
            raise RunError(ERR_SCORE, "simulated scoring crash")

        globals()["score_completion"] = crashing_score
        try:
            rows_b, rc_b = run_tasks("http://stub.invalid", "stub-model",
                                     ["repair_01"], 8000, "tail", out_b,
                                     StubTransport(), None, verbose=False)
        finally:
            globals()["score_completion"] = orig_score
        disk = [json.loads(ln) for ln in out_b.read_text().strip().splitlines()]
        check("b: row with completion content survived a scoring crash",
              len(disk) == 1 and disk[0]["error"] == ERR_SCORE
              and len(disk[0]["content"]) > 0,
              f"disk={disk}")

        # (c) MODEL_NOT_RESIDENT: empty `data` (capwin-20261129) — no chat.
        out_c = td / "c.jsonl"
        t_empty = StubTransport(models_response={"data": []})
        rows_c, rc_c = run_tasks("http://stub.invalid", "stub-model",
                                 ["repair_01"], 8000, "tail", out_c, t_empty,
                                 None, verbose=False)
        check("c: empty models data -> MODEL_NOT_RESIDENT, no chat call",
              rc_c == 1 and t_empty.chat_calls == 0
              and rows_c[0]["error"] == ERR_MODEL
              and rows_c[0]["score_exit"] is None,
              f"{rows_c}")
        # (c2) model not listed in a non-empty list
        t_other = StubTransport(models_response={"data": [{"id": "some-other"}]})
        out_c2 = td / "c2.jsonl"
        rows_c2, _ = run_tasks("http://stub.invalid", "stub-model",
                               ["repair_01"], 8000, "tail", out_c2, t_other,
                               None, verbose=False)
        check("c2: unlisted model -> MODEL_NOT_RESIDENT, no chat call",
              rows_c2[0]["error"] == ERR_MODEL and t_other.chat_calls == 0,
              f"{rows_c2}")

        # (d) RUN_TIMEOUT: chat raises a timeout.
        out_d = td / "d.jsonl"
        t_to = StubTransport(chat_exc=TimeoutError("read timed out"))
        rows_d, rc_d = run_tasks("http://stub.invalid", "stub-model",
                                 ["repair_01"], 8000, "tail", out_d, t_to,
                                 None, verbose=False)
        check("d: chat timeout -> RUN_TIMEOUT row (content empty, unscored)",
              rc_d == 1 and rows_d[0]["error"] == ERR_TIMEOUT
              and rows_d[0]["content"] == "" and rows_d[0]["score_exit"] is None,
              f"{rows_d}")

        # (e) ENDPOINT_UNREACHABLE: connection refused (URLError).
        out_e = td / "e.jsonl"
        t_conn = StubTransport(chat_exc=urllib.error.URLError(
            ConnectionRefusedError("connection refused")))
        rows_e, rc_e = run_tasks("http://stub.invalid", "stub-model",
                                 ["repair_01"], 8000, "tail", out_e, t_conn,
                                 None, verbose=False)
        check("e: connection refused -> ENDPOINT_UNREACHABLE row",
              rc_e == 1 and rows_e[0]["error"] == ERR_ENDPOINT, f"{rows_e}")

        # (f) --session-id arrives as the X-Loom-Session header.
        out_f = td / "f.jsonl"
        t_f = StubTransport()
        run_tasks("http://stub.invalid", "stub-model", ["repair_01"], 8000, "tail",
                  out_f, t_f, "sid-42", verbose=False)
        check("f: session id forwarded to the transport (X-Loom-Session)",
              t_f.sessions == ["sid-42"], f"sessions={t_f.sessions}")
        check("f: header builder sets X-Loom-Session",
              make_headers("sid-42") == {"Content-Type": "application/json",
                                         "X-Loom-Session": "sid-42"},
              f"{make_headers('sid-42')}")
        check("f: no session id -> no session header",
              "X-Loom-Session" not in make_headers(None))

        # (g) artifact extraction: the final content is a markdown wrapper
        # (preamble prose + fenced block); only the artifact may reach
        # score.py, and the wrapper must not mask a correct answer.
        ref_solution = json.loads(
            (HERE / "references" / "repair_01.json").read_text())["solution.py"]
        wrapped = ("Here is the fixed module.\n\n```python\n"
                   + ref_solution.rstrip("\n") + "\n```\n\nLet me know if you "
                   "need anything else.")
        t_g = StubTransport(chat_response={
            "choices": [{"message": {"role": "assistant", "content": wrapped,
                                     "reasoning_content": "...thinking..."},
                         "finish_reason": "stop"}],
            "usage": {"completion_tokens": 99},
        })
        out_g = td / "g.jsonl"
        rows_g, rc_g = run_tasks("http://stub.invalid", "stub-model",
                                 ["repair_01"], 8000, "tail", out_g, t_g,
                                 None, verbose=False)
        check("g: markdown-wrapped reference still PASSes (wrapper unwrapped)",
              rc_g == 0 and rows_g[0]["pass_fail"] == "PASS",
              f"{rows_g}")
        check("g: row content keeps the full final content (wrapper included)",
              rows_g[0]["content"] == wrapped)

        # (g2) extraction unit behaviour.
        two_fences = ("a\n```json\n{}\n```\nb\n```python\nX = 1\n```\nc")
        check("g2: last python fence preferred over earlier non-matching",
              extract_artifact(two_fences, "repair") == "X = 1")
        check("g2: no family tag -> last fenced block",
              extract_artifact("intro\n```\nX = 1\n```\nbyline", "repair") == "X = 1")
        check("g2: no fence -> whole content stripped",
              extract_artifact("  X = 1\n", "repair") == "X = 1")
        check("g2: lean matches lean/lean4 tags, python does not",
              extract_artifact("```lean\nintro n; rfl\n```", "lean") == "intro n; rfl"
              and extract_artifact("```lean4\nrfl\n```", "lean") == "rfl"
              and extract_artifact("```python\nrfl\n```", "lean") == "rfl")
        check("g2: retrieval falls back to whole content when unfenced",
              extract_artifact("The result is 510.0", "retrieval")
              == "The result is 510.0")
        check("g2: unterminated trailing fence still yields its block",
              extract_artifact("```python\nX = 1\nY = ", "repair") == "X = 1\nY =")
        check("g2: empty content extracts to empty",
              extract_artifact("", "repair") == ""
              and extract_artifact(None, "repair") == "")

        # (h) empty final content (the reasoning consumed the whole
        # max_tokens budget, finish_reason length) is an empty-answer FAIL —
        # a measurement result, not a runner error.
        t_h = StubTransport(chat_response={
            "choices": [{"message": {"role": "assistant", "content": "",
                                     "reasoning_content": "..."},
                         "finish_reason": "length"}],
            "usage": {"completion_tokens": 2048},
        })
        out_h = td / "h.jsonl"
        rows_h, rc_h = run_tasks("http://stub.invalid", "stub-model",
                                 ["repair_01"], 8000, "tail", out_h, t_h,
                                 None, verbose=False)
        check("h: empty final content -> FAIL (empty answer), no named error",
              rc_h == 0 and rows_h[0]["pass_fail"] == "FAIL"
              and rows_h[0]["error"] is None and rows_h[0]["content"] == "",
              f"{rows_h}")

    print(f"selftest: {0 if failures == 0 else failures} failure(s)")
    return 0 if failures == 0 else 1


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Run instrument tasks against an OpenAI-compatible endpoint.")
    ap.add_argument("--base-url", help="endpoint base URL (http://host:port)")
    ap.add_argument("--model", help="model id to send")
    ap.add_argument("--tasks", help="comma-separated task ids (repair_01,lean_02)")
    ap.add_argument("--depth", type=int, default=DEFAULT_DEPTH,
                    help=f"prompt depth in estimated tokens (default {DEFAULT_DEPTH})")
    ap.add_argument("--variant", choices=depth_mod.PLACEMENTS, default=DEFAULT_VARIANT,
                    help=f"task placement in the context (default {DEFAULT_VARIANT})")
    ap.add_argument("--out", help="results JSONL path (one row per task)")
    ap.add_argument("--session-id", default=None,
                    help="send as the X-Loom-Session header")
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT,
                    help=f"per-request timeout seconds (default {DEFAULT_TIMEOUT})")
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED,
                    help=f"depth-corpus seed (default {DEFAULT_SEED})")
    ap.add_argument("--selftest", action="store_true",
                    help="run built-in checks with a stub transport (no network)")
    args = ap.parse_args(argv)

    if args.selftest:
        return _selftest()
    if not (args.base_url and args.model and args.tasks and args.out):
        ap.error("--base-url, --model, --tasks and --out are required (or --selftest)")
    task_ids = [t.strip() for t in args.tasks.split(",") if t.strip()]
    if not task_ids:
        ap.error("--tasks named no tasks")
    rows, rc = run_tasks(args.base_url, args.model, task_ids, args.depth,
                         args.variant, Path(args.out), UrlTransport(),
                         args.session_id, args.timeout, args.seed)
    print(f"run.py: {len(rows)} rows -> {args.out} "
          f"(pass={sum(1 for r in rows if r['pass_fail'] == 'PASS')} "
          f"fail={sum(1 for r in rows if r['pass_fail'] == 'FAIL')} "
          f"skip={sum(1 for r in rows if r['pass_fail'] == 'SKIP')} "
          f"errors={sum(1 for r in rows if r['error'])})")
    return rc


if __name__ == "__main__":
    sys.exit(main())
