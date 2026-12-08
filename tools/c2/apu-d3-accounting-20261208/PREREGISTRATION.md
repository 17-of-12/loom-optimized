# PRE-REGISTRATION — `apu-d3-accounting-20261208` (gate 4: is the d3 pool growth **held reservation** or **live-session state that is released**?)

Registered **before this window touches the box**, in one commit, and not edited afterwards except through
`## Amendments`. `analyze.py` parses the JSON block below and applies exactly what it says; `driver.py`
imports `analyze.py` rather than carrying a second copy of a threshold, a prompt builder, a moment schema or
a verdict rule (AGENTS §9 / trap 20: *a pre-registered rule computed by hand*). Every figure this window
quotes about another window is a registered input below, printed by the script, never typed into prose.

**Question (the one gate 3's ledger note leaves open).** Gate 3 (`apu-d3-distinct-20261208`, VOID) recorded
`committed` 28.659561 → 30.097061 → 31.659561 → 34.722061 GiB across four rounds — ~1.5 GiB per round — while
`cached` stayed at 0.013–0.049 GiB. The row-18 note names what would settle it: *"explaining the growth
(prefix-cache reservation versus a leak)"*. A cold round's own KV is ~9.3 GiB (registered below) yet
`committed` moved 1.44 GiB and the rest persisted. This window separates **held reservation** (the pool keeps
bookkeeping for work that is finished) from **live-session state** (the pool keeps what the in-flight
sessions hold, and gives it back when they end) with one restart and two cold rounds plus one deliberate
prefix-cache repeat.

<!-- REGISTRATION-JSON-BEGIN -->
```json
{
  "schema": 1,
  "window": "apu-d3-accounting-20261208",
  "title": "d3 pool accounting — held reservation vs released-on-completion: one restart, two distinct cold 4x60K rounds, one deliberate prefix repeat, one correct pool trim (strix-play, arm B program)",
  "registered_utc": "2026-12-08T17:12:00Z",
  "repo_path": "tools/c2/apu-d3-accounting-20261208",
  "lane_mode": "registered-then-executed",
  "artifact_paths": {
    "repo_dir": "tools/c2/apu-d3-accounting-20261208",
    "results_dir": "tools/c2/apu-d3-accounting-20261208/results",
    "synth_dir": "tools/c2/apu-d3-accounting-20261208/results/synth",
    "host_dir": "/home/austinsr/apu-d3-accounting-20261208",
    "host_dir_note": "host-side working directory for the request bodies (one per session, named by prompt sha — the ancestor's convention) and the serve log. Repo-side results/<runid>/ holds summary.json + analysis.txt, both written by the ONE write path in analyze.write_summary."
  },

  "lineage": {
    "gate_1": { "window": "apu-d3pool-residency-20261208", "prereg_sha256": "980f414e8d61d6eb5152a456c0f2247e14f469c427c2c7e48547ba89b54ef342", "verdict": "REFUSE (R1/R2)", "status": "STANDS, not amended, not re-judged. Its rule set (retention <= 1.00 GiB on a 28 GiB-derived ceiling) is not imported here." },
    "gate_2": { "window": "apu-d3-exhaustion-20261208", "prereg_sha256": "de96af247ee8f081c5d2ca4c3be1fd38b759bd277674f6caf44ec9ed1e74569e", "attempt": "20261208T125631Z", "verdict": "ADMIT", "status": "STANDS; its record is defective in the way row 18's correction documents (salt at the END of the filler, rounds 2-6 warm)." },
    "gate_3": { "window": "apu-d3-distinct-20261208", "prereg_sha256": "00a0819488f4768e8b63ec8f96015bb09cff1630f625effca4e377aeb7fea8ed", "attempt": "20261208T154604Z", "verdict": "VOID (V8, warm round 4)", "status": "STANDS, VOID. The growth series it recorded is this window's input; its rule set is not imported as a pass criterion." },
    "this_registration_is": "gate 4 on the same deck. It does not amend, relax or re-open gates 1-3, and edits none of their files (their three PREREGISTRATION.md shas are re-read at execution and must equal the values above).",
    "machinery_reused": "the primitive set proven on the box by gates 1-3 (ssh route, /v1/status pool read, sysfs vram read, `ss -tn` parser, dmesg counter, `systemctl show` reader, pinned serve route /home/austinsr/apu-rebase-l2-20261207/serve_deck.sh sha b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10, and the 45-byte x 5000 filler with the salt in FRONT, byte-identical to gate 3's base_filler/filler_reps/word offsets so the physical shape is the same). NOT reused: their rule sets or their analyzers."
  },

  "question": {
    "asked": "Is the ~1.5 GiB-per-round `committed` growth on the d3 deck (a) held reservation / retired pool bookkeeping that a finished session leaves behind, (b) live-session state that is released when the sessions end, or (c) neither — live state the pool can hand back on demand (trimmable)?",
    "answer_format": "one of VERDICTS below, decided by the numeric `decision_rule`, plus the per-moment table and the per-round cold evidence.",
    "why_one_restart_is_enough": "gate 3's own serve recorded the empty-cache baseline (committed 19.534561 / cached 0.013943 at the moment of a fresh d3 serve). A restart re-creates that baseline unambiguously, so every later GiB belongs to a named round, and M1-vs-M2 alone answers released-vs-held. Rounds B and C sharpen it: B separates per-distinct-prefix accumulation from a one-round jump, C (a byte-identical repeat of A) separates per-distinct-prefix cost from per-round cost."
  },

  "host": {
    "name": "strix-play", "ssh": "austinsr@192.168.6.143", "url": "http://192.168.6.143:8402", "port": 8402,
    "device": "gfx1151 (Strix Halo iGPU), PCI BDF 0000:c5:00.0",
    "units": ["loom-serve-apu", "loom-pool-guard-apu"],
    "allowed_peers": ["127.0.0.1", "::1", "0.0.0.0", "192.168.6.143"],
    "allowed_peers_note": "loopback + the host's own addresses. The driver's own control connection is captured from $SSH_CLIENT (never guessed) and tolerated; any other established peer on :8402 makes the run contaminated. The box is ours overnight (the primary user sleeps) but the driver's own connection check still decides — a refusal is never overridden.",
    "vram_probe": "cat /sys/bus/pci/devices/0000:c5:00.0/drm/card0/device/mem_info_vram_used /sys/bus/pci/devices/0000:c5:00.0/drm/card0/device/mem_info_vram_total",
    "vram_probe_note": "rocm-smi is absent (trap 43: identify by PCI BDF, never by an index a tool prints). vram here is the 1.0 GiB BAR aperture, NOT a pool proxy (docs/50 row 18) — read and reported at every moment, never used as one.",
    "ss_probe": "sudo -n ss -tn state established '( sport = :8402 )'",
    "serve_unit_probe": "systemctl show loom-serve-apu -p MainPID,ExecMainStartTimestamp,NRestarts,ExecStart",
    "guard_unit_probe": "systemctl show loom-pool-guard-apu -p MainPID,ExecMainStartTimestamp,NRestarts,ExecStart",
    "guard_journal_probe": "sudo -n journalctl -u loom-pool-guard-apu --since <window-start> --no-pager",
    "dmesg_probe": "sudo -n dmesg | grep -cE 'page fault|GCVM|gpu reset'",
    "metrics_probe": "curl -sS -m 10 http://127.0.0.1:8402/metrics (for loom_serve_model_active_requests, the settle condition)",
    "scratch": "/home/austinsr/apu-d3-accounting-20261208/",
    "scratch_note": "/tmp on this box is a 31 GB tmpfs shared with everything (trap 22); the repo-side results/ holds the artefacts. The one exception below is deliberate and named."
  },

  "subject": {
    "program_sha256": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3",
    "package": "/home/austinsr/models/Inkling-attnv2-pool64",
    "d3_deck": "/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json",
    "d3_deck_sha256": "6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07",
    "d3_model_id": "inkling-apu-pool64-d3-rebased",
    "d0_deck": "/home/austinsr/loom-decks/inkling-apu-pool64.json",
    "d0_deck_sha256": "890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d",
    "d0_model_id": "inkling-apu-pool64",
    "draft_depth": 3,
    "serve_tool": "/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh",
    "serve_tool_sha256": "b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10",
    "memory_bytes": "64gib", "pool_backing": "elastic", "pool_limit_bytes": 68719476736, "pool_limit_gib": 64.0,
    "live_at_registration": "d3, verified by ssh at 2026-12-08T17:08:13Z (not read from the ledger): loom-serve-apu active MainPID 742613 NRestarts 0 ExecMainStartTimestamp Tue 2026-12-08 10:46:06 EST, ExecStart --model=/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json; d3 deck sha 6db07d0a...9bef07, d0 deck sha 890fbb84...81a0d, serve tool sha b6e14985...4ee10, package llm.loom sha c8ab834b...4e8d6e3 — all four equal the registered values above.",
    "live_at_registration_pool": {
      "captured_utc": "2026-12-08T17:08:13Z",
      "note": "the first /v1/status read of the session, taken BEFORE any request was sent (raw kept in the header of the run's summary as `pre_run_status`). It is the elevated state gate 3 left behind and the value M0 must reproduce.",
      "retained": { "limit_bytes": 68719476736, "reserved_bytes": 101530050560, "committed_bytes": 37282529280, "abandoned_bytes": 0, "cached_bytes": 20328448, "pending_bytes": 0, "releasing_bytes": 0, "peak_bytes": 37282529280, "released_bytes": 2949120 },
      "storage": { "reserved_bytes": 412647424, "committed_bytes": 412647424, "abandoned_bytes": 0 },
      "parameters_primary": { "reserved_bytes": 18022285312, "committed_bytes": 18022285312, "pending_bytes": 0, "releasing_bytes": 0, "active": true, "phase": "ready", "pinned": true, "activations": 3, "deactivations": 0 },
      "registration": "ready", "compile_errors": 0, "model_ids": ["inkling-apu-pool64-d3-rebased"]
    }
  },

  "run": {
    "runid": "20261208T171500Z",
    "runid_pinned_reason": "the salts are derived from the runid, so pinning it puts the three salt values in this document instead of leaving them to be read off after the run (trap 44: a label is not evidence of its shape; here the shape is written down first).",
    "rounds": [
      { "id": "A", "prompt_round": 1, "expect": "cold", "purpose": "one cold 4x60K fill on the fresh process — the round whose cost M2-M1 measures" },
      { "id": "B", "prompt_round": 2, "expect": "cold", "purpose": "a DISTINCT second fill — M3-M2 separates a one-round jump from per-distinct-prefix accumulation" },
      { "id": "C", "prompt_round": 1, "expect": "warm", "purpose": "A's exact bytes again — a deliberate prefix-cache hit. If the growth is per DISTINCT prefix, a repeat adds ~0 (M4-M3). If A's prefix had already been released, C is cold instead, which is itself evidence for the released reading and is recorded as such." }
    ],
    "scope": "apu-d3-accounting-20261208",
    "salt_rule": "sha256('<scope>:<runid>:<prompt_round>')[:12]",
    "salt_len": 12,
    "prompt_rule_shape": {
      "base_filler": "The quick brown fox jumps over the lazy dog. ",
      "filler_bytes": 45,
      "filler_word_offsets": [0, 4, 11, 17, 21, 27, 32, 36, 40],
      "filler_reps": 5000,
      "instruction": "Reply with a short sentence about foxes."
    },
    "salts": { "A": "7a4704b35727", "B": "0e6e21ef7681", "C": "7a4704b35727" },
    "salts_note": "C's salt is A's by construction — C re-sends A's prompt (which embeds A's salt). That is the point of the repeat, not a duplicated-salt defect: gate 3's V8 forbids a repeated salt only when the round was supposed to be distinct.",
    "prompt_rule": "PROMPT(r) = '[registration apu-d3-accounting-20261208 run <runid> round <r> of 3 salt <salt>]' + '\\n' + rotate(base_filler, word_offset(salt)) * 5000 + '\\n' + 'Reply with a short sentence about foxes.'; base_filler 'The quick brown fox jumps over the lazy dog. ' (45 B), word offsets [0,4,11,17,21,27,32,36,40], offset index = int(salt[0:4],16) % 9 (four hex characters, not the ancestor's two: two characters spread over nine offsets collide often — for this runid rounds A and B both land on index 5 with the two-character rule, which would make their 225,000-byte bodies identical despite different markers) — byte-identical construction to gate 3 (45x5000 = 225,000 B of filler), so the physical KV cost per session is the same shape as every prior record on this deck. Built by analyze.prompt_for(runid, prompt_round, reg): the ONE builder the driver uses and the analyzer re-derives.",
    "session_spec": { "endpoint": "/v1/chat/completions", "max_tokens": 64, "temperature": 1.0, "stream": false, "sessions_per_round": 4, "per_session_timeout_s": 900 },
    "cold_evidence": "per session the driver records the whole `usage` object, so `usage.prompt_tokens_details.cached_tokens` is a measured value and its absence a measured absence. Round A/B must show cached_tokens == 0 for all four sessions (gate 3's 512-token allowance is not needed: with the salt in front the correct value is exactly 0); a nonzero A or B voids (INCOMPLETE). Round C must show cached_tokens > 0 on at least one session to count as the intended prefix hit; if all four read 0 AND the wall is in the cold band (>= 120 s), C is recorded `repeat_was_cold` — the repeat did not hit the cache, so A's prefix was gone.",
    "round_during_snapshot": "each round also captures one status read while its sessions are in flight (`rounds[r].during`), because the post-round moment alone cannot tell live-session state from retired state — the question this window exists to answer.",
    "restart": {
      "command": "cd /home/austinsr/apu-rebase-l2-20261207 && PROBE_TIMEOUT=2400 /home/austinsr/apu-rebase-l2-20261207/serve_deck.sh /home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json inkling-apu-pool64-d3-rebased 64gib d3accounting",
      "tool_sha_verified_first": "b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10",
      "backups_it_creates": "/home/austinsr/deploy-backups/loom-serve-apu.service.pre-d3accounting.<UTC> and .../loom-pool-guard-apu.service.pre-d3accounting.<UTC> (+ sidecars), and it restores both and exits non-zero if the serve does not come up ready with a working completion (trap 29)",
      "why_this_and_not_strix_stop": "strix-stop/strix-start explicitly never touch loom-serve-apu / loom-pool-guard-apu (their headers say so), so they cannot restart the subject service. A bare `systemctl restart loom-serve-apu` restarts without verifying; the pinned route restarts AND verifies registration + compile errors + a real 17x23->391 completion AND reverts its own backups on failure, which is what 'never leave the service stopped' needs. Gate 3 used the same route (14.514 s).",
      "side_effect_recorded": "the route's own completion probe is ~8 tokens of traffic before M1 is read; gate 3's serve recorded cached 0.013943 / committed 19.534561 with the same probe, so the baseline includes it and says so."
    },
    "wall_budget": {
      "estimate_s": 620,
      "breakdown": "serve/restart 15 s (measured 12-14.9 s in gates 1-3) + 2 cold rounds x 151.7 s (measured 151.5-152.974 s) + 1 repeat round ~14 s (measured 13.75-13.94 s warm) + 3 settles x (poll up to 240 s + 25 s grace, typically ~30 s) + ~20 status/unit probes x 2 s + trim 2 s",
      "ceiling_s": 2700,
      "rule": "wall > ceiling_s -> INCOMPLETE (a hang is not a result; trap 29/40). Ceiling is 4.4x the estimate and its job is to catch a hang, not to describe the typical case."
    }
  },

  "moments": {
    "M0": "pre-restart, the current elevated state (must reproduce the registered 37282529280 committed / 20328448 cached unless something outside the window touched the pool; a disagreement is reported, not smoothed)",
    "M1": "immediately after the registered restart returns ready, before any round is fired — the baseline every delta is measured from",
    "M2": "after round A completes AND its settle window closes with active == 0",
    "M3": "after round B (distinct content) completes AND its settle window closes",
    "M4": "after round C (A's exact bytes, the deliberate repeat) completes AND its settle window closes",
    "M5": "after the registered /v1/pools/trim request returns, at rest (active == 0 at the read)",
    "schema": ["moment", "ts", "retained_limit_bytes", "retained_reserved_bytes", "retained_committed_bytes",
               "retained_cached_bytes", "retained_pending_bytes", "retained_releasing_bytes",
               "retained_released_bytes", "retained_abandoned_bytes", "storage_reserved_bytes",
               "storage_committed_bytes", "workspace_reserved_bytes", "workspace_committed_bytes",
               "workspace_free_bytes", "workspace_slab_count", "param_primary_reserved_bytes",
               "param_primary_committed_bytes", "param_primary_pending_bytes", "param_primary_releasing_bytes",
               "param_primary_active", "param_primary_phase", "registration", "compile_errors", "error_code",
               "models", "models_http", "vram_used_bytes", "vram_total_bytes", "dmesg_gpu_events",
               "peers", "peers_raw", "serve_main_pid", "serve_nrestarts", "guard_main_pid", "context"],
    "schema_rule": "every moment carries every field. A field the endpoint does not answer is recorded null and the check that reads it reports it as unreadable — nothing is defaulted into a pass (a missing number is a measurement, not a zero).",
    "source": "server.resources.pools[0] (retained / storage / workspace) + data[0].loom.parameters.primary + data[0].loom.registration/compilation/errors + data[].id — one /v1/status read per moment; never /metrics for pool numbers (no pool numbers there) and never /v1/models for capacity (trap 25b: no capacity_tokens on this SDK)."
  },

  "settle": {
    "poll_interval_s": 5,
    "poll_max_s": 240,
    "grace_s": 25,
    "definition": "after a round's last session returns, poll every 5 s (max 240 s) until BOTH active sources read 0 — `data[0].loom.status.active_requests` from /v1/status and `loom_serve_model_active_requests` from /metrics — then hold SETTLE_GRACE_S = 25 s and read the moment.",
    "why_both_sources": "the guard's own working definition of idle is `/metrics loom_serve_model_active_requests == 0` (loom-pool-guard.py:216). Requiring the same number from the status endpoint too means the window uses the supervisor's own notion of idle rather than inventing one.",
    "why_grace": "25 s is one guard tick plus a second: long enough that a trim the guard would have taken has been taken and recorded in the settle window (so a plateau caused by the supervisor is attributed to the supervisor), short enough that the read still belongs to the round rather than to whatever comes next.",
    "guard_watch": "the guard journal for each settle window is captured with the moment; `action=trim` / `action=pin` / `action=restart` inside it are attributed to that moment (the ancestor's lesson: a pool emptied by the supervisor is not the pool's own eviction).",
    "failure_to_settle": "if the sources never both read 0 within 240 s, the round is inadmissible (INCOMPLETE) and the moment is read anyway and recorded."
  },

  "trim_contract": {
    "asked_by_this_task": "docs/50 row 9 records that a window POSTed an empty body to /v1/pools/trim and got HTTP 400, so the correct request shape was unknown. Find it, and say whether the guard sends a shape the server accepts.",
    "discovered_utc": "2026-12-08T17:08:40Z (a probe ladder run on the live service; the 400s mutate nothing and the one 200 is recorded below and in M5's ancestor evidence)",
    "probes": [
      { "body": "(no body)",                 "http": 400, "response": {"error": {"message": "missing object {", "type": "loom_route_error"}} },
      { "body": "[]",                        "http": 400, "response": {"error": {"message": "missing object {", "type": "loom_route_error"}} },
      { "body": "null",                      "http": 400, "response": {"error": {"message": "missing object {", "type": "loom_route_error"}} },
      { "body": "not-json",                  "http": 400, "response": {"error": {"message": "missing object {", "type": "loom_route_error"}} },
      { "body": "{}",                        "http": 400, "response": {"error": {"message": "trim requires pool and target_bytes", "type": "loom_route_error"}} },
      { "body": "{\"pool\":\"pool\"}",       "http": 400, "response": {"error": {"message": "trim requires pool and target_bytes", "type": "loom_route_error"}} },
      { "body": "{\"pool\":\"bogus\",\"target_bytes\":0}", "http": 404, "response": {"error": {"message": "unknown trim pool 'bogus'", "type": "loom_route_error"}} },
      { "body": "{\"pool\":\"pool\",\"target_bytes\":0}",  "http": 200, "response": "the pool object itself: {\"target_bytes\":0,\"pool\":{\"key\":\"pool\",\"devices\":[0],\"memory\":{\"retained\":{...},\"storage\":{...},\"workspace\":{...}}}} — the response body IS the post-trim pool record (retained.committed 37282529280, cached 30171136, releasing 8267304960, released 1757622272, workspace.committed 6522474496 of 8277147648 free)", "mutates": true }
    ],
    "correct_request": "POST /v1/pools/trim with JSON body {\"pool\":\"pool\",\"target_bytes\":<int>} and Content-Type: application/json. `pool` must be the pool key the status endpoint reports (`pool`), `target_bytes` is required (0 = shed everything reclaimable). A body that is absent, not an object, or missing either key is 400; a well-formed object naming an unknown pool is 404.",
    "docs_50_row_9_explained": "the 400 was exactly this: an empty body -> `missing object {`. The contract needs both keys; there is no no-body form.",
    "guard_payload": "loom-pool-guard.py:218 sends POST /v1/pools/trim {\"pool\":\"pool\",\"target_bytes\":0} — the accepted shape, and the journal proves it: `action=trim http=200` six times in the last 30 h (06:02-10:46 window), `warn=trim_failed` zero times.",
    "guard_finding": "the guard's trim is NOT silently failing (this closes the question the task poses); it trims, its log records the resulting drop, and at 08:17:38-08:18:38Z three consecutive trims moved committed 28.66 -> 21.60 -> 21.60 -> 21.60 GiB with cached 3.19 -> 2.20 -> 1.89, i.e. a trim demonstrably releases committed. That is why M5 must be measured, not assumed.",
    "mutating_probe_discipline": "the one 200 in the ladder ran BEFORE the run and is therefore recorded as the pre-run investigation, not as M5. M5 is produced by the driver's own registered request after M4."
  },

  "decision_metric": "retained.committed_bytes (GiB, round 6) at each moment — the same series gates 1-3 recorded and the one the ~1.5 GiB/round growth refers to. retained.reserved_bytes is reported at every moment (it reads 94.56 GiB at M0 against a 64.0 GiB limit, which is elastic virtual reservation, not a commit) and is NOT the decision metric.",
  "decision_rule": {
    "verdicts": ["FAILURE", "INCOMPLETE", "RELEASED", "TRIMMABLE", "HELD", "AMBIGUOUS"],
    "release_max_gib": 0.25,
    "hold_min_gib": 1.0,
    "trim_release_min_gib": 0.5,
    "plateau_tol_gib": 0.25,
    "self_release_min_gib": 1.0,
    "self_release_term": "A VERDICT TERM, printed in the verdict block beside VERDICT/RULE APPLIED, not in a footnote: SELF-RELEASE = -(M4 - M3) in GiB, the `retained.committed` the pool gave back between round B's settle and round C's settle — before the registered trim request. When it exceeds `self_release_min_gib` the report must state it in the verdict and say who did it: an `action=trim` recorded in round C's settle window attributes the release to loom-pool-guard-apu (the ancestor lesson in `settle.guard_watch`: a pool emptied by the supervisor is not the pool's own eviction), and only with no trim recorded there may it be called unsolicited. The term never changes a verdict word: the six VERDICTS, the four numeric thresholds and the precedence order below are untouched, the term is an addition computed for every verdict including FAILURE and INCOMPLETE, and an unmeasurable M4 - M3 is reported as unmeasurable rather than defaulted to zero. It is calibrated on the same scale as `hold_min_gib`: a return of at least the size the rule calls a hold is worth naming.",
    "precedence": [
      "FAILURE — any failure signature at any moment, round or session (see failure_signatures). Consequence: d3 is withdrawn and the box returns to d0.",
      "INCOMPLETE — the schema is incomplete (a required moment or field is missing/unreadable), the recorded prompts/salts are not what prompt_rule produces, a round's sessions are not the registered shape, round A or B was warm, the wall exceeded the ceiling, or a foreign peer contaminated the run. Consequence: the question stays open; never reported as FAILURE and never as a pass.",
      "RELEASED — (M2 - M1) <= 0.25 GiB: the round's own state went back when its sessions ended, so the elevated reading is in-flight/held bookkeeping and not a leak (and gate 3's growth curve needs re-reading).",
      "TRIMMABLE — (M2 - M1) >= 1.0 GiB and (M4 - M5) > 0.5 GiB: the growth is held, and a correct trim hands it back — the state is reclaimable, so the guard could have reclaimed it and the guard's trim payload becomes part of the finding.",
      "HELD — (M2 - M1) >= 1.0 GiB and (M4 - M5) <= 0.5 GiB: the growth is held and a trim does NOT release it — a reservation the pool keeps for work that is finished.",
      "AMBIGUOUS — 0.25 < (M2 - M1) < 1.0 with nothing else deciding: between the two registered thresholds, reported as such rather than rounded to either side."
    ],
    "supporting_numbers_always_printed": ["M3 - M2 (does it accumulate per distinct prefix)", "M4 - M3 (does a repeated prefix add anything; expected ~0 under HELD)", "SELF-RELEASE (M4 - M3) with its attribution, printed in the verdict block whenever it is measurable", "classify([M1,M2,M3,M4]) flat|jump|plateau|monotonic|mixed with PLATEAU_TOL 0.25", "per-round cached_tokens and wall_s (the cold proof)", "M4-M5 and the trim response", "max(reserved_bytes) over the moments"],
    "note_on_overlap": "the task's three numeric rules are checked in the order written above: the release test first, then the held branch, and inside the held branch the trim test chooses TRIMMABLE from HELD. A value strictly between 0.25 and 1.0 is its own registered verdict rather than a rounding decision.",
    "never_a_mean_of_means": "every multi-moment quantity is a difference or a max plus a classification. analyze.py --selftest greps its own source for mean/average/median/statistics and fails if one appears (trap 20)."
  },

  "amendments": [
    {
      "utc": "2026-12-08T18:35:00Z",
      "supersedes_sha256": "2a39beb548ef0e421525f2f06f9d63bed30be17be975d337095e5d771cf03191",
      "change": "adds decision_rule.self_release_min_gib = 1.0 and the SELF-RELEASE verdict term (analyze.py:self_release_term), printed in the verdict block of analysis.txt",
      "changes": "nothing else: no threshold, no verdict word, no precedence branch, no moment field, no prompt rule",
      "why": "the run 20261208T171500Z recorded M4 - M3 = -6.1875 GiB — 6.19 GiB of committed returned between the two settles while the registered trim released nothing (M4 = M5 to the byte) — and the registered rule had no term for it, so the finding could only reach a report as prose. The term now makes it a reported verdict term in its own right.",
      "runs_recorded_against_the_superseded_sha": ["20261208T171500Z"],
      "reproduction_rule": "a summary whose prereg_sha256 equals a `supersedes_sha256` named here stays admissible and renders with a NOTE line naming the amendment; any other sha is still INCOMPLETE. analyze.py --selftest carries the negative control, and also checks that the recorded run still judges HELD.",
      "attribution_note": "the amendment records what the superseded run's own data says about that 6.19 GiB: round C's settle window carries `2 action=trim`, so the release is attributable to loom-pool-guard-apu, not to the pool acting unaided. The ledger's prose for row 18 says \"came back on its own\"; the term prints the attribution beside the number rather than repeating either phrasing."
    }
  ],

  "failure_signatures": {
    "deck_state": "data[0].loom.registration != 'ready' at any moment (the M0 read, the M1 read, any round's before/during/after or the trim read) — 'failed' is the terminal state of trap 45; a non-null data[0].loom.error.code (code 8 = residency waiting for capacity, code 3 = deck range); /v1/models empty or not containing the model the live deck publishes (HTTP 200 alone is not readiness, trap 25b); server.resources.listeners[].waiting_for_capacity == true",
    "session": "any session with http_status 503, or a body matching 'waiting for capacity', or a curl failure on a session while the service itself reads ready (a refused burst is a RESULT, not a harness problem)",
    "gpu": "the dmesg 'page fault|GCVM|gpu reset' count rises above the M0 baseline (trap 46: a GPU fault is a different failure mode and must not be reported as an answer to this question)",
    "guard": "any `action=restart` by loom-pool-guard-apu inside the run window, a rise in its NRestarts, or a logged state=failed / unreachable / model_absent / error=restart_failed (the supervisor restarting the serve is a supervised failure)",
    "serve_process": "loom-serve-apu's MainPID changes anywhere in the run other than at the registered restart (exactly one change is expected and is recorded with the restart record), or the unit leaves `active`, or serve_deck.sh returns non-zero / its completion probe fails / it reverts its own backups",
    "rule": "the first failure found decides FAILURE and the run is withdrawn; the report names which signature and in which moment it appeared."
  },

  "restore": {
    "registered_before_restart": true,
    "order": "the driver writes results/<runid>/post_restore.json = {\"pending\": true} and installs atexit + SIGINT + SIGTERM handlers BEFORE the restart is issued, then upgrades the file to the real end-state record as each moment is captured. An aborted run is therefore judgeable and the service it left is named.",
    "arm_rule": {
      "no_failure": "keep — d3 stays served and is verified in place (deck sha, program sha, non-empty /v1/models containing inkling-apu-pool64-d3-rebased, registration ready, compile_errors 0, the 17x23->391 completion, both units active, MainPID, vram, dmesg, pool). No second restart to 'verify' a deck that is already live: that would erase the pool state the window just measured.",
      "failure": "served — the registered d0 deck: `cd /home/austinsr/apu-rebase-l2-20261207 && PROBE_TIMEOUT=1200 /home/austinsr/apu-rebase-l2-20261207/serve_deck.sh /home/austinsr/loom-decks/inkling-apu-pool64.json inkling-apu-pool64 64gib rollback-d3`, then verify (deck sha 890fbb84..., program sha c8ab834b..., /v1/models contains inkling-apu-pool64, a real completion, both units active, MainPID, vram, dmesg, pool).",
      "failure_command": "cd /home/austinsr/apu-rebase-l2-20261207 && PROBE_TIMEOUT=1200 /home/austinsr/apu-rebase-l2-20261207/serve_deck.sh /home/austinsr/loom-decks/inkling-apu-pool64.json inkling-apu-pool64 64gib rollback-d3",
      "action_values": ["keep", "served", "pending"]
    },
    "never": "no systemctl outside serve_deck.sh, no other unit touched, no deck field other than draft_depth, nothing on the casper card, no program change (deck only), never a stop left behind (trap 29)."
  },

  "gates_untouched": {
    "gate_1_dir": "tools/c2/apu-d3pool-residency-20261208", "gate_2_dir": "tools/c2/apu-d3-exhaustion-20261208", "gate_3_dir": "tools/c2/apu-d3-distinct-20261208",
    "rule": "this window creates only its own directory. The three PREREGISTRATION.md shas above are re-read at execution time and recorded in the summary; a mismatch is INCOMPLETE, and their results directories are never written by this window.",
    "ledger": "lean-kernel docs/34-DEPLOYMENT-LEDGER.md row 18's body is not edited; a dated note is appended under it (the file's own convention for post-row notes)."
  },

  "out_of_scope": [
    "speed: composite tok/s and decode ratios belong to apu-deployed-d3-decode-20261207 and are not recomputed here",
    "the program, the package, any deck field other than the deck choice itself, the casper card, inference infrastructure",
    "numerics beyond the 17x23 -> 391 completion the serve and the end state require",
    "gates 1-3's files, results and verdicts"
  ]
}
```
<!-- REGISTRATION-JSON-END -->

## 1. What the run produces

`results/<runid>/` — `summary.json` (the registration sha, the pre-run status, the restart record, all six
moments, the three rounds with per-session `usage`, the trim record, `post_restore`) and `analysis.txt`
(rendered by `analyze.render` from that summary — the report pastes the analyzer rather than restating it).
Every write is `.tmp` + fsync + rename through the one write path, and `results/LATEST` is re-pointed by the
same code (trap 36: never judge a file a run did not write).

`results/synth/<case>/` holds the nine fixture summaries the `--selftest` judges (released / held / trimmable /
failure / ambiguous / incomplete_missing_moment / incomplete_warm_round_a, plus the two SELF-RELEASE cases
`self_release_pool` and `self_release_supervisor`) through the same `evaluate()` a live run goes through.

## 2. Amendments

**2026-12-08T18:35Z — adds the SELF-RELEASE verdict term** (the JSON block above carries the machine-readable
form, with the superseded document sha `2a39beb548ef0e42…`). `decision_rule.self_release_min_gib = 1.0` and
`analyze.py:self_release_term`, rendered in the verdict block of `analysis.txt` immediately under
`RULE APPLIED`, with the corroboration (committed, the pool's own `released` counter, the workspace) and the
attribution (a `action=trim` in round C's settle window belongs to loom-pool-guard-apu).

It changes no threshold, no verdict word, no precedence branch, no moment field and no prompt rule; it is
computed for every verdict, including FAILURE and INCOMPLETE. The reason it was not registered on 2026-12-08
17:12 is that the rule set had no way to say \"the pool gave 6.19 GiB back between the rounds and our trim
gave nothing\" — the run recorded it, the report could only narrate it.

Reproduction of a pre-amendment run: a summary whose `prereg_sha256` names a superseded sha listed above
stays admissible and prints a `NOTE:` line saying so; any other sha is still INCOMPLETE (`--selftest` holds
that negative control, and that `results/20261208T171500Z/` still judges **HELD**, the word it shipped with).
