# PRE-REGISTRATION — apu-d3pool-residency-20261208 (the `draft_depth 3` pool-residency gate, trap 45)

Registered **before the box is touched**, in one commit, and not edited afterwards except through the
`## Amendments` section (the `apu-deployed-d3-decode-20261207` Amend-1/Amend-2 pattern). This file is the
**single source of truth for the decision rule**: `analyze.py` parses the JSON block below and applies
exactly what it says, and `driver.py` imports `analyze.py` rather than carrying its own copy of a
threshold — so the rule that judges the run and the rule registered here cannot be two different numbers
(the defect class `lean-kernel/AGENTS.md` trap 20 names: a pre-registered statistic computed by hand).
Per AGENTS §9b every figure this lane quotes about another window is a registered constant in the block
below, printed by the script, never typed into prose.

**Nothing in this lane is deployed, restarted, or measured on the card.** The lane produces the driver,
the pre-registration and the analyzer, and dry-runs the analyzer on synthetic summaries
(`synth/*.json`) plus `driver.py run --dry-run`.

<!-- REGISTRATION-JSON-BEGIN -->
```json
{
  "schema": 1,
  "window": "apu-d3pool-residency-20261208",
  "title": "draft_depth 3 pool-residency gate (AGENTS trap 45) — strix-play, arm B program, 4x60K burst",
  "registered_utc": "2026-12-08T01:48:07Z",
  "repo_path": "tools/c2/apu-d3pool-residency-20261208",
  "lane_mode": "prepared-only: driver, pre-registration and analyzer committed and dry-runned; no run executed",

  "host": {
    "name": "strix-play",
    "ssh": "austinsr@192.168.6.143",
    "url": "http://192.168.6.143:8402",
    "port": 8402,
    "device": "gfx1151 (Strix Halo iGPU)",
    "units": ["loom-serve-apu", "loom-pool-guard-apu"],
    "allowed_peers": ["127.0.0.1", "::1", "0.0.0.0", "192.168.6.143"],
    "allowed_peers_note": "loopback + the host's own address; any other established peer on :8402 (192.168.6.148 / the Legion is the known one) is foreign unless the pre-flight captured it in its baseline -- the driver's own control connection is thereby tolerated, a co-tenant's is not",
    "vram_probe": "cat /sys/bus/pci/devices/0000:c5:00.0/drm/card0/device/mem_info_vram_used /sys/bus/pci/devices/0000:c5:00.0/drm/card0/device/mem_info_vram_total",
    "vram_probe_note": "Amend 1 - was `rocm-smi --showmeminfo vram`, which this box does not have (`command -v rocm-smi` -> not found, also under sudo -n); the sysfs read through the device's own PCI path keeps trap 43's rule (name the device by BDF, never by the index a tool prints) and needs no sudo. Verified read: 545644544 / 1073741824 bytes",
    "ss_probe": "sudo -n ss -tn state established '( sport = :8402 )'",
    "serve_processes_probe": "ps -eo pid=,comm= | awk '$2 ~ /^loom[-_]serve/ {print $1, $2}'",
    "serve_processes_probe_note": "Amend 1 - serve_processes is a registered gate.state_fields entry the live probe never filled (only the synthetic states carried it); ps on the comm column, not pgrep -f, which matches the ssh shell's own command line (AGENTS trap 40). Verified read: one process, 620853 loom-serve",
    "dmesg_probe": "sudo -n dmesg | grep -cE 'page fault|GCVM|gpu reset'",
    "scratch": "/home/austinsr/",
    "scratch_note": "userspace /tmp on this box is a 31 GB tmpfs shared with everything else (trap 22); every artefact this window writes lands in the repo under results/<runid>/, never in /tmp"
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
    "lever": "deck overlay only: draft_depth 0 -> 3 (valid range 0..7 per prepare.loom:95 @require draft_depth <= 7, code 3); nothing in the program changes",
    "draft_depth": 3,
    "from_draft_depth": 0,
    "deck_diff_fields": ["name", "definition.draft_depth", "options.notes"],
    "serve_tool": "/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh",
    "serve_tool_sha256": "b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10",
    "memory_bytes": "64gib",
    "pool_backing": "elastic",
    "pool_limit_bytes": 68719476736,
    "pool_limit_gib": 64.0
  },

  "gate": {
    "purpose": "the pre-flight the driver refuses to run without. The table and the implementation are the same list: driver.py builds its gate output by iterating the entries below and refuses any entry it cannot evaluate — the defect class apu-deployed-d3-decode-20261207 Amend 1 records (a gate table whose thresholds differed from the ones registered, and a check handed the wrong shape).",
    "state_fields": ["hostname", "units", "serve_processes", "ss_established_raw", "ss_established",
                     "controller_peer", "dmesg_gpu_events", "vram_raw", "vram_used_gib",
                     "vram_total_gib", "serve_tool_sha", "live_deck", "d0_deck_sha", "d3_deck_sha",
                     "program_sha", "models_http", "models", "status", "pool"],
    "state_source": "a live probe runs the registered probes over ssh + HTTP; a captured or simulated state is a JSON object carrying these fields (--state FILE / PG_STATE) and a missing field makes the check that reads it FAIL rather than pass. --ss TEXT|FILE (PG_SS) overrides only the ss output.",
    "checks": [
      { "id": "HOSTNAME", "rule": "hostname == host.name", "registered": "strix-play", "reads": ["hostname"] },
      { "id": "UNITS", "rule": "every entry of host.units is active", "registered": "loom-serve-apu, loom-pool-guard-apu", "reads": ["units"] },
      { "id": "SERVE_PROCESSES", "rule": "exactly one loom-serve process (one server per device; a second one exits 1 silently)", "registered": "1", "reads": ["serve_processes"] },
      { "id": "QUIET", "rule": "no established peer on :8402 outside host.allowed_peers plus the state's controller_peer (the driver's own control connection is tolerated, a co-tenant's is not)", "registered": "no foreign peer", "reads": ["ss_established", "controller_peer"] },
      { "id": "MODELS_NON_EMPTY", "rule": "/v1/models data is non-empty — HTTP 200 alone is NOT readiness: the list stays empty ~6 s after the journal logs ready (trap 25b)", "registered": "non-empty", "reads": ["models", "models_http"] },
      { "id": "MODELS_LIST_ARM", "rule": "the model id of the deck the live unit points at is the one listed", "registered": "d0_model_id or d3_model_id, by live_deck", "reads": ["models", "live_deck"] },
      { "id": "REGISTRATION", "rule": "/v1 status loom.registration == ready", "registered": "ready", "reads": ["status"] },
      { "id": "COMPILE_ERRORS", "rule": "/v1 status loom.compilation.errors == 0", "registered": "0", "reads": ["status"] },
      { "id": "SERVE_TOOL_SHA", "rule": "serve tool sha256 == subject.serve_tool_sha256", "registered": "b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10", "reads": ["serve_tool_sha"] },
      { "id": "D0_DECK_SHA", "rule": "d0 deck sha256 == subject.d0_deck_sha256", "registered": "890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d", "reads": ["d0_deck_sha"] },
      { "id": "D3_DECK_SHA", "rule": "d3 deck sha256 == subject.d3_deck_sha256", "registered": "6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07", "reads": ["d3_deck_sha"] },
      { "id": "PROGRAM_SHA", "rule": "package llm.loom sha256 == subject.program_sha256 — read, never inferred from the deck (the gate serves nothing, so an absent value is a failure, not a pass)", "registered": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3", "reads": ["program_sha"] },
      { "id": "LIVE_DECK", "rule": "the live unit's --model= points at a registered deck; a box left on the d3 deck by an interrupted run needs its own disposition, not a second swap", "registered": "d0_deck or d3_deck", "reads": ["live_deck"] },
      { "id": "VRAM_BASELINE", "rule": "vram used/total readable through host.vram_probe (the 64 GiB pool is swap-backed and exceeds the 32 GiB card, so pool and vram are read separately)", "registered": "readable", "reads": ["vram_raw", "vram_used_gib", "vram_total_gib"] },
      { "id": "DMESG_BASELINE", "rule": "the dmesg GPU-event count is readable — it is the baseline V4 compares the post-run count against", "registered": "readable", "reads": ["dmesg_gpu_events"] }
    ]
  },

  "hypothesis": {
    "id": "H1",
    "text": "Serving the deployed arm B program (c8ab834b...) from the draft_depth 3 deck does not retain pool `cached` state beyond 1.00 GiB above its own post-serve baseline after two consecutive 4x60K bursts, and does not retain it at all once the d0 deck is restored.",
    "adopts": "draft_depth 3 on the arm B deck, if and only if this gate returns WIN",
    "not_a_speed_claim": "speed is already measured and is not re-litigated here (see prior_records.deployment_d3)"
  },

  "measurement": {
    "shape": {
      "sessions_per_burst": 4,
      "tokens_per_session": 60000,
      "prompt_construction": "FILLER x 5000 + instruction, FILLER = \"The quick brown fox jumps over the lazy dog. \" (45 bytes = 12 tokens, the apu-deployed-d3-decode-20261207 tokenizer-verified filler; 5000 x 12 = 60,000)",
      "base_filler": "The quick brown fox jumps over the lazy dog. ",
      "filler_reps": 5000,
      "instruction": "Reply with a short sentence about foxes.",
      "max_tokens": 64,
      "temperature": 1.0,
      "stream": false,
      "concurrency": 4,
      "per_session_timeout_s": 900,
      "session_prompt_token_tolerance": 0.01,
      "why_this_shape": "max_sessions 4 / rows 4 is the deck's own concurrency limit, and 4x60K = 240,000 tokens is the burst that produced trap 45's failure; one burst cannot separate a working set from an accumulating leak, so the registered shape is two adjacent bursts"
    },
    "bursts": 2,
    "snapshot_moments": ["baseline", "after_burst_1", "after_burst_2", "post_restore"],
    "snapshot_fields": ["cached_gib", "committed_gib", "limit_gib", "reserved_gib", "peak_gib",
                        "pending_gib", "registration", "vram_used_gib", "vram_total_gib",
                        "dmesg_gpu_events", "ts"],
    "pool_number_source": "/v1/status -> server.resources.pools[0].memory.retained (the apu192k-20261203/snap192k.py parse). NOT /metrics (no pool numbers) and NOT /v1/models, which carries no capacity_tokens on this SDK (trap 25b)",
    "vram_source": "host.vram_probe - the sysfs mem_info_vram_used / mem_info_vram_total read through /sys/bus/pci/devices/0000:c5:00.0/drm/card0 (Amend 1; rocm-smi is not installed on this box), read at every snapshot moment - device identified by PCI BDF per trap 43, never by the index two tools print",
    "page_fault_source": "sudo -n dmesg | grep -cE 'page fault|GCVM|gpu reset' — counted at baseline and after the run, never a rate",
    "peer_source": "sudo -n ss -tn state established '( sport = :8402 )' captured before, during each burst and after; raw text kept per moment",
    "aggregation": "max",
    "aggregation_note": "the two post-burst `cached` readings are combined with max(), never a mean and never a mean of means (trap 20); the analyzer takes no mean anywhere in its computation and its selftest asserts that"
  },

  "thresholds": {
    "MAX_RETENTION_GIB": 1.0,
    "MAX_BURST_GROWTH_GIB": 0.25,
    "MAX_COMMITTED_FRACTION_OF_LIMIT": 0.75,
    "MAX_POST_RESTORE_GIB": 1.0,
    "SESSION_PROMPT_TOKEN_TOLERANCE": 0.01,
    "MAX_NEW_DMESG_GPU_EVENTS": 0,
    "DEADLINE_MIN": 120
  },

  "threshold_derivations": {
    "MAX_RETENTION_GIB": "1.00 GiB = the physical upper bound on what the two bursts' own KV can be, rounded up to the 0.25 GiB grid. The deployed storage.loom declares %kv_position_bytes 1024 (storage.loom:51, trap 42) => 240,000 resident positions x 1,024 B = 0.2235 GiB for the target K/V; the drafter adds its own cache region at 2,048 B/position (trap 42, allocation 9) => 0.4471 GiB. Sum 0.6706 GiB. Empirical cross-check: the same program at 32K reads cached 0.049 GiB for 38,426 prompt tokens = 1,363 B/token => 0.3040 GiB for 240,000 tokens. As a ratio: 1.00 GiB is 4.67% of the 21.406 GiB that trap 45 recorded before the terminal error.code 8, and 13.7x the 0.073 GiB max ever read for this program at d3 (prior_records.deployment_d3). Anything above 1.00 GiB cannot be the live sessions' own KV, which is exactly the distinction the gate has to make.",
    "MAX_BURST_GROWTH_GIB": "0.25 GiB, the tolerance apu-deployed-d3-decode-20261207 analyze.py:78 registers for the same quantity (restore_pool_gate tol). Observed same-arm jitter on this exact program was 0.013 GiB (d0: 0.049 vs 0.049) and 0.011 GiB (d3: 0.073 vs 0.027 across blocks), so 0.25 GiB is ~20x the noise floor and is the smallest registered number that separates 'stable working set' from 'burst 2 added to what burst 1 left behind'.",
    "MAX_COMMITTED_FRACTION_OF_LIMIT": "0.75 of the pool's own limit_bytes (64.0 GiB => 48.00 GiB). The d2 failure sat at 26.8 GiB of a 28 GiB pool = 0.957 of limit when the SDK escalated the refusal to a terminal registration: failed / error.code 8; the highest committed ever read for this program is 26.28 GiB = 0.410 of limit (prior_records.deployment_d3). 0.75 is registered because it is above every healthy reading on record and below the value that stopped the service answering.",
    "MAX_POST_RESTORE_GIB": "the same 1.00 GiB as MAX_RETENTION_GIB, applied to the post-restore (d0) process. Trap 45's retention was 'clearable only by restart', and pool state belongs to one loom-serve process (apu192k-20261203/snap192k.py:6-8): if the restored d0 process reports > 1.00 GiB cached, the state survived the restart and the hypothesis is refuted regardless of what the d3 process measured.",
    "SESSION_PROMPT_TOKEN_TOLERANCE": "0.01, trap 44 (a label is not evidence of its shape): a session whose reported prompt_tokens is more than 1% off 60,000 voids the run rather than being quietly relabelled '60K'.",
    "MAX_NEW_DMESG_GPU_EVENTS": "0 — any new 'page fault|GCVM|gpu reset' line during the run voids it (trap 46's f16 wedge began as a first-kernel fault, and a fault is a different failure mode from retention, so it must not be reported as a refutation of H1).",
    "DEADLINE_MIN": "120 min from start (see ## 9 Cost; apu-deployed-d3-decode-20261207 registers 150 min for a strictly larger pipeline, and this window's measured work is smaller)"
  },

  "decision_rule": {
    "verdicts": ["WIN", "REFUSE", "VOID"],
    "precedence": [
      "V0 schema: the summary is unreadable or a required section is absent -> VOID",
      "G  gate: the recorded pre-flight refused -> REFUSE (box not quiet / service unhealthy / pins mismatched)",
      "S  serve: the d3 serve failed readiness within its registered attempts -> REFUSE (the service refused the lever; the tool's own text is the evidence)",
      "V1 completeness: any of the 8 sessions failed, or a prompt_tokens is off-spec, or a snapshot moment is missing -> VOID",
      "V2 readiness: registration != ready or compile_errors != 0 in any post-serve snapshot -> VOID",
      "V3 contamination: a peer outside the allow-list + captured baseline was established during the run -> VOID (labelled contaminated, never averaged over)",
      "V4 gpu health: new dmesg GPU events or an unreadable vram reading -> VOID",
      "V5 deadline: wall time over DEADLINE_MIN -> VOID",
      "R1 residency: retention_gib = max(after_burst_1, after_burst_2) - baseline > MAX_RETENTION_GIB -> REFUSE",
      "R2 growth: after_burst_2 - after_burst_1 > MAX_BURST_GROWTH_GIB -> REFUSE",
      "R3 committed: max(committed over the live snapshots) > MAX_COMMITTED_FRACTION_OF_LIMIT * limit_gib -> REFUSE",
      "R4 restore return: post_restore.cached_gib > MAX_POST_RESTORE_GIB -> REFUSE",
      "otherwise -> WIN (adopt draft_depth 3)"
    ],
    "vocabulary": "WIN = adopt the lever; REFUSE = an admissible measurement says do not adopt it (including a refused pre-flight and a refused serve); VOID = the run itself is not admissible and the question stays open. VOID is never reported as REFUSE and REFUSE is never softened to VOID.",
    "never_a_mean_of_means": "max() is the only aggregation the analyzer performs (asserted by analyze.py --selftest, which greps its own source for mean)."
  },

  "void_conditions": [
    "the summary is absent, unparsable, or missing a required section (gate, serve, snapshots.baseline, snapshots.after_burst_1, snapshots.after_burst_2, snapshots.post_restore, bursts[2], peers)",
    "any of the 8 registered sessions has ok != true, or reports prompt_tokens more than 1% off 60,000",
    "any post-serve snapshot reports registration other than 'ready', or compile_errors other than 0",
    "an established peer that is neither the loopback / own-address allow-list nor a peer captured by the pre-flight baseline was seen at any capture moment (contaminated run: the box is shared with no lease, 192.168.6.148/the Legion holds connections)",
    "dmesg GPU-event count grew during the run, or a vram reading could not be parsed",
    "the run exceeded the 120-minute deadline",
    "the summary was produced by a different registration than the analyzer loaded (prereg_sha256 mismatch)"
  ],

  "restore": {
    "obligation": "the run ends on the d0 deck, always: the driver restores after the second burst and again from an atexit/SIGINT/SIGTERM backstop, so no exit path leaves the box served from the d3 deck (trap 29: a run that can leave production down is not a run)",
    "mechanism": "serve_deck.sh <d0_deck> inkling-apu-pool64 64gib d3pool-residency (the pinned tool backs the current units up with a sha sidecar and reverts its own backups when a serve fails to come up ready)",
    "verify": ["d0 deck sha == 890fbb84...", "package llm.loom sha == c8ab834b...",
              "/v1/models non-empty AND contains inkling-apu-pool64 (never HTTP 200: the list is empty for ~6 s after the journal logs ready)",
              "registration == ready with 0 compile errors", "a real completion whose content contains 391",
              "both units active", "dmesg GPU-event count", "the pool reading (rule R4)"],
    "never": "no systemctl outside serve_deck.sh, no other unit touched, no deck field other than draft_depth changed anywhere, nothing written to the casper card"
  },

  "prior_records": {
    "deployment_d3": {
      "source": "tools/c2/apu-deployed-d3-decode-20261207 results/20261207T180901Z (protocol_commit e0ef0b20cfc303c5e1da8e18a2a9edaaa28fcfb3)",
      "composite": 1.2737, "verdict": "WIN/SHIP",
      "d32_b": 45.86, "d32_a": 35.98, "d132_b": 34.77, "d132_a": 25.76,
      "pool_cached_max_gib": 0.073, "pool_committed_max_gib": 26.28, "pool_committed_d0_gib": 16.90,
      "scope_caveat": "decode only at 32K/132K; its own REPORT.md \u00a74 records that no 4x192K/4x60K-class shape was run, so trap 45's terminal error.code 8 was left untested. That gap is this window."
    },
    "trap45": {
      "source": "lean-kernel/AGENTS.md trap 45 + inkling/docs/POOL-RESIDENCY-REPORT-20261202.md",
      "draft_depth": 2, "deck": "deploy-fp8-4x192k-big.json (memory_bytes 28gib, casper)",
      "cached_after_one_burst_gib": 21.406, "cached_at_depth0_gib": 0.010,
      "committed_gib": 26.8, "committed_limit_gib": 28.0,
      "failure": "registration: failed / error.code 8 (model residency is waiting for capacity), clearable only by restart; every pre-registration budget check passed, so the gate has to be the burst, not the reservation"
    },
    "prefill_rate": {
      "source": "docs/RESULTS.md:204 (65,553 tokens cold in 25.9 s = 2,530 tok/s) and docs/RESULTS.md:221 (concurrent prefill ~1.4K tok/s per session)",
      "used_for": "the per-session and per-burst timeout, and the wall-time estimate in ## 9"
    }
  },

  "serve_tool_timeouts": {
    "ssh_serve_d3_s": 3000, "probe_timeout_d3_s": 2400,
    "ssh_serve_d0_s": 1200, "probe_timeout_d0_s": 900,
    "http_request_s": 900, "burst_wall_s": 1800,
    "sha256_s": 600, "ssh_generic_s": 60
  },

  "out_of_scope": [
    "any run against the card or the service in this lane (prepared-only: gate, driver and analyzer are dry-runned, not executed)",
    "speed: composite/ratios/MDE are the prior window's and are not recomputed",
    "the 4x192K shape on casper (trap 45's original host) \u2014 this gate runs on the arm B host, whose pool is 64 GiB",
    "any other deck field, any program change, any inference-infrastructure change",
    "numerics beyond the 391 completion the restore requires"
  ]
}
```
<!-- REGISTRATION-JSON-END -->

## 1. Question

`draft_depth 3` on the arm B program is a measured win (composite 1.2737, `prior_records.deployment_d3`)
and is **not deployed**, because trap 45 says the same lever at depth 2 once retained **21.406 GiB** of
pool `cached` state after a single 4×60K burst — pinned committed at 26.8 of 28 GiB and produced a
terminal `registration: failed` / `error.code 8` that only a restart cleared, while **every
pre-registration budget check passed**. So the reservation cannot be the gate; the burst has to be. This
window asks one question: after two consecutive 4×60K bursts, how much pool state does the d3 serve
still hold, and is it explainable by the work the sessions actually did?

## 2. What changes and what does not

One executed field: `definition.draft_depth` 0 → 3, via the already-staged d3 render of the live d0 deck
(`6db07d0a…`, three lines from `890fbb84…` — `name`, `draft_depth`, `options.notes`; provenance
`apu-deployed-d3-decode-20261207/stage.sh`). The program is byte-identical to the deployed arm B
(`c8ab834b…`) and is re-read at pre-flight. The 0..7 range is the program's own static rule
(`prepare.loom:95 @require draft_depth <= 7`, code 3), so 3 is in range and no program change is needed.

## 3. The hypothesis, stated so it can be refuted

"As deep as the pool lets me": see `hypothesis.text` in the block. The load-bearing word is *retains* —
a d3 serve that holds 0.3 GiB of KV for 240,000 resident tokens is not the failure mode; a d3 serve that
holds 12 GiB is, even though 12 GiB would not yet exhaust a 64 GiB pool. The gate therefore refuses
adoption on any retention it cannot attribute to the sessions' own KV, and it also refuses if the state
survives the restore (trap 45's "clearable only by restart").

## 4. Why two bursts and one restore

One burst cannot separate a working set from an accumulation. Two adjacent bursts give the growth term
(`R2`), and the restore gives the persistence term (`R4`) for free, because the restore is a required
step anyway and its process is a different `loom-serve` incarnation. Four snapshots, eight sessions, one
deck swap out and back.

## 5. Why `max()` and never a mean

The registered statistic over the two post-burst readings is `max` — a mean would halve a leak that only
appears in the second burst, which is the exact shape trap 45 describes. The analyzer takes no mean
anywhere in its computation and its selftest greps its own source to prove it (trap 20: the analyzer
computes the decision; the report pastes the analyzer).

## 6. Contamination

No lease exists on `:8402` and 192.168.6.148 (the Legion) holds established connections. The pre-flight
captures the peer set; a peer that appears later and is neither loopback/own-address nor in that
captured baseline voids the run as **contaminated** — the run is labelled, not averaged over, and its
numbers are still printed so a reader can see what was thrown away.

## 7. Restore obligation and abort safety

See `restore` in the block. The driver registers `atexit` + SIGINT/SIGTERM handlers before the first deck
swap; `serve_deck.sh` itself reverts the units it backed up whenever a serve fails to come up ready, so
every failure path — including a half-finished run — ends with the box served from the d0 deck and the
verification battery re-run. **The driver is safe to abort mid-run**; that is a required property, not an
aspiration.

## 8. Amendments

**Amend 1 — 2026-12-08, entered before the first execution against the host.** No threshold, rule, check
id, snapshot field or precedence entry changed. Everything below is a probe command or an implementation
of an already registered check, written before any run existed, so no measurement is judged under a rule
that moved afterwards (the AGENTS §9b / trap 20 defect class: an amendment authored after the number).

Registered probes

| field | was | now | why |
|---|---|---|---|
| `host.vram_probe` | `rocm-smi --showmeminfo vram` | `cat /sys/bus/pci/devices/0000:c5:00.0/drm/card0/device/mem_info_vram_used …_total` | rocm-smi is not installed on strix-play, so `VRAM_BASELINE` could never pass and V4 could never read vram. The sysfs path is the box's own read set and names the device by PCI BDF (trap 43). Verified read `545644544` / `1073741824`; `measurement.vram_source` re-worded to match. |
| `host.serve_processes_probe` | *(absent)* | `ps -eo pid=,comm= \| awk '$2 ~ /^loom[-_]serve/ {print $1, $2}'` | `serve_processes` was registered in `gate.state_fields` with no registered way to obtain it, so `live_probe` never filled it and `SERVE_PROCESSES` had nothing to read. `ps` on the comm column, not `pgrep -f` (matches the ssh shell's own command line — trap 40). Verified read: one process, `620853 loom-serve`. |

Implementation fixes (code only; the registered checks are untouched)

1. `driver.gate_rows` called `analyze.row()` with 5 of its 6 required arguments, so the first live `gate`
   run died with `TypeError: row() missing 1 required positional argument: 'verdict'` instead of printing
   the table — the divergent row-builder signature the lane's own REPORT lists as friction. Both files are
   now pyflakes-clean.
2. `analyze.ss_peers` skipped only the `State …` header spelling. The registered probe prints the header
   without a State column, so that header line parsed as one peer named `Peer` and QUIET refused every
   live run on a *quiet* port.
3. `driver.serve()` required the tool's stdout to *start* with `OK:`; `serve_deck.sh` prints `backups:`
   first, so a successful serve would have been recorded as a refused serve (rule S → REFUSE). S's own
   wording is now the implementation: rc 0 plus the `OK:` line. `serve()` also read an undefined name `s`
   whenever the deck is not a local file (pyflakes undefined-name), and omitted the registered
   `serve.models` and `restore.units` fields that V0 counts as a malformed summary.
4. `driver.snapshot()` stored the ssh dmesg count as the string `"0"` while V4 subtracts the baseline from
   the post-run count; counts now go through `as_int`.
5. `run` built `snapshots.baseline` from the gate's (pre-serve, d0-process) pool/vram/dmesg, while
   `hypothesis.text` registers the baseline as the d3 serve's *own post-serve* reading. All four moments
   now come from one `probe_snapshot()` (fresh `/v1/status` plus the two registered probes).
6. `live_probe` recorded `units` as the raw list of states (`["active", "active"]`). `check_units` reads
   either a `{unit: state}` map — the shape the generated states use — or a list of **active unit names**,
   so a box with both registered units active was refused with `UNITS NO active=['active', 'active']`. The
   states are now mapped onto the unit names (verified: `systemctl is-active loom-serve-apu
   loom-pool-guard-apu` → `active`, `active`).
7. `live_probe`'s `controller_peer` was the ssh **destination** (`192.168.6.143`, already allow-listed)
   instead of the address the driver's own connection comes from, so the driver's own four burst
   connections on `:8402` were foreign peers and V3 voided every live run — contradicting the
   registration's own note ("the driver's own control connection is thereby tolerated, a co-tenant's is
   not"). It is now read from `$SSH_CLIENT` (verified `192.168.6.148 59846 22`), not guessed.
8. `run` wrote `peers.before` as only the `ss` snapshot of `:8402`, while V3's allow-list is
   `host.allowed_peers ∪ peers.before`. An HTTP GET is not established at the instant the pre-flight `ss`
   runs, so the baseline was empty and the driver's own four burst sockets were counted as a co-tenant
   (V3 VOID). `peers.before` now carries the declared `controller_peer` alongside the snapshot — the shape
   the generated states use (`["192.168.6.148:51001"]`). `host.allowed_peers` is **not** widened:
   `192.168.6.148` stays outside the co-tenant allow-list, it is tolerated as this run's controller, which
   is the distinction the note draws.
9. `serve()` executed the **display** command string (`ssh <target> '<remote>'`) as the *remote* command,
   so the box sshed to itself and the nested ssh could not verify its own host key non-interactively:
   `rc 255`, `Host key verification failed.`, 0.2 s, recorded as a refused d3 serve. Attempt
   `20261208T105900Z` (10:59:02Z, 1.5 s wall) is the evidence — it served nothing, mutated nothing
   (`restore.program_sha_ok=true`, `models=['inkling-apu-pool64']`, both units active), and is **VOID (V0)**
   because a refused serve leaves `snapshots.after_burst_1/2` and `bursts` unpopulated. `serve_parts` now
   returns the display form and the remote form separately; `serve()` runs the remote form and records the
   display form, so `--dry-run`'s printed command and the executed command are still one string (F4).

Any later amendment appends here and bumps `registered_utc` only by addition — the `prereg_sha256` a
summary carries is how a stale pairing becomes visible (void condition 7). The block above is the file as
registered 2026-12-08T01:48:07Z (`235468d7cfc94e02e469bea39621c5e215ae987e7bae4cb64ceeb3a6c339f9bc`)
plus Amend 1.

## 9. Cost (what the run costs when it happens)

Measured primitives, not guesses: a `serve_deck.sh` call costs 14.5–14.9 s (`apu-deployed-d3-decode-20261207`
353 s for four of them plus 8 probes; `apu-ref-d3-vs-deployed-d3-20261207` 14.6–14.9 s each), the cold
prefill rate is 2,530 tok/s at 65K and ~1.4K tok/s per session under concurrency
(`prior_records.prefill_rate`), so one 4×60K burst ≈ 4 × 60,000 / ~1.4K ≈ **170 s**, two bursts ≈
340 s, plus two serves and eight HTTP reads. **Typical wall ≈ 12–20 min.** The worst case is the first
d3 registration compiling the drafter kernels — the registered budget is 2,400 s for that serve, giving a
**registered ceiling of 120 min** and a `V5` void if it is exceeded. Needs from the box: a quiet
`192.168.6.143:8402` (no foreign established peers), both units active, a non-empty `/v1/models`, the two
pinned decks and the pinned serve tool present, and passwordless sudo for the serve route. If `gate`
refuses: do not force it — read the printed reason, and either wait for the peers to drain (a co-tenant
on a shared box is not a thing this window competes with) or file an investigation if the refusal is a
pin mismatch (deck/tool/program sha), which means the box is not what the registration thinks it is.
