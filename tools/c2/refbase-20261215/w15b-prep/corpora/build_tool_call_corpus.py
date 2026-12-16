#!/usr/bin/env python3
"""build_tool_call_corpus.py — the W15-B tool-call corpus stratum above 4,090 tokens (A-2).

What it produces
----------------
  tool_call_long.json   the registered corpus (group `tool_call`, the >=4,090-token stratum)

Why it exists
-------------
`w9c-canary-l2/corpora/tool_call.json` (sha
`bccfa574e67219b49bb65ca37df2d099a85f9b220069d3248e69e4aaf6a93d0c`, 3,387 chars, 1,099 estimated
tokens) is the only registered `tool_call` corpus, so `l2battery._pick_corpus` returns None for
every depth above 1,099 and L2.2 (4,090/4,096/4,097/4,100), L2.3 (8,183), L2.4 (15,990) and
L2.5 (31,996) report the group as `CORPUS_BLOCKED` (amendment §8 A-2). This file is the stratum
that unblocks every registered depth up to 8,183; the W9-C file stays registered as the shallow
one, exactly as `plain_qa` keeps both its 836-token and its 184,000-token rows.

Determinism rules (the reason this is a script and not a hand-written file)
---------------------------------------------------------------------------
* literal, table-driven text — no RNG, no clock, no locale formatting, no external fetch;
* the trace rendering is byte-for-byte the W9-C shape (`<|im_start|>…<|im_end|>` frames, the
  assistant turn carrying one parseable JSON object), so `l2battery.tool_call_functional()` has
  the same thing to parse here as it has for the shallow stratum;
* `--check` re-renders and refuses (exit 1) if the file on disk differs from what this script
  writes — the `w10b-l2-fixes/corpora/build_code_corpus.py` habit: a registered sha is only
  trustworthy while the registered file is reproducible from a committed builder;
* the token estimate is `l2battery`'s own measured pair (`chars / (567210/184000)`), recomputed
  here rather than typed, and `MIN_TOKENS` is asserted, so a content edit that shrinks the corpus
  below the depth it is registered for fails here before it reaches `cells.json`.

Usage:  build_tool_call_corpus.py [--check]     (writes/verifies tool_call_long.json next to it)
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "tool_call_long.json")

# l2battery.CHARS_PER_TOKEN — 567,210 bytes / 184,000 tokens, the repo's one measured pair
# (amendment §4: "the token estimate is chars / 3.0827 … quoted as an estimate").
CHARS_PER_TOKEN = 567210 / 184000
# The deepest registered depth this stratum has to fill: L2.3's 8,183 tokens. Every shallower
# registered depth (L2.2's 4,090/4,096/4,097/4,100 and L2.1/L2.7's 102) is filled by the same
# rule, `est_tokens >= depth`; L2.4 (15,990), L2.5 (31,996) and L2.6 (179,996) stay blocked.
MIN_TOKENS = 8183

# --- the tool vocabulary ---------------------------------------------------------------
# (function name, {argument: type}). Two traces are rendered per entry, so the corpus holds one
# function per pair and the pair order is the vocabulary order.
FUNCTIONS = [
    ("get_weather", {"city": "string", "date": "string"}),
    ("search_flights", {"origin": "string", "destination": "string",
                        "depart_date": "string", "max_price_usd": "number"}),
    ("calendar_create", {"summary": "string", "start": "string", "duration_minutes": "integer"}),
    ("file_read", {"path": "string", "max_bytes": "integer"}),
    ("file_write", {"path": "string", "content": "string", "mode": "string"}),
    ("git_log", {"repo": "string", "author": "string", "limit": "integer"}),
    ("http_fetch", {"url": "string", "method": "string", "timeout_s": "integer"}),
    ("db_query", {"database": "string", "sql": "string", "row_limit": "integer"}),
    ("dns_lookup", {"domain": "string", "record": "string"}),
    ("container_ps", {"host": "string", "all": "boolean"}),
    ("package_install", {"name": "string", "version": "string", "quiet": "boolean"}),
    ("search_web", {"query": "string", "num_results": "integer"}),
    ("translate_text", {"text": "string", "source": "string", "target": "string"}),
    ("currency_convert", {"amount": "number", "from": "string", "to": "string"}),
    ("ssh_exec", {"host": "string", "command": "string", "user": "string"}),
    ("metrics_range", {"metric": "string", "window": "string", "step_s": "integer"}),
]

# --- the traces ------------------------------------------------------------------------
# Two entries per function: (user request, call arguments, tool response, assistant answer).
# Every answer restates values that only the tool response carries, which is what makes the text
# a trace and not a prompt: the scored turn after the tool result has to be grounded in it.
CASES: dict[str, list[tuple]] = {
    "get_weather": [
        ("Do I need a coat in Gdansk on 23 December?",
         {"city": "Gdansk", "date": "2026-12-23"},
         {"ok": True, "temp_c": -2.0, "condition": "light snow", "wind_kph": 21,
          "precip_mm": 0.8},
         "Yes. Gdansk on 23 December: -2.0 C with light snow, wind 21 km/h and 0.8 mm of "
         "precipitation forecast, so a coat and gloves both apply."),
        ("Weather in Trondheim for the day after tomorrow, please.",
         {"city": "Trondheim", "date": "2026-12-18"},
         {"ok": True, "temp_c": 4.5, "condition": "rain", "wind_kph": 34, "precip_mm": 6.2},
         "Trondheim on 18 December is 4.5 C with rain, 6.2 mm forecast and wind at 34 km/h — "
         "worse than a coat alone: take the shell."),
    ],
    "search_flights": [
        ("One-way from Berlin to Lisbon on 9 January, nothing above 240 EUR.",
         {"origin": "BER", "destination": "LIS", "depart_date": "2027-01-09",
          "max_price_usd": 240},
         {"ok": True, "results": [{"flight": "UX1124", "depart": "07:15", "arrive": "10:05",
                                   "price_eur": 198},
                                  {"flight": "FR6218", "depart": "19:40", "arrive": "22:25",
                                   "price_eur": 226}], "currency": "EUR"},
         "Two options under the cap on 9 January: UX1124 departing BER 07:15 and arriving LIS "
         "10:05 for 198 EUR, and FR6218 departing 19:40, arriving 22:25 for 226 EUR."),
        ("Any Wizz flight from Katowice to Dublin under 90 EUR next week?",
         {"origin": "KTW", "destination": "DUB", "depart_date": "2026-12-22",
          "max_price_usd": 90},
         {"ok": True, "results": [{"flight": "W61433", "depart": "05:55", "arrive": "08:20",
                                   "price_eur": 82}], "currency": "EUR"},
         "One hit: W61433 on 22 December, KT 05:55 to DUB 08:20, 82 EUR — inside the 90 cap. "
         "Nothing else in that window is cheaper."),
    ],
    "calendar_create": [
        ("Hold an hour on 2 January at 14:00 for the inference review.",
         {"summary": "Inference review", "start": "2027-01-02T14:00:00+01:00",
          "duration_minutes": 60},
         {"ok": True, "event_id": "evt_2b41e8", "attendees": ["austinsr", "k.mazur"],
          "reminder_min": 15, "conference_url": "https://meet.example/2b41e8"},
         "Created: Inference review on 2 January 14:00 CET for 60 minutes with k.mazur, a 15 "
         "minute reminder and the link https://meet.example/2b41e8."),
        ("Book 30 minutes tomorrow at 08:30 for the dispatch standup.",
         {"summary": "Dispatch standup", "start": "2026-12-17T08:30:00+01:00",
          "duration_minutes": 30},
         {"ok": True, "event_id": "evt_9d33a1", "attendees": ["austinsr"], "reminder_min": 5,
          "conference_url": "https://meet.example/9d33a1"},
         "Booked: Dispatch standup tomorrow 08:30 CET, 30 minutes, 5 minute reminder, "
         "evt_9d33a1, link https://meet.example/9d33a1."),
    ],
    "file_read": [
        ("Show me the head of the serve unit before I restart it.",
         {"path": "deploy/loom-serve.service", "max_bytes": 2048},
         {"ok": True, "bytes": 1104,
          "sha256": "4f27c0d19a5e6b38c7d15f0a9e2b6483d1c07f3915ab2e6c4d80f1b3a92e5760",
          "truncated": False, "first_line": "[Unit]"},
         "The unit starts with [Unit] and is 1104 bytes with sha256 "
         "4f27c0d19a5e6b38c7d15f0a9e2b6483d1c07f3915ab2e6c4d80f1b3a92e5760, truncated=false, so "
         "the whole file came back."),
        ("Read the pins file for the combined build, 512 bytes is enough.",
         {"path": "tools/c2/refbase-20261215/w8a-combined/evidence/pins.json",
          "max_bytes": 512},
         {"ok": True, "bytes": 567, "sha256": "1c7e540b9a8d36f205b47e91c3d8a26f0e15b947c2a6d83"
                                             "f5b0e97a4c1d28360",
          "truncated": True, "returned_bytes": 512},
         "The file is 567 bytes but only 512 were returned, so it is truncated; its sha256 is "
         "1c7e540b9a8d36f205b47e91c3d8a26f0e15b947c2a6d83f5b0e97a4c1d28360. Ask for a larger "
         "max_bytes if you need the tail."),
    ],
    "file_write": [
        ("Append the serving note to notes/window.md without dropping the existing text.",
         {"path": "notes/window.md", "content": "\n- W15-B prep: card window booked.\n",
          "mode": "append"},
         {"ok": True, "bytes_written": 33, "total_bytes": 4812,
          "sha256": "e0b19c74a3f268510d7c44b6e9182f305ac6d84172b95e0c3f168a7d94b25c10"},
         "Appended 33 bytes; notes/window.md is now 4812 bytes with sha256 "
         "e0b19c74a3f268510d7c44b6e9182f305ac6d84172b95e0c3f168a7d94b25c10."),
        ("Create the empty evidence directory note as notes/evidence.md.",
         {"path": "notes/evidence.md", "content": "# evidence index\n", "mode": "create"},
         {"ok": True, "bytes_written": 17, "total_bytes": 17,
          "sha256": "9a3f0e77c2a5d84b61ef302c9ab7d5e0f83461b2c7e540b9a8d36f205b47e91c"},
         "Created notes/evidence.md with 17 bytes (sha256 "
         "9a3f0e77c2a5d84b61ef302c9ab7d5e0f83461b2c7e540b9a8d36f205b47e91c); the mode was create "
         "and no existing file was replaced."),
    ],
    "git_log": [
        ("What did austinsr land in loom-optimized in the last week?",
         {"repo": "loom-optimized", "author": "austinsr", "limit": 3},
         {"ok": True, "commits": [
             {"sha": "559702e", "subject": "refbase wave 14: fp8-KV NaN root-caused",
              "date": "2026-12-16"},
             {"sha": "f8a82e1", "subject": "w14a-nanbracket: mark the W14-B stray file",
              "date": "2026-12-16"},
             {"sha": "babc0c2", "subject": "W14-B: correct inherited cross-lane hash claims",
              "date": "2026-12-16"}], "total": 3},
         "Three commits by austinsr in the last week: 559702e (refbase wave 14, fp8-KV NaN "
         "root-caused), f8a82e1 (w14a-nanbracket stray file marked) and babc0c2 (W14-B cross-lane "
         "hash claims corrected)."),
        ("Pull the last two commits on the inkling repo, any author.",
         {"repo": "inkling", "author": "*", "limit": 2},
         {"ok": True, "commits": [
             {"sha": "e1c47b8", "subject": "kl-patch-seq: h5 arming for capture channels",
              "date": "2026-12-15"},
             {"sha": "27a9f04", "subject": "docs: capture notes for the sequenced patcher",
              "date": "2026-12-14"}], "total": 2},
         "The two newest commits on inkling are e1c47b8 (kl-patch-seq: h5 arming for capture "
         "channels, 2026-12-15) and 27a9f04 (docs: capture notes for the sequenced patcher, "
         "2026-12-14)."),
    ],
    "http_fetch": [
        ("Is the model card endpoint answering, and what does it return?",
         {"url": "https://api.example/v1/models", "method": "GET", "timeout_s": 10},
         {"ok": True, "status": 200, "content_type": "application/json", "bytes": 214,
          "elapsed_ms": 137, "body_preview": '{"object":"list","data":[{"id":"inkling-2-mini"}]}'},
         "The endpoint answers with HTTP 200 in 137 ms, application/json, 214 bytes; the body "
         'preview is {"object":"list","data":[{"id":"inkling-2-mini"}]}.'),
        ("Send the empty POST the harness uses for a dry request and report the token count.",
         {"url": "https://api.example/v1/completions", "method": "POST", "timeout_s": 30},
         {"ok": True, "status": 400, "content_type": "application/json", "bytes": 96,
          "elapsed_ms": 58, "body_preview": '{"error":"prompt is required"}'},
         "The POST returned 400 in 58 ms with {\"error\":\"prompt is required\"} — the endpoint is "
         "alive and rejecting the empty body, not down."),
    ],
    "db_query": [
        ("How many runs are still open in the dispatch database?",
         {"database": "dispatch", "sql": "SELECT state, count(*) FROM runs GROUP BY state",
          "row_limit": 8},
         {"ok": True, "rows": [{"state": "queued", "count": 4}, {"state": "running", "count": 2},
                               {"state": "done", "count": 118}], "elapsed_ms": 24},
         "Four runs are queued, two are running and 118 are done, from a grouped count that took "
         "24 ms."),
        ("Which lanes have investigations open, ordered by age?",
         {"database": "investigations",
           "sql": "SELECT lane, title FROM open_investigations ORDER BY opened_at DESC LIMIT 3",
           "row_limit": 3},
         {"ok": True, "rows": [
             {"lane": "W14-B", "title": "cov has no host word"},
             {"lane": "W12-A", "title": "fp8-KV NaN on the first swap-in"},
             {"lane": "W9-A", "title": "rd channel owner was missing from the header"}],
          "elapsed_ms": 31},
         "Three open investigations, newest first: W14-B (cov has no host word), W12-A (fp8-KV "
         "NaN on the first swap-in) and W9-A (rd channel owner missing from the header); the "
         "query took 31 ms."),
    ],
    "dns_lookup": [
        ("What does open-terminal resolve to right now?",
         {"domain": "open-terminal.lan", "record": "A"},
         {"ok": True, "answers": [{"name": "open-terminal.lan", "type": "A", "ttl": 300,
                                   "ip": "192.168.6.115"}], "resolver": "1.1.1.1"},
         "open-terminal.lan resolves to 192.168.6.115 (A record, TTL 300) via resolver 1.1.1.1."),
        ("Check the AAAA for casper and the TTL on it.",
         {"domain": "casper.lan", "record": "AAAA"},
         {"ok": True, "answers": [{"name": "casper.lan", "type": "AAAA", "ttl": 600,
                                   "address": "fe80::192:168:4:15"}], "resolver": "1.1.1.1"},
         "casper.lan has one AAAA record, fe80::192:168:4:15, TTL 600."),
    ],
    "container_ps": [
        ("List every container on the build host, including the stopped ones.",
         {"host": "build-01", "all": True},
         {"ok": True, "containers": [
             {"id": "a91f0c", "name": "loom-serve", "status": "running", "image": "hrx:0.3.0"},
             {"id": "77be12", "name": "vllm-legacy", "status": "exited (0)", "image": "vllm:0.6"},
             {"id": "c30d55", "name": "gate-tmp", "status": "created",
              "image": "alpine:3.20"}], "total": 3},
         "Three containers exist on build-01: a91f0c loom-serve (running, hrx:0.3.0), 77be12 "
         "vllm-legacy (exited 0, vllm:0.6) and c30d55 gate-tmp (created, alpine:3.20)."),
        ("Anything running on the inference host besides the serving container?",
         {"host": "inference-02", "all": False},
         {"ok": True, "containers": [
             {"id": "5e22b7", "name": "radiance-qwen4", "status": "running",
              "image": "radiance:0.9"},
             {"id": "10ff84", "name": "metrics-scraper", "status": "running",
              "image": "prometheus-node-exporter:1.8"}], "total": 2},
         "Two running containers on inference-02: 5e22b7 radiance-qwen4 (radiance:0.9) and "
         "10ff84 metrics-scraper (prometheus-node-exporter:1.8). Nothing else is up."),
    ],
    "package_install": [
        ("Install the pygments package at 2.19.1 without chatter.",
         {"name": "pygments", "version": "2.19.1", "quiet": True},
         {"ok": True, "installed": "pygments-2.19.1",
          "location": ".venv/lib/python3.14/site-packages", "size_kb": 4918, "warnings": 0},
         "Installed pygments-2.19.1 into .venv/lib/python3.14/site-packages, 4918 KB, no "
         "warnings."),
        ("Pin tokenizers to 0.20.3 in the harness venv.",
         {"name": "tokenizers", "version": "0.20.3", "quiet": True},
         {"ok": True, "installed": "tokenizers-0.20.3",
          "location": ".venv/lib/python3.14/site-packages", "size_kb": 3274, "warnings": 1},
         "tokenizers-0.20.3 is installed in the harness venv, 3274 KB, with one warning: the "
         "previous pin 0.19.1 was replaced, so re-run any vocab capture that used it."),
    ],
    "search_web": [
        ("Find the paper that introduced KV-cache quantisation for the mini models.",
         {"query": "KV cache quantisation inkling mini", "num_results": 3},
         {"ok": True, "results": [
             {"title": "Cache It Outside the Box", "url": "https://example/a"},
             {"title": "fp8 KV on small MoE", "url": "https://example/b"},
             {"title": "Note on KV precision drift", "url": "https://example/c"}], "total": 3},
         "Three results: Cache It Outside the Box (https://example/a), fp8 KV on small MoE "
         "(https://example/b) and Note on KV precision drift (https://example/c)."),
        ("Any recent writeup on speculative decoding with a builtin drafter?",
         {"query": "speculative decoding builtin drafter 2026", "num_results": 2},
         {"ok": True, "results": [
             {"title": "Drafting inside the model", "url": "https://example/d"},
             {"title": "Pool retention and acceptance length", "url": "https://example/e"}],
          "total": 2},
         "Two hits: Drafting inside the model (https://example/d) and Pool retention and "
         "acceptance length (https://example/e)."),
    ],
    "translate_text": [
        ("Put \"the window opens at 09:00\" into Polish.",
         {"text": "the window opens at 09:00", "source": "en", "target": "pl"},
         {"ok": True, "translation": "okno otwiera się o 09:00", "detected_source": "en",
          "engine": "mt-v3"},
         'Polish: "okno otwiera się o 09:00" (source detected as en by mt-v3).'),
        ("Translate \"evidence attached\" into German for the card footer.",
         {"text": "evidence attached", "source": "en", "target": "de"},
         {"ok": True, "translation": "Nachweis beigefügt", "detected_source": "en",
          "engine": "mt-v3"},
         'German: "Nachweis beigefügt" — that is what the card footer should carry.'),
    ],
    "currency_convert": [
        ("What is 149 USD in PLN at the latest rate?",
         {"amount": 149, "from": "USD", "to": "PLN"},
         {"ok": True, "converted": 596.0, "rate": 4.0, "as_of": "2026-12-16T06:00:00Z"},
         "149 USD is 596.0 PLN at the rate of 4.0 published 2026-12-16T06:00:00Z."),
        ("Convert 198 EUR to USD for the expense note.",
         {"amount": 198, "from": "EUR", "to": "USD"},
         {"ok": True, "converted": 205.9, "rate": 1.04, "as_of": "2026-12-16T06:00:00Z"},
         "198 EUR is 205.9 USD at 1.04, the rate published 2026-12-16T06:00:00Z."),
    ],
    "ssh_exec": [
        ("Check the GPU bus id on casper over ssh.",
         {"host": "192.168.4.15", "command": "rocminfo | grep -m1 Bus_Id", "user": "austinsr"},
         {"ok": True, "exit_code": 0, "stdout": "  Bus Info: 0x5A\n", "stderr": "",
          "duration_ms": 402},
         "The command exited 0 in 402 ms and printed Bus Info: 0x5A with no stderr, so GPU 1 is "
         "the card we expected."),
        ("Ask open-terminal whether the service is active.",
         {"host": "192.168.6.115", "command": "systemctl is-active pi-dispatch",
          "user": "austinsr"},
         {"ok": True, "exit_code": 0, "stdout": "active\n", "stderr": "", "duration_ms": 188},
         "systemctl reports pi-dispatch as active (exit 0, 188 ms), so the service is up on "
         "open-terminal."),
    ],
    "metrics_range": [
        ("Give me decode throughput for the last six hours at one minute steps.",
         {"metric": "decode_tokens_per_s", "window": "6h", "step_s": 60},
         {"ok": True, "points": 360, "min": 17.4, "mean": 19.8, "max": 22.1,
          "last_ts": "2026-12-16T08:40:00Z"},
         "360 points over six hours: min 17.4, mean 19.8, max 22.1 tok/s, last sample "
         "2026-12-16T08:40:00Z."),
        ("Prefill throughput over the last day at ten minute steps.",
         {"metric": "prefill_tokens_per_s", "window": "24h", "step_s": 600},
         {"ok": True, "points": 144, "min": 402.0, "mean": 486.7, "max": 611.3,
          "last_ts": "2026-12-16T08:30:00Z"},
         "144 points over 24 hours: min 402.0, mean 486.7, max 611.3 prefill tok/s, last sample "
         "2026-12-16T08:30:00Z."),
    ],
}


def render_spec(name: str, args: dict) -> str:
    """The `Tools:` entry for one function, in the shape the W9-C traces render it."""
    return json.dumps({"name": name,
                       "arguments": {k: {"type": v} for k, v in args.items()}},
                      ensure_ascii=False)


def render_trace(index: int) -> str:
    """One single-turn function-calling exchange, framed exactly like corpora/tool_call.json."""
    name, args = FUNCTIONS[index // 2]
    request, call_args, response, answer = CASES[name][index % 2]
    # The header advertises the called function plus the next one in the vocabulary (cyclic), so
    # the model has to select among listed tools instead of echoing the only one present — the
    # same shape as trace-1..3 of the registered corpus (trace-0 is the one single-tool case there
    # and there is no single-tool slot left to reproduce at two traces per function).
    peer = FUNCTIONS[(index // 2 + 1) % len(FUNCTIONS)]
    tools = "[" + ", ".join([render_spec(name, args), render_spec(peer[0], peer[1])]) + "]"
    return (
        f"<|im_start|>system\nYou are an assistant with tool access. Tools: {tools}\n"
        f"<|im_end|>\n"
        f"<|im_start|>user\n{request}\n<|im_end|>\n"
        f"assistant.tool_call\n{json.dumps(call_args, ensure_ascii=False)}\n<|im_end|>\n"
        f"tool\n{json.dumps(response, ensure_ascii=False)}\n<|im_end|>\n"
        f"assistant\n{answer}\n<|im_end|>"
    )


def render_document() -> str:
    n = len(FUNCTIONS) * 2
    texts = {f"trace-{i}": render_trace(i) for i in range(n)}
    if len(texts) != n:
        raise SystemExit(f"FAIL-CLOSED: {len(texts)} distinct trace keys for {n} traces")
    joined = sum(len(t) for t in texts.values())
    est = int(round(joined / CHARS_PER_TOKEN))
    if est < MIN_TOKENS:
        raise SystemExit(f"FAIL-CLOSED: {n} traces hold {joined} chars -> {est} estimated tokens, "
                         f"below MIN_TOKENS={MIN_TOKENS} (the depth this stratum is registered "
                         f"for)")
    doc = {
        "group": "tool_call",
        "kind": "agent_tool_call_trace",
        "generator": ("build_tool_call_corpus.py v1 (lane W15-B, 2026-12-16); shape inherited "
                      "from w9c-canary-l2/corpora/tool_call.json "
                      "(l2battery.py:constructed_prompt_groups v1)"),
        "construction": ("deterministic literal text, no RNG; two traces per listed function, "
                         "each rendering one single-turn function-calling exchange (tool specs, "
                         "user request, assistant tool call as one JSON object, tool response, "
                         "final answer that restates values only the response carries). The "
                         "assistant turn is a parseable JSON object, so the parse rule "
                         "l2battery.tool_call_functional() applies unchanged."),
        "provenance": ("constructed by W15-B as the >=4,090-token stratum of the tool_call group "
                       "registered in w9c-canary-l2/L2-PREREG-AMENDMENT-canary.md §4, which §8 "
                       "A-2 opens as 'a tool-call corpus at 4,090 tokens and above'. Same corpus "
                       "class as the registered 1,099-token stratum and the same caveat the canary "
                       "inherits from arXiv:2612.19731 (glaive-function-calling-v2 is 'synthetic, "
                       "largely single-turn function-calling data'): this file is synthetic by "
                       "construction rather than sampled from glaive, because the lane forbids "
                       "external fetches. It fills every registered depth up to 8,183 (L2.2's four "
                       "depths and L2.3); L2.4 (15,990), L2.5 (31,996) and L2.6 (179,996) stay "
                       "CORPUS_BLOCKED, and the 1,099-token stratum stays registered as the "
                       "shallow one."),
        "functions": [{"name": n_, "arguments": a_} for n_, a_ in FUNCTIONS],
        "expect_json": True,
        "texts": texts,
    }
    return json.dumps(doc, indent=1, ensure_ascii=False) + "\n"


def main(argv: list[str]) -> int:
    check = "--check" in argv[1:]
    unknown = [a for a in argv[1:] if a != "--check"]
    if unknown:
        raise SystemExit(f"usage: build_tool_call_corpus.py [--check]  (got {unknown})")
    text = render_document()
    if check:
        if not os.path.isfile(OUT):
            raise SystemExit(f"FAIL-CLOSED: {OUT} does not exist")
        with open(OUT, encoding="utf-8") as fh:
            if fh.read() != text:
                raise SystemExit(f"FAIL-CLOSED: {OUT} is not what this builder renders "
                                 "(regenerate it)")
        print(f"{OUT} matches this builder")
        return 0
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(f"wrote {OUT} ({len(text)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
