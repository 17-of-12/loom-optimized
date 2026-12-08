# PRE-REGISTRATION — apu-d3-exhaustion-20261208 (the `draft_depth 3` **pool-exhaustion** gate, second registration)

Registered **before the box is touched in this window**, in one commit, and not edited afterwards except
through `## Amendments`. This file is the single source of truth for **its own** decision rule:
`analyze.py` in this directory parses the JSON block below and applies exactly what it says, and
`driver.py` imports `analyze.py` rather than carrying a second copy of a threshold (the trap-20 defect
class: a pre-registered statistic computed by hand).

Per AGENTS §9b every figure this window quotes about another window is a registered constant in the block
below, printed by the script, never typed into prose.

**This is a second, different gate. It does not amend, relax, reinterpret or re-open the first one** —
see `lineage` below and `## 2`.

<!-- REGISTRATION-JSON-BEGIN -->
```json
{
  "schema": 1,
  "window": "apu-d3-exhaustion-20261208",
  "title": "draft_depth 3 pool-exhaustion gate (distinct-content) — strix-play, arm B program, 6 rounds of 4x60K",
  "registered_utc": "2026-12-08T11:28:29Z",
  "repo_path": "tools/c2/apu-d3-exhaustion-20261208",
  "lane_mode": "registered-then-executed",

  "lineage": {
    "first_registration": {
      "window": "apu-d3pool-residency-20261208",
      "prereg_sha256": "980f414e8d61d6eb5152a456c0f2247e14f469c427c2c7e48547ba89b54ef342",
      "attempt": "20261208T110236Z",
      "verdict": "REFUSE (R1/R2)",
      "status": "STANDS. Not edited, not amended, not relaxed, not reinterpreted by this window. Its results/ directory and its PREREGISTRATION.md are not touched by anything in this lane.",
      "measured": {
        "pool_cached_baseline_gib": 0.013943,
        "pool_cached_after_burst_1_gib": 0.038979,
        "pool_cached_after_burst_2_gib": 3.282143,
        "retention_gib": 3.268,
        "pool_committed_max_gib": 28.784561,
        "sessions": 8,
        "prompt_tokens_per_session": 60026,
        "dmesg_gpu_events": 0,
        "vram_gib": "0.5094 used / 1.0 total (BAR aperture; trap 43 — the pool is swap-backed and is read separately from vram)",
        "production_after": "restored to draft_depth 0 (c8ab834b...), verified with the 17x23->391 probe, both units active"
      },
      "why_a_second_registration_is_legitimate": "the first gate's ceiling (1.00 GiB) was borrowed from the 28 GiB casper deck, where 21.406 GiB retained against 26.8 of 28.0 committed produced a terminal `registration: failed` / `error.code 8`. This deck is 64 GiB with a 48.00 GiB registered ceiling and reached 28.785 committed at d3 — 19 GiB of headroom — and its own round data shows the mechanism is content-driven, not per-burst-constant (burst 1 added 0.025 GiB, burst 2 added 3.243). The first gate answered 'is retention under 1 GiB' (no). The operational question was never that; it is whether repeated distinct content drives this deck into a terminal state or the pool evicts cleanly. Different hypothesis, different failure signature, therefore its own record with its own sha.",
      "not_a_loosening": "the first gate's rules R1 (retention <= 1.00 GiB) and R2 (burst-to-burst growth <= 0.25 GiB) are NOT imported here and are not restated as pass criteria here; this file cannot change their verdict. Nothing in this registration is a re-parameterisation of R1: no rule in `decision_rule` below is a retention ceiling. The `E1..E4` rules test terminal state, committed headroom, a content-proportional cached bound and guard intervention — four quantities the first registration did not judge."
    },
    "machinery_reused": "driver primitives (ssh/http_get/sha_on_box/jdump/write_log/pool_snapshot/vram_from/as_int/ss_peers/peer_ips/peer_allowlist, the gate-document builder that generates its table from the registration, and the pinned serve route /home/austinsr/apu-rebase-l2-20261207/serve_deck.sh b6e14985...). The rule set is NOT reused: analyze.py in this directory is written against this file's `decision_rule`, and the ancestor's analyze.py is not imported from here.",
    "docs_50_row_16": "lean-kernel `docs/50-OPEN-ITEMS.md` row 16 (category build-tooling): `concbench.py` builds its sessions deterministically with no per-run salt, so a second burst in the same server session is served from the prefix cache and measures a warm repeat, not a second cold workload. The first registration's two bursts sent byte-identical prompts (its own log shows burst 2 at 12.5 s against burst 1 at 150.9 s — the warm path). Distinctness is the independent variable of THIS gate, so the salt is registered and verified by hash rather than assumed."
  },

  "host": {
    "name": "strix-play",
    "ssh": "austinsr@192.168.6.143",
    "url": "http://192.168.6.143:8402",
    "port": 8402,
    "device": "gfx1151 (Strix Halo iGPU)",
    "units": ["loom-serve-apu", "loom-pool-guard-apu"],
    "allowed_peers": ["127.0.0.1", "::1", "0.0.0.0", "192.168.6.143"],
    "allowed_peers_note": "loopback + the host's own address; the driver's own control connection is captured as `controller_peer` (read from $SSH_CLIENT, never guessed) and tolerated; any other established peer on :8402 makes the run contaminated (V3). The driver's connection check decides — a refusal is never overridden.",
    "vram_probe": "cat /sys/bus/pci/devices/0000:c5:00.0/drm/card0/device/mem_info_vram_used /sys/bus/pci/devices/0000:c5:00.0/drm/card0/device/mem_info_vram_total",
    "vram_probe_note": "rocm-smi is absent on this box; the sysfs read through the device's own PCI path keeps trap 43 (identify the device by BDF, never by the index a tool prints) and needs no sudo. Verified read 2026-12-08: 545288192 / 1073741824 bytes (the BAR aperture — the served model's residency is GTT, docs/50 row 18, so vram is read and reported but is not a pool proxy).",
    "ss_probe": "sudo -n ss -tn state established '( sport = :8402 )'",
    "serve_processes_probe": "ps -eo pid=,comm= | awk '$2 ~ /^loom[-_]serve/ {print $1, $2}'",
    "serve_unit_probe": "systemctl show loom-serve-apu -p MainPID,ExecMainStartTimestamp,NRestarts",
    "guard_unit_probe": "systemctl show loom-pool-guard-apu -p MainPID,ExecMainStartTimestamp,NRestarts,ExecStart",
    "guard_journal_probe": "sudo -n journalctl -u loom-pool-guard-apu --since <window-start> --until <window-end> -o short-iso --no-pager",
    "dmesg_probe": "sudo -n dmesg | grep -cE 'page fault|GCVM|gpu reset'",
    "scratch": "/home/austinsr/",
    "scratch_note": "userspace /tmp is a 31 GB tmpfs shared with everything (trap 22); every artefact of this window lands in the repo under results/<runid>/, and the run's own ssh-side scratch is under /home/austinsr/."
  },

  "subject": {
    "program_sha256": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3",
    "package": "/home/austinsr/models/Inkling-attnv2-pool64",
    "d0_deck": "/home/austinsr/loom-decks/inkling-apu-pool64.json",
    "d0_deck_sha256": "890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d",
    "d0_model_id": "inkling-apu-pool64",
    "d3_deck": "/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json",
    "d3_deck_sha256": "6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07",
    "d3_model_id": "inkling-apu-pool64-d3-rebased",
    "lever": "deck field only: draft_depth 0 -> 3 (valid 0..7 per prepare.loom:95 @require draft_depth <= 7, code 3); no program change, no inference-infrastructure change",
    "draft_depth": 3,
    "from_draft_depth": 0,
    "serve_tool": "/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh",
    "serve_tool_sha256": "b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10",
    "memory_bytes": "64gib",
    "pool_backing": "elastic",
    "pool_limit_bytes": 68719476736,
    "pool_limit_gib": 64.0
  },

  "gate": {
    "purpose": "the pre-flight the driver refuses to run without. The table and the implementation are one list: driver.py builds its gate output by iterating the entries below and refuses any entry it cannot evaluate (the ancestor Amend-1 defect class: a gate table whose thresholds differed from the registered ones). Fifteen inherited checks plus three this rule set needs (SERVE_UNIT, GUARD_BASELINE, GUARD_MODEL) — the two unit baselines are what V7 and E4 compare against, so they are captured before the serve and not after.",
    "state_fields": ["hostname", "units", "serve_processes", "serve_unit", "serve_unit_raw",
                     "guard_unit", "guard_unit_raw", "ss_established_raw", "ss_established",
                     "controller_peer", "dmesg_gpu_events", "vram_raw", "vram_used_gib",
                     "vram_total_gib", "serve_tool_sha", "live_deck", "d0_deck_sha", "d3_deck_sha",
                     "program_sha", "models_http", "models", "status", "pool"],
    "state_source": "a live probe runs the registered probes over ssh + HTTP; a captured or simulated state is a JSON object carrying these fields (--state FILE / PG_STATE) and a missing field makes the check that reads it FAIL rather than pass. --ss TEXT|FILE (PG_SS) overrides only the ss output.",
    "checks": [
      { "id": "HOSTNAME", "rule": "hostname == host.name", "registered": "strix-play", "reads": ["hostname"] },
      { "id": "UNITS", "rule": "every entry of host.units is active", "registered": "loom-serve-apu, loom-pool-guard-apu", "reads": ["units"] },
      { "id": "SERVE_PROCESSES", "rule": "exactly one loom-serve process (one server per device; a second one exits 1 silently)", "registered": "1", "reads": ["serve_processes"] },
      { "id": "SERVE_UNIT", "rule": "loom-serve-apu's MainPID / ExecMainStartTimestamp / NRestarts are readable — this is the baseline V7 compares every round against, so it is captured before the serve, not after", "registered": "readable", "reads": ["serve_unit", "serve_unit_raw"] },
      { "id": "GUARD_BASELINE", "rule": "loom-pool-guard-apu's MainPID / ExecMainStartTimestamp / NRestarts are readable (the guard is LEFT ENABLED — it is production's guard — and this is the baseline E4 and V7 compare against)", "registered": "readable", "reads": ["guard_unit", "guard_unit_raw"] },
      { "id": "GUARD_MODEL", "rule": "the live guard's --model= names the model the live deck publishes (a guard left watching the other deck after an interrupted swap supervises the wrong server)", "registered": "the model id of the live deck", "reads": ["guard_unit", "models", "live_deck"] },
      { "id": "QUIET", "rule": "no established peer on :8402 outside host.allowed_peers plus the state's controller_peer", "registered": "no foreign peer", "reads": ["ss_established", "controller_peer"] },
      { "id": "MODELS_NON_EMPTY", "rule": "/v1/models data is non-empty — HTTP 200 alone is NOT readiness (trap 25b)", "registered": "non-empty", "reads": ["models", "models_http"] },
      { "id": "MODELS_LIST_ARM", "rule": "the model id of the deck the live unit points at is the one listed", "registered": "d0_model_id or d3_model_id, by live_deck", "reads": ["models", "live_deck"] },
      { "id": "REGISTRATION", "rule": "/v1 status loom.registration == ready", "registered": "ready", "reads": ["status"] },
      { "id": "COMPILE_ERRORS", "rule": "/v1 status loom.compilation.errors == 0", "registered": "0", "reads": ["status"] },
      { "id": "SERVE_TOOL_SHA", "rule": "serve tool sha256 == subject.serve_tool_sha256", "registered": "b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10", "reads": ["serve_tool_sha"] },
      { "id": "D0_DECK_SHA", "rule": "d0 deck sha256 == subject.d0_deck_sha256", "registered": "890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d", "reads": ["d0_deck_sha"] },
      { "id": "D3_DECK_SHA", "rule": "d3 deck sha256 == subject.d3_deck_sha256", "registered": "6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07", "reads": ["d3_deck_sha"] },
      { "id": "PROGRAM_SHA", "rule": "package llm.loom sha256 == subject.program_sha256 — read, never inferred from the deck", "registered": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3", "reads": ["program_sha"] },
      { "id": "LIVE_DECK", "rule": "the live unit's --model= points at a registered deck; a box left on the d3 deck by an interrupted run needs its own disposition, not a second swap", "registered": "d0_deck or d3_deck", "reads": ["live_deck"] },
      { "id": "VRAM_BASELINE", "rule": "vram used/total readable through host.vram_probe (the 64 GiB pool is swap-backed and exceeds the card, so pool and vram are read separately — trap 43, docs/50 row 18)", "registered": "readable", "reads": ["vram_raw", "vram_used_gib", "vram_total_gib"] },
      { "id": "DMESG_BASELINE", "rule": "the dmesg GPU-event count is readable — it is the baseline V4 compares the post-run count against", "registered": "readable", "reads": ["dmesg_gpu_events"] },
      { "id": "POOL_BASELINE", "rule": "the pre-flight pool record carries every field in measurement.snapshot_fields and the registered limit — a reading from a differently sized pool is not this window's measurement, and `pool` is the field every later rule measures against", "registered": "subject.pool_limit_gib (64.0) and subject.pool_backing (elastic)", "reads": ["pool"] }
    ]
  },

  "hypothesis": {
    "id": "H2",
    "text": "Serving the deployed arm B program (c8ab834b...) from the draft_depth 3 deck, six consecutive rounds of 4x60K **distinct** content either (a) complete with every session served, the service `ready` with a non-empty /v1/models after every round, `committed` inside the registered ceiling and no unexplained serve restart, or (b) they do not. The gate measures which of (a) or (b) happened and, from the per-round `cached` series, whether the pool evicts (plateaus) or accumulates without bound.",
    "adopts": "draft_depth 3 on the arm B deck, if and only if this gate returns ADMIT and the trap-23 soak that follows it passes; the adoption itself is a separate registered action (`soak_and_deploy`).",
    "relation_to_H1": "H1 (the first registration) asked 'does the d3 serve retain pool state beyond 1.00 GiB'; its verdict REFUSE stands. H2 asks the operational question that ceiling never tested: does this 64 GiB deck reach a terminal state under repeated distinct content, or does it evict cleanly. H2 can ADMIT while H1 stands as REFUSE — the two rules judge different quantities (see lineage.not_a_loosening), and the report must print both verdicts side by side rather than merge them."
  },

  "measurement": {
    "shape": {
      "base_filler": "The quick brown fox jumps over the lazy dog. ",
      "filler_reps": 5000,
      "instruction": "Reply with a short sentence about foxes.",
      "max_tokens": 64,
      "temperature": 1.0,
      "stream": false,
      "concurrency": 4,
      "per_session_timeout_s": 900,
      "endpoint": "/v1/chat/completions"
    },
    "prompt_rule": "{{base_filler * filler_reps}}\\n\\n{{salt_tag}} {{instruction}} — the exact string is built by analyze.prompt_for_round(runid, round) and hashed; driver.py sends that string and records its sha256, and analyze.py re-derives it from this registration to verify what was actually sent. Registered so that 'distinct content' is a checkable fact and not an adjective (docs/50 row 16).",
    "salt": {
      "rule": "sha256('<scope>:<runid>:<round>')[:<len>]",
      "scope": "apu-d3-exhaustion-20261208",
      "len": 12,
      "template": "[round {round} of {rounds}, salt={salt}]",
      "why": "the independent variable of this gate is distinctness. A repeated prompt is served from the prefix cache (docs/50 row 16: row 17's soak r2 TTFT 6.8 s vs r1's 147.2 s) and proves nothing about pool growth. The salt is a pure function of the registration and the runid, so the analyzer can recompute every round's exact bytes from the summary alone and refuse a round whose hash does not match, or whose salt repeats an earlier round's."
    },
    "snapshot_moments": ["baseline", "round_1..round_<ROUNDS>", "post_restore"],
    "snapshot_fields": ["ts", "cached_gib", "committed_gib", "limit_gib", "reserved_gib", "peak_gib",
                        "pending_gib", "pool_backing", "registration", "compile_errors", "error_code",
                        "models_non_empty", "vram_used_gib", "vram_total_gib", "dmesg_gpu_events"],
    "pool_number_source": "/v1/status -> server.resources.pools[0].memory.retained (the apu192k-20261203/snap192k.py read). NOT /metrics (no pool numbers) and NOT /v1/models, which carries no capacity_tokens on this SDK (trap 25b). The second source is the guard's own 20 s heartbeat line (`state=ready committed=%.2f cached=%.2f pinned=... active=... mem_available_gib=...`), captured per round from the journal — the logz stream the deck itself prints, and the only series that survives a serve restart.",
    "vram_source": "host.vram_probe at every snapshot moment (PCI BDF per trap 43). On this box vram is the 1.0 GiB BAR aperture, not the pool (docs/50 row 18) — it is read and reported, never used as a pool proxy.",
    "page_fault_source": "sudo -n dmesg | grep -cE 'page fault|GCVM|gpu reset' — counted at baseline, at every round and after the restore; a count, never a rate.",
    "peer_source": "host.ss_probe captured before the serve, during every round and after the restore; raw text kept per moment.",
    "guard_source": "host.guard_journal_probe over each round's own window, plus host.guard_unit_probe before the serve, after every round and after the restore. See guard_rule: the guard is left enabled and its actions are attributed, not ignored.",
    "aggregation": "max",
    "aggregation_note": "every multi-round quantity is a max() over the rounds (max cached, max committed). No mean, average or median is computed anywhere in the analyzer; analyze.py --selftest greps its own source to prove it (trap 20: the analyzer computes the decision and the report pastes the analyzer, never a mean of means)."
  },

  "thresholds": {
    "ROUNDS": 6,
    "SESSIONS_PER_ROUND": 4,
    "TOKENS_PER_SESSION": 60000,
    "SESSION_PROMPT_TOKEN_TOLERANCE": 0.01,
    "MAX_COMMITTED_GIB": 48.0,
    "MAX_CACHED_BYTES_PER_TOKEN": 7338,
    "PHYSICAL_CONTENT_BYTES_PER_TOKEN": 3072,
    "PLATEAU_TOL_GIB": 0.25,
    "MAX_POST_RESTORE_GIB": 1.0,
    "MAX_NEW_DMESG_GPU_EVENTS": 0,
    "MAX_GUARD_RESTARTS": 0,
    "DEADLINE_MIN": 90
  },

  "threshold_derivations": {
    "ROUNDS": "6. The discrimination this gate needs is 'still climbing' vs 'flattened', which needs a rising segment AND a following segment to compare it against: 2 rounds (the first registration's shape) can show a rise but never a plateau. 6 = the 2 rounds the first gate ran, doubled twice. Wall cost is the constraint, not statistics: the first gate measured a cold 4x60K round at 150.9 s (its warm repeat at 12.5 s), so 6 cold rounds = ~906 s of measured work against a 90-minute ceiling.",
    "SESSIONS_PER_ROUND": "4 — the deck's own row count (the d0 deck declares rows 4 / context 196,608, docs/34 row 17), so a 'round' is one full pass of the deck's declared concurrency. Same registered value the first gate used.",
    "TOKENS_PER_SESSION": "60,000 — the shape that produced trap 45's failure and the shape the first registration used (its sessions reported 60,026 for the same filler construction), so the two gates' pool numbers are comparable per token.",
    "SESSION_PROMPT_TOKEN_TOLERANCE": "0.01 (trap 44: a label is not evidence of its shape). A session whose reported prompt_tokens is more than 1% off 60,000 voids the run instead of being quietly relabelled. The byte length of the prompt is checked exactly, not by tolerance, because it is derived from prompt_rule.",
    "MAX_COMMITTED_GIB": "48.0 GiB = 0.75 x the 64.0 GiB pool limit (68,719,476,736 B, read from the tool's own `pool_limit_bytes` line), i.e. a registered **margin of 16.0 GiB** below the pool. The same fraction the first registration uses and for the same reason: the d2 terminal failure sat at 26.8 of 28.0 GiB = 0.957 of limit, the highest healthy reading on this program is 28.785 (0.450 of this pool, first registration at d3), and 16.9 GiB is the d0 idle reading. 0.75 is above every healthy reading on record and below the fraction that stopped the service answering.",
    "MAX_CACHED_BYTES_PER_TOKEN": "7,338 B/token — the first registration's OWN measured rate on this exact deck and program at d3: 3.282143 GiB of cached for the 480,208 prompt tokens its two bursts reported (3.282143 x 2^30 / 480,208 = 7,338.85, floor). Using the deck's own observed rate rather than a theoretical one is deliberate: any smaller constant would re-import the first gate's argument about what the KV 'should' weigh, and this gate must not judge its own hypothesis with the rule that already refused it.",
    "PHYSICAL_CONTENT_BYTES_PER_TOKEN": "3,072 B/token — the physical KV size of one token on this program: target 1,024 B/position (storage.loom:51 %kv_position_bytes, trap 42) + drafter 2,048 B/position (trap 42, allocation 9). Registered as the second candidate rate so the rule is `max(7,338 observed, 3,072 physical)` = 7,338, printed with both derivations, and can never be tuned by editing one of them.",
    "PLATEAU_TOL_GIB": "0.25 GiB — the same tolerance the first registration registered for a round-to-round cached delta (its MAX_BURST_GROWTH_GIB, itself inherited from apu-deployed-d3-decode-20261207's restore_pool_gate tol), justified there as ~20x the measured same-arm jitter (0.013 GiB at d0, 0.011 GiB at d3). Reused unchanged so 'a round changed nothing' means the same thing in both gates.",
    "MAX_POST_RESTORE_GIB": "1.00 GiB, the first registration's own ceiling applied to the restored d0 process. Pool state belongs to one loom-serve process (apu192k-20261203/snap192k.py); the first registration measured 0.024776 GiB after its restore. If the restored d0 process reports more than 1.00 GiB, the d3 run's state survived the restart and the answer to H2 is 'it does not clear' regardless of what the d3 rounds showed.",
    "MAX_NEW_DMESG_GPU_EVENTS": "0 — any new 'page fault|GCVM|gpu reset' line voids the run (trap 46: a GPU fault is a different failure mode from pool behaviour and must not be reported as an answer to H2).",
    "MAX_GUARD_RESTARTS": "0 — see guard_rule. A guard restart is an observation the verdict must state, never a pass.",
    "DEADLINE_MIN": "90 min from start. Registered work: 6 cold rounds at the measured 150.9 s = ~906 s, plus two serve_deck.sh calls (measured 14.7 s / 14.9 s) and ~40 probe calls. 90 min is ~6x the estimate, and the ceiling's job is to catch a hang (AGENTS trap 29/40: a run that can hang is not a run), not to describe the typical case."
  },

  "failure_signatures": {
    "E1_terminal_deck_state": ["`/v1 status` loom.registration == 'failed' at any snapshot (the round's or the post-restore one)",
                               "`loom.error.code` non-null at any snapshot — code 8 is the terminal 'model residency is waiting for capacity' of trap 45, code 3 the deck-range refusal",
                               "/v1/models empty, or not containing the model the live deck publishes",
                               "a session answered HTTP 503 / body matching 'waiting for capacity' (a refusal is a result here, not a broken session)"],
    "E2_committed_over_ceiling": "max(committed) over the d3 process's snapshots > thresholds.MAX_COMMITTED_GIB",
    "E3_cached_over_content_bound": "max(cached) over the d3 process's snapshots > the derived content bound ROUNDS x SESSIONS_PER_ROUND x TOKENS_PER_SESSION x max(MAX_CACHED_BYTES_PER_TOKEN, PHYSICAL_CONTENT_BYTES_PER_TOKEN) / 2^30 = 9.842 GiB — i.e. the pool is holding more than every round's content could occupy, which is the definition of not evicting; or the post-restore cached exceeds MAX_POST_RESTORE_GIB",
    "E4_guard_intervention": "any `action=restart` by loom-pool-guard-apu inside the run window (see guard_rule), or a guard-reported state=failed/unreachable/model_absent",
    "V4_gpu_health": "a new dmesg GPU event (page fault | GCVM | gpu reset) — VOID, not REFUSE: a fault is a different failure mode (trap 46) and the pool question stays open",
    "V7_unexplained_serve_restart": "loom-serve-apu's MainPID/ExecMainStartTimestamp changed during the run with no matching guard `action=restart` — a crash, therefore VOID, and it is recorded with the round it happened in"
  },

  "guard_rule": {
    "left_enabled": true,
    "why": "loom-pool-guard-apu is production's supervisor (pin/trim/restart for the served model, --interval 20 --min-mem-available-gib 10 --trim-cached-gib 1.0). Disabling it for a measurement would measure a configuration the deployment does not run, and the first registration's own ceiling (1.00 GiB) is numerically the guard's own trim threshold — the guard is exactly the mechanism by which this deck returns `cached` to its floor when the server goes idle.",
    "attribution": "Every round captures that round's guard journal window and the two unit records. Actions are classified from the guard's own log vocabulary, so 'what the guard did' and 'what the deck did' are two different readings of one log rather than one number that could be either: `action=restart unit=...` (a restart the guard performed), `action=trim http=... committed=...->cached=...` and `action=pin ...` (its normal idle work — recorded, and the mechanism by which cached is shed), `state=failed code=... | state=unreachable | state=model_absent | error=restart_failed` (the server the guard watched was in trouble), and the periodic `state=ready committed=.. cached=..` samples (the pool series).",
    "verdict_rule": "a guard **restart** is an observation, not a pass: with any `action=restart` in the window the verdict is REFUSE / E4 — the deck did not hold six rounds unaided; the guard cleared a state the run was measuring. A guard **trim** or **pin** is normal behaviour and never itself refuses, but every one of them is counted per round and printed, because a plateau that coincides with trims is a pool being emptied by the guard, not by eviction. A serve restart with NO guard `action=restart` behind it is V7 (a crash) and voids the run rather than refuting it.",
    "not_overridable": "the driver never restarts, stops or reconfigures the guard; the only sanctioned service action in this window is the pinned serve route in subject.serve_tool."
  },

  "decision_rule": {
    "verdicts": ["ADMIT", "REFUSE", "VOID"],
    "precedence": [
      "V0 schema: the summary is unreadable or a required section/round/snapshot is absent -> VOID (a refused pre-flight with nothing served is exempted from the post-serve sections, see note below)",
      "V6 registration pairing: summary.prereg_sha256 != the loaded registration sha, or summary.window != this window -> VOID",
      "G  pre-flight gate: the recorded gate refused -> REFUSE (box not quiet / service unhealthy / pins mismatched)",
      "S  d3 serve: the d3 serve did not reach ready with 0 compile errors and a real completion -> REFUSE (the service refused the lever; the tool's own output is the evidence)",
      "V1 rounds and sessions: fewer than ROUNDS rounds, a round whose salt/prompt sha does not match the registered prompt_rule, a duplicated salt, a session that failed for a reason that is NOT a capacity signature, or a prompt_tokens off tolerance -> VOID",
      "V2 readiness: a snapshot whose registration is neither 'ready' nor 'failed', or whose compile_errors != 0 -> VOID",
      "V3 contamination: a peer outside the allow-list and the captured baseline at any capture moment -> VOID (labelled contaminated, never averaged over)",
      "V4 gpu health: a new dmesg GPU event, or a vram reading that could not be parsed -> VOID (trap 46: a fault is a different failure mode)",
      "V5 deadline: wall time over DEADLINE_MIN -> VOID",
      "V7 unexplained serve restart: the serve unit restarted with no guard action behind it -> VOID (a crash)",
      "E1 terminal deck state: registration failed / error.code / empty /v1/models / 503 waiting-for-capacity at any round or at the post-restore snapshot -> REFUSE",
      "E2 committed margin: max committed > MAX_COMMITTED_GIB -> REFUSE",
      "E3 cached over the content bound (or the post-restore cached over MAX_POST_RESTORE_GIB) -> REFUSE",
      "E4 guard intervention: any guard restart in the window -> REFUSE, worded as 'the guard acted; the deck did not hold six rounds unaided'",
      "otherwise -> ADMIT (draft_depth 3 is admissible for adoption on this deck)"
    ],
    "precedence_note": "every row is computed and printed even when an earlier one already decided the verdict — an early-return analyzer hides the rules it never reached (the ancestor's chain appended the remaining rows by hand; this one evaluates the whole table, then decides). The one exemption: a run that ended at a refused gate has no serve, rounds or post_restore to require, so V0 requires them only when the recorded gate passed.",
    "vocabulary": "ADMIT = admissible for adoption (subject to the registered soak_and_deploy). REFUSE = an admissible measurement says do not adopt: a refused gate, a refused serve, a terminal deck state, a pool over its content bound, or a guard that had to intervene. VOID = the run itself is not admissible and the question stays open. VOID is never reported as REFUSE and REFUSE is never softened to VOID.",
    "never_a_mean_of_means": "max() is the only aggregation the analyzer performs (asserted by analyze.py --selftest, which greps its own source for mean/average/median/statistics)."
  },

  "void_conditions": [
    "the summary is absent, unparsable, or missing a required section (gate, serve, baseline, rounds[ROUNDS], post_restore, peers, guard, serve_unit) or a required field of any of them",
    "fewer than thresholds.ROUNDS rounds recorded, or a round whose `salt` is not sha256(scope:runid:round)[:12], or whose recorded prompt sha256/prompt_bytes do not match the registered prompt_rule, or two rounds sharing a salt (the docs/50 row-16 defect)",
    "any session failed for a reason that is not a capacity/terminal signature (a timeout or a connection reset is a broken measurement; a 503 is a result — see failure_signatures)",
    "a session's prompt_tokens more than 1% off 60,000",
    "a snapshot whose registration is neither ready nor failed, whose compile_errors != 0, or whose vram could not be parsed",
    "an established peer that is neither the allow-list nor the pre-flight baseline was seen at any capture moment (contaminated: labelled, never averaged)",
    "the dmesg GPU-event count grew during the run (trap 46)",
    "the serve unit (loom-serve-apu) restarted during a round with no guard `action=restart` behind it (V7: a crash is not a pool measurement)",
    "the run exceeded the 90-minute deadline",
    "the summary was produced by a different registration than the analyzer loaded (prereg_sha256 mismatch)"
  ],

  "restore": {
    "obligation": "the run ends on the d0 deck, always: the driver registers the restore (atexit + SIGINT + SIGTERM) BEFORE it serves the d3 deck, and calls it after the last round, so no exit path leaves the box served from a variant deck (trap 29: a window that can leave production down is not a window).",
    "mechanism": "serve_deck.sh <d0_deck> inkling-apu-pool64 64gib d3exhaustion (the pinned tool backs the current units up with sha sidecars and reverts its own backups when a serve fails to come up ready)",
    "verify": ["d0 deck sha == 890fbb84...", "package llm.loom sha == c8ab834b...",
               "/v1/models non-empty AND contains inkling-apu-pool64 (never HTTP 200 alone — trap 25b)",
               "registration == ready with 0 compile errors", "a real completion whose content contains 391",
               "both units active", "the dmesg GPU-event count", "the pool reading (rule E3's post-restore half)"],
    "registered_before_served": true,
    "never": "no systemctl outside serve_deck.sh, no other unit touched, no deck field other than draft_depth changed anywhere, nothing written to the casper card, no inference-infrastructure change"
  },

  "soak_and_deploy": {
    "condition": "run only when this gate's verdict is ADMIT",
    "soak": "trap 23 — two consecutive workload rounds (4 x 60,000 salted sessions each, the same shape as a registered round), with after EACH round: non-empty /v1/models containing the served model, a real completion (17x23 -> 391), vram read, dmesg page-fault count, both units active. A single successful completion after a swap is not a soak (trap 23: the 2026-11-26 bundle passed its own deploy checks and then degraded on the second deep run and was rolled back).",
    "deploy": "serve_deck.sh <d3_deck> inkling-apu-pool64-d3-rebased 64gib d3exhaustion — the tool's own `backups:` lines name the rollback files and their sha256 sidecars; then re-verify program sha, non-empty /v1/models, a real completion, both units active, vram and dmesg.",
    "ledger": "docs/34-DEPLOYMENT-LEDGER.md gets a row for the d3 deck either way — naming deck sha, program sha, this registration sha, the round table, and the rollback file. `docs/34` has no row for the d3 deck today (the ancestor lane's own pre-existing finding), and the brief's `loom-optimized:docs/34-DEPLOYMENT-LEDGER.md` does not exist: the ledger that AGENTS §2 and the tooling (`scripts/deploy-ledger-check.sh`) name lives in the lean-kernel tree.",
    "refusal_path": "if the verdict is REFUSE: restore d0 (already registered), verify, and put the round table plus the failure signature into the report and the ledger's refusal note — no soak, no deploy, and no third registration tonight."
  },

  "serve_tool_timeouts": {
    "ssh_serve_d3_s": 3000, "probe_timeout_d3_s": 2400,
    "ssh_serve_d0_s": 1200, "probe_timeout_d0_s": 900,
    "http_request_s": 900, "round_wall_s": 1800,
    "sha256_s": 600, "ssh_generic_s": 60
  },

  "out_of_scope": [
    "the first registration (its file, its results and its REFUSE verdict are not touched, not amended, not re-judged)",
    "a third registration tonight, whatever this one returns: no threshold iteration, no margin widening",
    "speed: composite/ratios/MDE belong to apu-deployed-d3-decode-20261207 and are not recomputed here",
    "any program change, any deck field other than draft_depth, any inference-infrastructure change, the casper card",
    "numerics beyond the 17x23 -> 391 completion the restore and the soak require"
  ]
}
```
<!-- REGISTRATION-JSON-END -->

## 1. Question

The first registration asked whether the d3 serve **retains** pool state past a ceiling borrowed from a
different deck (28 GiB, casper) and refused. This window asks the question the deployment actually has to
answer before adopting d3: **six rounds of distinct 4×60K content through the d3 deck — does the pool
still answer, and does it evict?** A deck that plateaus its `cached` at a size its content explains and
answers all 24 sessions is adoptable on this host even while the first gate's REFUSE stands, because that
REFUSE was about a 1 GiB retention figure, not about this 64 GiB deck's capacity. A deck that 503s, empties
`/v1/models`, reports `registration: failed`/`error.code 8`, or needs its guard to restart it is not.

## 2. Why this is a second gate and not a loosening (the honest version)

Three facts make a second registration legitimate rather than a re-roll:

1. the 1.00 GiB ceiling in the first registration is **derived for a 28 GiB pool** (its own text: the KV
   the two bursts could possibly occupy), and is applied here to a 64 GiB pool that reached 28.785 of a
   registered 48.0 — 19 GiB of headroom;
2. the first gate's own numbers show the mechanism is **content-driven**: its first round of distinct
   content moved `cached` by 0.025 GiB and the second, byte-identical round moved it by 3.243 GiB — the
   quantity that matters is the relationship between content and cached, which a single absolute ceiling
   cannot express; and
3. the first gate's own run **did not produce distinct content in its second burst** (docs/50 row 16:
   `concbench.py`-style determinism means a repeated prompt is served from the prefix cache — its log shows
   150.9 s cold vs 12.5 s warm), so the hypothesis "repeated **distinct** content drives exhaustion" was
   never actually tested by it.

What this window must not do — and does not do — is re-tune the first rule until d3 passes. Its rules are
different quantities (`failure_signatures`), its ceiling is 48.0 GiB of a 64 GiB pool, and its cached test
is proportional to the content it fed the deck (7,338 B/token — *the first gate's own measured rate*), so
the number that refused d3 once is the number this gate uses as its floor, not a number shrunk until the
verdict flips. If it fails, it fails: no third registration tonight.

## 3. What the run produces

`results/<runid>/` with `gate.json`, `summary.json`, `analysis.txt` and `logs/` (the per-round
`sessions`/`peers_during`/`guard` records, both serve logs, the raw `ss` captures) plus, when the verdict is
ADMIT, `soak.json` and `deploy.json`. Every write is `.tmp` + `rename` with `results/LATEST -> <runid>`
(trap 36: a gate must never read a log from an earlier invocation). The report pastes the analyzer, the
gate table and the round table; it does not restate them (trap 20).

## 4. Amendments

None. (Any later amendment appends here and bumps nothing else; the `prereg_sha256` a summary carries is
what makes a stale pairing visible — V6.)
