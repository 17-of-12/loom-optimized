# W11-D (deepseek-flash, read-only): how an L2 cell gets its numbers — summary

Full text in the session transcript. Key findings (all code-path pasted in the lane reply):
- A-2 is a CORPUS-LENGTH block, not a logprob block: tool_call corpus is 1,099 tokens; L2.2-L2.6 register
  depth >= 4,090; _pick_corpus refuses (`CORPUS_BLOCKED`, l2battery.py:665/704, early-return :2617).
- The no-logprob block is separate and hits plain_qa too: SDK contract says logprobs:null (no host
  logits channel on the text service, by contract); probe_logprobs path falls through because route_for()
  returns None for Port A (PACKAGES shape field is prose, layout None) -> IMPOSSIBLE_MISSING_INSTRUMENT.
- --execute emits ZERO requests unless a lane-supplied prompt file exists (with_groups returns files:[]).
- run_cell posts the whole file body as prompt (JSON corpus = raw JSON); seed hardcoded 7 (no --seed), so
  L2.7's "2 seeds" is unrunnable.
- Routes: (a) SDK logprobs - absent by contract; /v1/systemone bounded to 255 options; (b) paired capture
  via /v1/sequences - the modular r9700 package already has @inkling_capture_rows + head hook + card
  config gate, missing only the kind:"sequence" control program (P1, package work not SDK work);
  (c) C3 fingerprint + byte cell - the only live chat-endpoint route; L2.2 byte-only movable if reps fixed.
- Minimal window plan: Track D0 behavioural half (no SDK/package work; prompt files cut via /tokenize,
  exact 102 tokens; expected verdict IMPOSSIBLE with diagnostics recorded) and Track D1 KL half (needs P1);
  verdict rule G0-G5; honesty clause (0.00304 band measured over 184k positions vs 102 in the window ->
  bootstrap CI, UNINTERPRETABLE if straddles).
- Pre-existing findings: L2.2 reps mismatch (registered 3 vs 12 observations); serve-recipe/executor endpoint
  disagree (route_for None); group run emits zero requests without prompt files; no seed control; only
  tool-call evidence in /tmp and its two arms are identical strings.

## Friction

Retroactive addition (2026-12-16, per AGENTS.md section 4): the original run recorded no friction
lines in this report, so each list is written `none` explicitly instead of omitting the section.
Original text above untouched.

Unclear directions: none
Surprising defaults: none
Missing tooling: none
