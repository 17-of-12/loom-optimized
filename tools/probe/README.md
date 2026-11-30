# tools/probe

A small library + CLI that makes the three measurement failures from
`tools/c2/capwin-20261129/NOTES.md` impossible by construction. All three
failures had the same shape: **a probe that could not demonstrate the thing
it claimed.**

## The three failure modes, and how each is now structurally prevented

### (a) HTTP 200 on `/v1/models` accepted as residency

> The first pass polled `/v1/models` as soon as it answered HTTP 200, and
> recorded `models=0` for all four variants -- read as "every change breaks
> residency". The endpoint answers before the model is resident; a correct
> poll shows residency in ~5 s.

**Prevention — `residency.py`.** `wait_resident(base_url, model, timeout_s)`
can only *return* after it has seen the model id **present in `data[]`**.
A 200 with an empty `data[]`, a `data[]` holding a different model, or a
malformed body is a "not yet" and is retried. When the deadline passes it
raises the named error `ModelNotResidentError` (carrying the poll count and
the last observed `data[]`). "HTTP 200" is simply not a return path.
`test_residency.py::test_http_200_with_empty_data_is_never_resident`
simulates a server that answers 200 with empty `data[]` forever and asserts
the waiter never returns. The CLI's separation/sweep modes call
`wait_resident` **before issuing any completion probe**, so a probe can
never run at a service that has not demonstrated residency
(`test_cli.py::test_live_separation_skipped_when_never_resident`).

### (b) Four "concurrent" requests that carried different prefixes

> Four DISTINCT ~124K-token heads, each requested twice -- so none of the
> "repeats" could possibly hit, and 0/4 was misread as "the cache does not
> work under load".

**Prevention — `session.py` + `separation.py`.** `SessionClient` cannot be
constructed without a session and a model, so **every** request always
carries `X-Loom-Session` (stable per logical agent: one client instance
holds one session name for its lifetime; `stable_session_id()` makes the
same agent name map to the same value) and `X-Loom-Model`.
`demonstrate_separation(ask, prompt)` accepts **one** prompt and passes the
same string to all three requests; the prompt's SHA-256 is recorded in the
verdict, so the identity of the three requests is verifiable in the output.
There is no API for "send different prefixes", so the failure cannot be
expressed. `test_cli.py::test_live_separation_proves_residency_first`
asserts the three wire-level request bodies are byte-identical.

### (c) A 15 s threshold that could not separate a 12.6 s cold prefill from a cache hit

> At 48 K the script's "warm (<15 s)" test reported 4/4 because the *cold*
> prefill is itself 12.6 s. The heads were not warm; the threshold could
> not tell a hit from a miss. General rule: *a probe must have a separation
> it can demonstrate, not a threshold it assumes.*

**Prevention — `separation.py`.** `demonstrate_separation` measures TTFT of
a **cold** request, an **immediate repeat**, and an **idle-gap repeat** of
the same prompt, and returns a verdict computed from the observed numbers:

| Verdict | Rule |
|---|---|
| `SEPARATED` | best repeat TTFT ≤ cold TTFT / `speedup_required` (default 3×) — the separation is demonstrated |
| `NOT_SEPARATED` | all three TTFTs within `rel_spread ≤ max_rel_spread` (default 0.25, where `rel_spread = (max−min)/median`) — a fixed "warm" threshold could not tell a hit from a cold prefill; the verdict **refuses to call it a hit** and reports the absolute numbers |
| `INCONCLUSIVE` | everything else (variance too high to claim either way), or any missing/non-positive TTFT |

The structural guarantee: **no threshold may be hard-coded without also
reporting the observed spread** — the `SeparationVerdict` dataclass has no
path that omits `ttfts` (all three absolutes), `rel_spread`, `speedup`, and
the `thresholds` dict used to reach the verdict. The 48 K case from the
notes (12.5 / 12.6 / 12.6 s) now yields `NOT_SEPARATED`, not "4/4 hits".

## Layout

- `session.py` — `SessionClient` (always sends `X-Loom-Session` +
  `X-Loom-Model`), streaming TTFT measurement, `ProbeResult`
  (`ttft_s`, `prompt_tokens`, `cache_hit` from
  `usage.prompt_tokens_details.cached_tokens` if present else `None`),
  `stable_session_id()`.
- `residency.py` — `wait_resident()`, `fetch_models()`,
  `ModelNotResidentError`.
- `separation.py` — `demonstrate_separation()`, `SeparationVerdict`.
- `cli.py` — `python3 -m tools.probe.cli` (below).
- `tests/` — pytest suite on a local `http.server` stub (threaded,
  ephemeral port). No network, no card.

## Usage

```
python3 -m tools.probe.cli --base-url http://HOST:PORT --model MODEL \
    --session AGENT --mode {residency,separation,sweep}
    [--timeout-s 300] [--depth 4096] [--depths 2048,4096,8192]
    [--gap-s 30] [--speedup 3.0] [--max-rel-spread 0.25] [--max-new 8]
```

- `--dry-run` prints the plan (every step and every threshold named) and
  makes **no network calls**; `--base-url/--model/--session` may be omitted
  for a dry run.
- `residency` — poll until the model id is present in `data[]`; exit 2 on
  `ModelNotResidentError`.
- `separation` — prove residency, then run the cold / immediate / gap
  protocol on one ~`--depth`-token prompt (fresh per run via a salt, so a
  repeat run cannot inherit an earlier run's cache); prints the full
  verdict JSON.
- `sweep` — the separation protocol per depth in `--depths` (the
  "cold cost by depth" table, but with a demonstrated-or-not verdict per
  depth instead of an assumed threshold).

Exit codes: 0 ok (a `NOT_SEPARATED` verdict is a valid demonstrated result,
not a failure), 2 residency timeout / missing or bad arguments, 3 request
error.

## Tests

```
python3 -m pytest tools/probe/tests -q
```

All tests run against the local stub server in `tests/conftest.py`
(`http.server` in a daemon thread on an ephemeral 127.0.0.1 port). The stub
records every request (method, path, body, headers), so tests assert on
exactly what goes over the wire — including that dry runs touch no network
and that live separation runs prove residency before any completion probe.
