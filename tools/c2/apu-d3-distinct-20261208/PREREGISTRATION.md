# PRE-REGISTRATION — `apu-d3-distinct-20261208` (the **third** `draft_depth 3` registration: the genuinely-distinct-content test the second one registered but did not run)

Registered **before this window touches the box**, in one commit, and not edited afterwards except through
`## Amendments`. `analyze.py` in this directory parses the JSON block below and applies exactly what it
says; `driver.py` imports `analyze.py` rather than carrying a second copy of a threshold, a prompt builder,
a gate check or a row id (trap 20: *the registered statistic computed by hand*). Every figure this window
quotes about another window is a registered input below, printed by the script, never typed into prose
(AGENTS §9b: derive, do not type).

**This is a third, different registration. It does not amend, relax, reinterpret or re-open the first two** —
see `lineage`. It executes the one test the second registration named as its independent variable and did
not actually perform.

<!-- REGISTRATION-JSON-BEGIN -->
```json
{
  "schema": 1,
  "window": "apu-d3-distinct-20261208",
  "title": "draft_depth 3 under genuinely distinct content — strix-play, arm B program, 4 cold rounds of 4x60K with the salt in front of the filler",
  "registered_utc": "2026-12-08T13:38:00Z",
  "repo_path": "tools/c2/apu-d3-distinct-20261208",
  "artifact_paths": {
    "repo_dir": "tools/c2/apu-d3-distinct-20261208",
    "results_dir": "tools/c2/apu-d3-distinct-20261208/results",
    "synth_dir": "tools/c2/apu-d3-distinct-20261208/results/synth",
    "host_dir": "/home/austinsr/apu-d3-distinct-20261208",
    "host_dir_note": "the window's host-side working directory: the invocation file, the serve log, the keep-d3.json register and the per-round captures all live here. The repo-side results/<runid>/ holds only summary.json and analysis.txt, both written atomically by the one write path."
  },
  "lane_mode": "registered-then-executed",

  "lineage": {
    "registration_1": {
      "window": "apu-d3pool-residency-20261208",
      "prereg_sha256": "980f414e8d61d6eb5152a456c0f2247e14f469c427c2c7e48547ba89b54ef342",
      "attempt": "20261208T110236Z",
      "verdict": "REFUSE (R1/R2)",
      "status": "STANDS, untouched and not re-judged. Its rule (retention <= 1.00 GiB, burst growth <= 0.25 GiB, ceiling 48.0 GiB) judged d3 against a ceiling derived for the 28 GiB casper pool; none of it is imported here as a pass criterion.",
      "registered_readings_used_here": "max_committed_bytes 51539607552 = 48.0 GiB; the cold 4x60,026-token burst wall time 150.9 s; the second burst's cached 3.282143 GiB (14,677 B/token) — cited, not re-judged."
    },
    "registration_2": {
      "window": "apu-d3-exhaustion-20261208",
      "prereg_sha256": "de96af247ee8f081c5d2ca4c3be1fd38b759bd277674f6caf44ec9ed1e74569e",
      "attempt": "20261208T125631Z",
      "verdict": "ADMIT",
      "status": "STANDS as an ADMIT; its RECORD is defective in a specific, documented way, and this window exists because of it.",
      "defect": "Every one of its six rounds took 151.7 s for round 1 and 13.8 s for rounds 2-6, identically in all five attempt directories: the salt sat at the END of a 225,076-byte filler, so rounds 2-6 shared a 225,000-byte prefix with round 1 and were served from the prefix cache. Its `cached` plateau at 3.327492 GiB is the cache holding ONE round's 4x60K KV, not eviction working under distinct content. The hypothesis it was registered to test — repeated DISTINCT content drives a terminal state — was not tested.",
      "correction": "lean-kernel docs/34-DEPLOYMENT-LEDGER.md row 18, dated correction 2026-12-08: 'The distinct-content exhaustion hypothesis that gate 2 was registered to test was **not** tested; a third registration must put the salt before the filler and void any round whose TTFT is warm. draft_depth 3 stays live on the evidence above and is withdrawn if that test fails.' Also docs/50-OPEN-ITEMS.md row 16 (the unsalted-harness defect class).",
      "registered_readings_used_here": "committed 28.847061 GiB at every d3 round; cached 3.327492 GiB for rounds 2-6 (which the correction attributes to exactly one round's KV); round 1 wall 151.7 s and rounds 2-6 12.81-13.94 s; the d3 serve's measured 14.7-14.9 s; prompt_tokens 60,043 for the 45x5000 filler.",
      "action_it_registered": "apu-d3-soak-deploy-20261208 results/20261208T131125Z — the ADMIT's own soak_and_deploy action, executed: d3 is live (MainPID 728808). Its two soak rounds took 13.76 s and 13.75 s against the pre-fix runner's cold 151.54 s, so the adoption currently rests on one cold 4x60K fill plus warm repeats."
    },
    "this_registration": "Third registration on the same deck. It is not a re-roll of either prior rule set: none of registration 1's R1/R2 thresholds and none of registration 2's rules are imported as pass criteria here except where the same physical quantity must be named (the 48.0 GiB committed ceiling, the pool limit, the 45x5000 filler). What it changes is the one thing the second window's own defect named — the prompt construction — plus a per-round admissibility rule that makes a warm round impossible to score as a pass.",
    "machinery_reused": "the driver primitives proven on the box by registrations 1 and 2 (ssh/http_get/sha_on_box/artifact/write_log/pool snapshot/vram sysfs reader/`systemctl show` reader/`ss` parser/pinned serve route /home/austinsr/apu-rebase-l2-20261207/serve_deck.sh b6e14985...), and the same gate-document builder pattern. NOT reused: registration 2's analyze.py (not imported from here, so no rule of it can leak into this verdict) and its prompt builder — the salt-at-the-end construction is exactly the defect."
  },

  "hypothesis": {
    "id": "H3",
    "text": "Serving the arm B program (c8ab834b...) from the draft_depth 3 deck, ROUNDS consecutive rounds of 4x60K content that is GENUINELY DISTINCT from every previous round — every round proven cold — either (a) all rounds complete with the service `ready` and a non-empty /v1/models, `committed` inside the registered ceiling, no unexplained serve restart, and the pool's `cached`/`committed` growth curve has a shape the content explains, or (b) they do not. The gate measures which, and the growth curve it prints is the answer AGENTS trap 45 left open.",
    "adopts": "nothing new — draft_depth 3 is already live (row 18). An ADMIT keeps it; a REFUSE withdraws it (see `consequence`).",
    "relation_to_H2": "H2 asked the same question and did not test it. H3 tests it. If H3 refuses, the consequence is not a fourth registration but the action row 18 names: roll d3 back to d0 and record the withdrawal."
  },

  "host": {
    "name": "strix-play",
    "ssh": "austinsr@192.168.6.143",
    "url": "http://192.168.6.143:8402",
    "port": 8402,
    "device": "gfx1151 (Strix Halo iGPU), PCI BDF 0000:c5:00.0",
    "units": ["loom-serve-apu", "loom-pool-guard-apu"],
    "allowed_peers": ["127.0.0.1", "::1", "0.0.0.0", "192.168.6.143"],
    "allowed_peers_note": "loopback + the host's own address. The driver's own control connection is captured as `controller_peer` from $SSH_CLIENT (never guessed) and tolerated; any other established peer on :8402 makes the run contaminated (V3) — a co-tenant on a shared deck makes every pool number somebody else's.",
    "vram_probe": "cat /sys/bus/pci/devices/0000:c5:00.0/drm/card0/device/mem_info_vram_used /sys/bus/pci/devices/0000:c5:00.0/drm/card0/device/mem_info_vram_total",
    "vram_probe_note": "rocm-smi is absent on this box (trap 43: identify the device by PCI BDF, never by an index a tool prints). vram here is the 1.0 GiB BAR aperture, not the pool (docs/50 row 18) — read and reported at every moment, never used as a pool proxy.",
    "ss_probe": "sudo -n ss -tn state established '( sport = :8402 )'",
    "serve_processes_probe": "ps -eo pid=,comm= | awk '$2 ~ /^loom[-_]serve/ {print $1, $2}'",
    "serve_unit_probe": "systemctl show loom-serve-apu -p MainPID,ExecMainStartTimestamp,NRestarts,ExecStart",
    "guard_unit_probe": "systemctl show loom-pool-guard-apu -p MainPID,ExecMainStartTimestamp,NRestarts,ExecStart",
    "guard_journal_probe": "sudo -n journalctl -u loom-pool-guard-apu --since <window-start> --until <window-end> -o short-iso --no-pager",
    "dmesg_probe": "sudo -n dmesg | grep -cE 'page fault|GCVM|gpu reset'",
    "scratch": "/home/austinsr/",
    "scratch_note": "userspace /tmp is a 31 GB tmpfs shared with everything else (trap 22); this window writes its artefacts into the repository under results/<runid>/ and keeps no /tmp scratch."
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
    "lever": "deck field only: draft_depth 3 (valid 0..7 per prepare.loom:95 @require draft_depth <= 7). The live service already serves the d3 deck (row 18). The two registered deck files differ only in `name` and `definition.draft_depth`.",
    "draft_depth": 3,
    "live_at_registration": "d3 — verified by ssh at registration time (not read from the ledger): loom-serve-apu MainPID 728808, ExecMainStartTimestamp Tue 2026-12-08 08:12:04 EST, NRestarts 0, ExecStart --model=inkling-apu-pool64-d3-rebased, deck sha read back 6db07d0a...",
    "serve_tool": "/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh",
    "serve_tool_sha256": "b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10",
    "memory_bytes": "64gib",
    "pool_backing": "elastic",
    "pool_limit_gib": 64.0
  },

  "gate": {
    "purpose": "the pre-flight the driver refuses to run without, and the only place a check can exist. The table and the implementation are one list: driver.py builds its gate output by iterating the entries below and refuses any entry it cannot evaluate, so the gate a run records, the gate the synthetics are judged by and the gate the analyzer re-judges are one function (the ancestor's 'a gate table whose thresholds differed from the registered ones' defect class).",
    "state_fields": ["hostname", "units", "serve_processes", "serve_unit", "serve_unit_raw",
                     "guard_unit", "guard_unit_raw", "guard_trim_cached_gib",
                     "ss_established_raw", "ss_established", "controller_peer",
                     "dmesg_gpu_events", "vram_raw", "vram_used_gib", "vram_total_gib",
                     "serve_tool_sha", "live_deck", "d0_deck_sha", "d3_deck_sha",
                     "program_sha", "models_http", "models", "status", "pool"],
    "state_source": "a live probe runs the registered probes over ssh + HTTP; a captured state is a JSON object carrying exactly these fields (--state FILE / PG_STATE, --ss TEXT|FILE / PG_SS overriding only the ss output). A field left empty makes the check that reads it FAIL — no check in this window can default a missing measurement into a pass.",
    "checks": [
      { "id": "HOSTNAME", "rule": "hostname == host.name", "registered": "strix-play", "reads": ["hostname"] },
      { "id": "UNITS", "rule": "every entry of host.units is active", "registered": "loom-serve-apu, loom-pool-guard-apu", "reads": ["units"] },
      { "id": "SERVE_PROCESSES", "rule": "exactly one loom-serve process (one server per device; a second one on a held device exits 1 silently)", "registered": "1", "reads": ["serve_processes"] },
      { "id": "SERVE_UNIT", "rule": "loom-serve-apu's MainPID / ExecMainStartTimestamp / NRestarts readable, parsed and raw both recorded — this is the baseline V7 compares every round against, captured before the run starts", "registered": "readable", "reads": ["serve_unit", "serve_unit_raw"] },
      { "id": "GUARD_BASELINE", "rule": "loom-pool-guard-apu's MainPID / ExecMainStartTimestamp / NRestarts readable (the guard is LEFT ENABLED: it is production's supervisor and the baseline E4 compares against)", "registered": "readable", "reads": ["guard_unit", "guard_unit_raw"] },
      { "id": "GUARD_MODEL", "rule": "the live guard's --model= names the model the live deck publishes — a guard left watching the other deck after an interrupted swap supervises the wrong server and its silence is false", "registered": "the model id of the live deck", "reads": ["guard_unit", "models", "live_deck"] },
      { "id": "GUARD_THRESHOLD", "rule": "the guard's effective --trim-cached-gib, read from its live ExecStart or from loom-pool-guard.py's argparse default when the flag is absent, and recorded — a plateau that coincides with trims is a pool emptied by the supervisor, so the threshold that decides trimming must be an evidenced number, not an assumption", "registered": "1.0 (the script default; the flag is absent from the live ExecStart read 2026-12-08)", "reads": ["guard_trim_cached_gib"] },
      { "id": "QUIET", "rule": "no established peer on :8402 outside host.allowed_peers plus the state's controller_peer, and the parsed list must be exactly what the recorded raw ss output parses to", "registered": "no foreign peer", "reads": ["ss_established", "ss_established_raw", "controller_peer"] },
      { "id": "MODELS_NON_EMPTY", "rule": "/v1/models data is non-empty — HTTP 200 alone is NOT readiness (trap 25b)", "registered": "non-empty", "reads": ["models", "models_http"] },
      { "id": "MODELS_LIST_ARM", "rule": "the model id of the deck the live unit points at is the one listed", "registered": "d0_model_id or d3_model_id, by live_deck", "reads": ["models", "live_deck"] },
      { "id": "REGISTRATION", "rule": "/v1 status loom.registration == ready (both shipped response shapes accepted, the shape that cost registration 1 its first gate)", "registered": "ready", "reads": ["status"] },
      { "id": "COMPILE_ERRORS", "rule": "/v1 status loom.compilation.errors == 0", "registered": "0", "reads": ["status"] },
      { "id": "SERVE_TOOL_SHA", "rule": "serve tool sha256 == subject.serve_tool_sha256", "registered": "b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10", "reads": ["serve_tool_sha"] },
      { "id": "D0_DECK_SHA", "rule": "d0 deck sha256 == subject.d0_deck_sha256", "registered": "890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d", "reads": ["d0_deck_sha"] },
      { "id": "D3_DECK_SHA", "rule": "d3 deck sha256 == subject.d3_deck_sha256", "registered": "6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07", "reads": ["d3_deck_sha"] },
      { "id": "PROGRAM_SHA", "rule": "package llm.loom sha256 == subject.program_sha256 — read from the package, never inferred from the deck", "registered": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3", "reads": ["program_sha"] },
      { "id": "LIVE_DECK", "rule": "the live unit's --model= resolves to a registered deck", "registered": "d0_deck or d3_deck", "reads": ["live_deck"] },
      { "id": "VRAM_BASELINE", "rule": "vram used/total readable through host.vram_probe (raw text and both numbers)", "registered": "readable", "reads": ["vram_raw", "vram_used_gib", "vram_total_gib"] },
      { "id": "DMESG_BASELINE", "rule": "the dmesg GPU-event count is readable — the baseline V4 compares the post-run count against", "registered": "readable", "reads": ["dmesg_gpu_events"] },
      { "id": "POOL_BASELINE", "rule": "the pre-flight pool record carries every field in measurement.snapshot_fields at exactly subject.pool_limit_gib — a reading from a differently sized pool is not this window's measurement", "registered": "64.0 GiB, elastic", "reads": ["pool"] }
    ]
  },

  "measurement": {
    "shape": {
      "base_filler": "The quick brown fox jumps over the lazy dog. ",
      "filler_bytes": 45,
      "filler_word_offsets": [0, 4, 11, 17, 21, 27, 32, 36, 40],
      "filler_reps": 5000,
      "instruction": "Reply with a short sentence about foxes.",
      "max_tokens": 64,
      "temperature": 1.0,
      "stream": false,
      "endpoint": "/v1/chat/completions",
      "concurrency": 4,
      "per_session_timeout_s": 900,
      "inter_round_pause_s": 0
    },
    "prompt_rule": "PROMPT(runid, r) = MARKER(runid, r) + '\\n' + FILLER(runid, r) + '\\n' + instruction, where MARKER(runid,r) = '[registration apu-d3-distinct-20261208 run <runid> round <r> of <ROUNDS> salt <salt>]' and FILLER(runid,r) = rotate(base_filler, filler_word_offsets[int(salt[0:2],16) % len(filler_word_offsets)]) * filler_reps. Built by analyze.prompt_for(runid, r, reg) — the ONE builder the driver uses and the analyzer re-derives from this block — and recorded per round as prompt_sha256 + prompt_bytes.",
    "prompt_construction_reason": "This is the whole point of the window. Registration 2 put the salt at the END, so rounds 2-6 shared a 225,000-byte prefix with round 1 and were served from cache. Here (a) the salt is in the FIRST line, ahead of any filler, so the first token of every round differs from every other round's and a prefix cache can match at most zero complete tokens of the round; and (b) the filler itself is round-derived — base_filler is rotated by a salt-derived word offset, so the 225,000-byte body is a different string in every round rather than merely preceded by a different header. Distinctness is therefore proven BY CONSTRUCTION and recomputable: the analyzer rebuilds each round's exact bytes and sha256 from the registration alone and refuses a round whose recorded hash is not what the rule produces. base_filler and filler_reps are kept byte-identical to registrations 1 and 2 (45 x 5000 = 225,000 bytes) so the physical KV cost per session stays comparable across all three windows; only the rotation and the marker position change. Rotation only ever starts at a word boundary (filler_word_offsets are the byte offsets of the 9 word starts inside base_filler), so no word is split and tokenisation per repeat is unchanged.",
    "salt": {
      "rule": "sha256('<scope>:<runid>:<round>')[:<len>]",
      "scope": "apu-d3-distinct-20261208",
      "len": 12,
      "template": "[registration apu-d3-distinct-20261208 run {runid} round {round} of {rounds} salt {salt}]",
      "position": "front — the first bytes of the prompt, ahead of the filler (registration 2's field was `position: end`, which is the defect)",
      "why": "derived, not random: the analyzer rebuilds every round's exact bytes from the summary alone and refuses a duplicated salt or a prompt that is not what the rule produced (docs/50 row 16)."
    },
    "cold_admissibility": {
      "what": "the per-round gate this window exists to add. A round counts only if its first tokens were cold, proven two ways, both recorded per round; a warm round is VOIDed, never averaged in.",
      "primary": "every session of the round reports `usage.prompt_tokens_details.cached_tokens` <= thresholds.MAX_CACHED_TOKENS_PER_SESSION. The field is present on this SDK (verified by a live 29-token completion on the d3 service that returned usage.prompt_tokens_details.cached_tokens = 0); the driver records the whole `usage` object per session, so a missing key is a measured absence, not a defaulted zero.",
      "substitute": "if a session's usage carries no cached_tokens key, admissibility falls back to the round's wall time (>= thresholds.MIN_COLD_ROUND_WALL_S). Registered in advance so the fallback is not chosen after seeing the data. Registrations 1 and 2 both measured this fallback implicitly — 151.7 s cold vs 13.8 s warm is literally what row 18's correction is written in — which is why the cold band is a registered number and not an eyeball.",
      "round_rule": "a warm round is VOID. A warm ROUND 1 voids the whole run: round 1's content is exactly what an unsalted or replayed harness reuses, so a cached round 1 means the run is not measuring cold content at all.",
      "effect": "V8 voids the run when any recorded round is inadmissible. The round is neither dropped nor quietly forgiven — thresholds.ROUNDS rounds are the registered measurement, so an inadmissible round makes the run itself inadmissible.",
      "recorded_per_round": ["salt", "prompt_sha256", "prompt_bytes", "per-session usage", "round wall_s", "admissibility used (primary or substitute), its value and the verdict"]
    },
    "shape_of_a_round": "one round = the derived prompt fired at `rows` = 4 sessions concurrently, then the round's serve-unit record, its peers-during capture, its guard journal window and its three pool moments.",
    "snapshot_moments": ["baseline", "post_restore"],
    "snapshot_moments_note": "where every snapshot lives, so a rule can name a missing one instead of overlooking it: `baseline` (the pre-flight moment), `post_restore` (the end state, `post_restore.pool`), and for every recorded round r the three `rounds[r].snapshot_<kind>` for each `moment_kinds` entry. `all_snapshots()` in analyze.py is built from exactly this rule plus the round list.",
    "moment_kinds": ["before", "during", "after"],
    "moment_reason": "before/during/after per round, not just after: a cold round's own content is `committed` while the round is in flight and becomes `cached` only once its sessions end (registration 2's cold round 1 recorded cached 0.047 while its warm rounds recorded 3.327 — the same content in two different fields). Reading only the post-round moment lets the guard's 20 s trim window decide the answer; the `during` moment is captured while active > 0, when the guard cannot trim, so what it reports is the deck's footprint, not the supervisor's.",
    "snapshot_fields": ["ts", "cached_gib", "committed_gib", "limit_gib", "reserved_gib", "peak_gib",
                        "pending_gib", "pool_backing", "registration", "compile_errors", "error_code",
                        "models_non_empty", "vram_used_gib", "vram_total_gib", "dmesg_gpu_events",
                        "peers", "peers_raw"],
    "pool_number_source": "/v1/status -> server.resources.pools[0].memory.retained (the apu192k-20261203/snap192k.py read), NOT /metrics (no pool numbers) and NOT /v1/models (no capacity_tokens on this SDK, trap 25b). Second source: the guard's own 20 s heartbeat line from the journal, per round — the pool series that survives a serve restart.",
    "vram_source": "host.vram_probe at every moment (PCI BDF, trap 43; the 1.0 GiB BAR aperture, docs/50 row 18).",
    "page_fault_source": "host.dmesg_probe counted at baseline, at every round moment and after the end state.",
    "peer_source": "host.ss_probe before the run, during every round and at the end state; the raw text is kept per moment and the parsed list must equal what the raw parses to.",
    "guard_source": "host.guard_journal_probe over each round's own window plus host.guard_unit_probe before the run, after every round and at the end state; the effective trim threshold comes from gate.GUARD_THRESHOLD.",
    "session_tokens_source": "each session records the whole `usage` object: prompt_tokens, completion_tokens and prompt_tokens_details.cached_tokens.",
    "completion_source": "each session records its HTTP status and the raw response body (or the error text), not just a boolean.",
    "aggregation": "max",
    "aggregation_note": "every multi-round quantity is max() over the moments (max cached, max committed) plus a classification; analyze.py --selftest greps its own source to prove no mean/average/median exists (trap 20)."
  },

  "thresholds": {
    "ROUNDS": 4,
    "SESSIONS_PER_ROUND": 4,
    "TOKENS_PER_SESSION": 60000,
    "SESSION_PROMPT_TOKEN_TOLERANCE": 0.01,
    "MAX_CACHED_TOKENS_PER_SESSION": 512,
    "MIN_COLD_ROUND_WALL_S": 120,
    "MAX_COMMITTED_GIB": 48.0,
    "AT_REST_D3_COMMITTED_GIB": 19.534561,
    "OBSERVED_D3_ROUND_COMMITTED_GIB": 28.847061,
    "PHYSICAL_CONTENT_BYTES_PER_TOKEN": 3072,
    "MEASURED_CACHE_GIB_PER_DOCUMENT_SET": 3.327492,
    "MEASURED_DOC_TOKENS": 240172,
    "PLATEAU_TOL_GIB": 0.25,
    "MAX_POST_RESTART_CACHED_GIB": 1.0,
    "MAX_NEW_DMESG_GPU_EVENTS": 0,
    "MAX_GUARD_RESTARTS": 0,
    "DEADLINE_MIN": 45
  },

  "threshold_derivations": {
    "ROUNDS": "4. The question is 'does cached grow per distinct round, and does it stop?' — that needs a rising segment AND a segment after it to compare against, and it has to be affordable. Registration 2's six rounds cost 151.7 s + 5 x 13.8 s because five were warm; four GENUINELY cold rounds cost 4 x 151.7 = 606.8 s of measured prefill. Four is the count the row-18 correction implies (registration 1 ran 2 bursts, registration 2 ran 6 rounds of one document), it is the largest count that fits one window at the cold cost this box actually charges, and it is enough to separate the three candidate answers — flat (everything evicted), jump (one round retained, the rest evicted: registration 2's shape) and monotonic (still climbing at round 4: the trap-45 answer).",
    "SESSIONS_PER_ROUND": "4 — the deck's own `definition.rows: 4` / `max_sessions: 4`, read from the registered d3 deck file (sha 6db07d0a...), so one round is one full pass of the deck's declared concurrency. The same registered value in registrations 1 and 2.",
    "TOKENS_PER_SESSION": "60,000 — the shape every prior record on this deck used (60,026 measured by registration 1, 60,043 by registration 2, from the same 45x5000 filler kept here). Holding the shape fixed is what makes this window's numbers comparable to the two it corrects.",
    "SESSION_PROMPT_TOKEN_TOLERANCE": "0.01 (trap 44: a label is not evidence of its shape). A session whose reported prompt_tokens is more than 1% off 60,000 voids the run instead of being quietly relabelled. The prompt's BYTE length is checked exactly, because the construction is registered — so a driver that sent a different prompt is caught by hash and byte count, and the tolerance covers only the tokenizer's rounding.",
    "MAX_CACHED_TOKENS_PER_SESSION": "512 — 'at or near zero' made numeric. A truly cold prompt has no prefix to match; the live probe (a fresh 29-token prompt against the d3 service) reported cached_tokens = 0. 512 is 0.85% of the ~60,043-token prompt: above anything the server could account as prefix bookkeeping, 117x below the ~60,043 a warm hit reports.",
    "MIN_COLD_ROUND_WALL_S": "120. Every cold 4x60K round ever measured on this box took 150.9-151.7 s (registration 1 burst 1 150.9 s; registration 2 round 1 151.7 s; the soak-deploy pre-fix runner's round 151.54 s) and every warm one took 12.5-13.94 s (registration 2 rounds 2-6 12.81-13.94 s; the soak's two warm rounds 13.76 s and 13.75 s). 120 sits below the coldest observation and 8.6x above the warmest one, so the two bands cannot be confused by a slow warm round or a fast cold one.",
    "MAX_COMMITTED_GIB": "48.0 — the ceiling both prior registrations use, derived by both as 0.75 x the 64.0 GiB pool limit (68,719,476,736 B read off the live pool's own limit field; registration 1 wrote it as max_committed_bytes 51539607552), i.e. a registered 16.0 GiB of headroom under the pool. Headroom above the highest healthy d3 reading on record: 48.0 - 28.847061 = 19.152939 GiB (the headroom the deck needs, and it is not arbitrary — see the projection). The ceiling genuinely discriminates for THIS shape: one cold 4x60K round costs 28.847061 - 19.534561 = 9.312500 GiB of committed on this exact deck (both inputs registered), so with no eviction 4 rounds put committed at 19.534561 + 4 x 9.312500 = 56.784561 GiB > 48.0 (47.472061 after three rounds) — the run breaches it at the last round if nothing is ever evicted, and sits at 28.847061 if everything is.",
    "AT_REST_D3_COMMITTED_GIB": "19.534561 — registration 1's d0/resting baseline, used here as the constant the per-round cost is measured against.",
    "OBSERVED_D3_ROUND_COMMITTED_GIB": "28.847061 — registration 2's committed at every d3 round. Its difference from AT_REST_D3_COMMITTED_GIB is the registered cost of one cold 4x60K round's KV on this deck (9.312500 GiB); the E2 row prints it, so the ceiling and the projection cannot be tuned independently.",
    "PHYSICAL_CONTENT_BYTES_PER_TOKEN": "3,072 B/token — target 1,024 B/position (storage.loom:51 %kv_position_bytes) + drafter 2,048 B/position (AGENTS trap 42: the drafter declares its own second cache region at 2,048 B/position). The floor every cached-bytes rule must clear; registrations 1 and 2 both registered it and both took max(measured, physical).",
    "MEASURED_CACHE_GIB_PER_DOCUMENT_SET": "3.327492 — registration 2's `cached` for rounds 2-6, which row 18's correction attributes to exactly ONE round's 4x60K KV; registration 1 measured 3.282143 GiB for the same shape, so two independent windows agree within 1.4%. Registered as a raw input, and the rate is derived from it in code (see measurement/derived), so the measurement and the rule cannot drift apart.",
    "MEASURED_DOC_TOKENS": "240,172 = 4 x 60,043 — the token count that measurement actually covered (registration 2's measured prompt_tokens per session x its 4 sessions). Denominator discipline is the defect class AGENTS §9b was written for: the earlier finding divided 3.327492 by 480,208 tokens (two bursts) and printed 7,338 B/token.",
    "PLATEAU_TOL_GIB": "0.25 — the tolerance both prior registrations register for 'a round changed nothing' (registration 1's MAX_BURST_GROWTH_GIB, itself taken from apu-deployed-d3-decode-20261207's restore pool gate and justified there as ~20x the measured same-arm jitter of 0.011-0.013 GiB). Reused unchanged so 'flat' means the same thing in all three windows.",
    "MAX_POST_RESTART_CACHED_GIB": "1.00 — registration 1's ceiling for a freshly served process (it measured 0.024776 after its restore). Applied only when the end state was produced by a serve (the REFUSE path's rollback); when the subject deck is simply kept served there is no fresh process and nothing to clear — see failure_signatures.E3_cached_over_content.",
    "MAX_NEW_DMESG_GPU_EVENTS": "0 — any new 'page fault|GCVM|gpu reset' line voids the run (trap 46: a GPU fault is a different failure mode and must not be reported as an answer to H3).",
    "MAX_GUARD_RESTARTS": "0 — see guard_rule. A guard restart is an observation the verdict must name, never a pass.",
    "DEADLINE_MIN": "45 min (2,700 s). Registered work: 4 cold rounds x 151.7 s = 606.8 s, plus one serve_deck.sh call (measured 12 s at the row-18 d3 deploy, 14.7-14.9 s in registration 1/2's serves), plus ~14 pool probes at ~2 s each and the end-state verification. Estimate ~800 s; the ceiling is 3.4x the estimate and its job is to catch a hang (trap 29/40), not to describe the typical case."
  },

  "failure_signatures": {
    "E1_terminal_deck_state": [
      "`/v1 status` loom.registration == 'failed' at any moment (the pre-flight baseline, any round's before/during/after, the serve record, or the end state)",
      "`loom.error.code` non-null at any moment — code 8 is the terminal 'model residency is waiting for capacity' of trap 45, code 3 the deck-range refusal",
      "/v1/models empty, or not containing the model the live deck publishes",
      "a session answered HTTP 503, or its body matches 'waiting for capacity' (a refusal is a RESULT here, not a broken session — folding the first into the second is how a gate reports an exhaustion as a harness problem)"
    ],
    "E2_committed_over_ceiling": "max(committed) over every d3-process moment > thresholds.MAX_COMMITTED_GIB (48.0 GiB, derived in threshold_derivations with its projection printed in the report)",
    "E3_cached_over_content": "max(cached) over the d3 rounds > ROUNDS x SESSIONS_PER_ROUND x TOKENS_PER_SESSION x max(MEASURED_CACHE_GIB_PER_DOCUMENT_SET x 2^30 / MEASURED_DOC_TOKENS, PHYSICAL_CONTENT_BYTES_PER_TOKEN) / 2^30 — the pool holds more than the distinct content it was given can occupy — or, when the end state was produced by a serve, its cached exceeds MAX_POST_RESTART_CACHED_GIB (a kept-served end state has no fresh process to clear, so the end-state clause is skipped and the live pool is reported inline)",
    "E4_guard_intervention": "any `action=restart` by loom-pool-guard-apu inside the run window (guard_rule), or a guard-reported state=failed / unreachable / model_absent / error=restart_failed",
    "V4_gpu_health": "the dmesg GPU-event count rises above baseline + MAX_NEW_DMESG_GPU_EVENTS — a fault voids rather than answering, because a crashed GPU is not a pool measurement (trap 46)",
    "V7_unexplained_serve_restart": "loom-serve-apu's MainPID/ExecMainStartTimestamp changed during the run with no matching guard `action=restart` — a crash, therefore VOID, recorded with the round it happened in",
    "V8_warm_round": "a round whose sessions report cached_tokens > MAX_CACHED_TOKENS_PER_SESSION, or (with no cached_tokens key) whose wall_s < MIN_COLD_ROUND_WALL_S: the round measured a warm repeat — registration 2's exact defect — and cannot be scored as an answer to H3"
  },

  "guard_rule": {
    "left_enabled": true,
    "observed": "live ExecStart, read 2026-12-08 (pid 728894): /usr/bin/python3 /home/austinsr/loom03/tools/loom-pool-guard.py --base http://127.0.0.1:8402 --unit loom-serve-apu --model inkling-apu-pool64-d3-rebased --interval 20 --min-mem-available-gib 10. The --trim-cached-gib flag is ABSENT, so loom-pool-guard.py:249's argparse default of 1.0 is the effective threshold, and :216 trims only when active == 0 and cached > 1.0 GiB.",
    "can_it_act_between_rounds": "yes, and the window is built to know it. The guard ticks every 20 s; a round takes 151.7 s with a 0 s pause before the next, so 0-1 ticks land in the post-round window where active == 0 and a trim would fire. A plateau produced by a trim is a pool emptied by the supervisor, not by eviction. So this window (a) registers the threshold as a read number (gate.GUARD_THRESHOLD), (b) counts trims in every round's own journal window, and (c) takes a `during` snapshot while active > 0, when the guard cannot trim.",
    "attribution": "actions are classified from the guard's own log vocabulary: `action=restart unit=...` (a restart), `action=trim http=... committed=...->cached=...` and `action=pin ...` (idle work — recorded, and the mechanism by which `cached` is shed), `state=failed code=... | state=unreachable | state=model_absent | error=restart_failed` (the watched server was in trouble), and the periodic `state=ready committed=.. cached=..` heartbeat samples (the pool series the guard sees).",
    "verdict_rule": "a guard **restart** (`action=restart` in the window) is REFUSE / E4 — the deck did not hold the rounds unaided. A guard **trim** or **pin** never refuses on its own but is counted per round and printed, and the growth row names whether the observed plateau is `attribution=guard-trim` or the pool's own eviction. A serve restart with no guard action behind it is V7 (a crash) and voids the run.",
    "not_overridable": "the driver never restarts, stops or reconfigures the guard; the only sanctioned service action is the pinned serve route in subject.serve_tool."
  },

  "decision_rule": {
    "verdicts": ["ADMIT", "REFUSE", "VOID"],
    "precedence": [
      "V0 schema: the summary is unreadable, a required section/round/session/moment is absent, or post_restore is neither a full end-state record nor the {\"pending\": true} marker -> VOID",
      "V6 registration pairing: summary.prereg_sha256 != the loaded registration sha, summary.window != this window, or mode/url inconsistent -> VOID",
      "G pre-flight gate: the recorded gate refused -> REFUSE",
      "S d3 serve: the arm the registration names to serve was not served with the registered deck sha, the registered serve tool, draft_depth 3, and a ready registration with a working completion probe -> REFUSE",
      "V1 rounds and sessions: fewer than ROUNDS rounds; a round whose salt/prompt_sha256/prompt_bytes are not what prompt_rule produces; a duplicated salt; the wrong session count; a session spec (max_tokens/temperature/stream) that is not the registered one; a session that failed for a reason that is not a capacity signature; a prompt_tokens off tolerance -> VOID",
      "V8 cold admissibility: any recorded round was warm (see measurement.cold_admissibility); a warm round 1 voids the run outright -> VOID",
      "V2 readiness: a moment whose registration is neither 'ready' nor 'failed', whose compile_errors != 0, whose pool numbers are unreadable, whose pool limit != the registered pool, whose vram could not be parsed or whose peers block is missing -> VOID",
      "V3 contamination: a peer outside the allow-list and the captured baseline at any capture moment -> VOID (labelled contaminated, never averaged over)",
      "V4 gpu health: a new dmesg GPU event -> VOID (trap 46)",
      "V5 deadline: wall time over DEADLINE_MIN, or summary.deadline_s != the registered one -> VOID",
      "V7 unexplained serve restart: the serve unit moved with no guard action behind it -> VOID",
      "E1 terminal deck state: registration failed / error.code / empty /v1/models / 503 waiting-for-capacity at any moment -> REFUSE",
      "E2 committed margin: max committed > MAX_COMMITTED_GIB -> REFUSE",
      "E3 cache over content: max cached over the rounds over the derived bound, or a served end state whose cached exceeds MAX_POST_RESTART_CACHED_GIB -> REFUSE",
      "E4 guard intervention: any guard restart in the window -> REFUSE, worded as 'the guard acted; the deck did not hold the rounds unaided'",
      "otherwise -> ADMIT"
    ],
    "precedence_note": "every rule is computed and printed even when an earlier one already decided the verdict — an early-return analyzer hides the rules it never reached. V0/V6 short-circuit because nothing downstream is meaningful without them, and a run that ended at a refused gate has no serve or rounds to require. VOID and REFUSE are different verdicts with different consequences and are never conflated.",
    "vocabulary": "ADMIT = draft_depth 3 stands (see consequence). REFUSE = an admissible measurement says withdraw. VOID = the run itself is not admissible and the question stays open; VOID is never reported as REFUSE and REFUSE is never softened to VOID.",
    "never_a_mean_of_means": "max() plus a classification is everything the analyzer aggregates, asserted by analyze.py --selftest, which greps its own source for mean/average/median/statistics (trap 20: a pre-registered rule computed by hand)."
  },

  "consequence": {
    "admit": "draft_depth 3 stays live. Append a DATED note under row 18 of lean-kernel docs/34-DEPLOYMENT-LEDGER.md — the row itself is not rewritten — recording this registration's sha, the per-round cold evidence (cached_tokens and wall_s per round), the growth curve, the verdict and that the exhaustion question row 18's correction left open is now answered.",
    "refuse": "roll back to draft_depth 0 IMMEDIATELY via the pinned route `cd /home/austinsr/apu-rebase-l2-20261207 && PROBE_TIMEOUT=1200 ./serve_deck.sh /home/austinsr/loom-decks/inkling-apu-pool64.json inkling-apu-pool64 64gib rollback-d3`, verify (deck sha 890fbb84..., program sha c8ab834b..., non-empty /v1/models containing inkling-apu-pool64, a real completion, both units active, MainPID, vram, dmesg, pool), and append the failing round table plus the failure signature to the ledger as a WITHDRAWAL of draft_depth 3.",
    "void": "the service keeps the deck it is on (d3, the pre-run state) and the question stays open — no withdrawal and no fourth registration from this window, and the verdict is reported as VOID, never as REFUSE.",
    "ledger_placement": "lean-kernel `docs/34-DEPLOYMENT-LEDGER.md` is the ledger AGENTS §2 names (there is no `loom-optimized:docs/34...`). Notes are appended under row 18 with their own date; the row's own text and registrations 1/2/soak-deploy's files are never edited."
  },

  "serve_and_end_state": {
    "served_by_this_window": "yes — `cd /home/austinsr/apu-rebase-l2-20261207 && PROBE_TIMEOUT=2400 ./serve_deck.sh /home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json inkling-apu-pool64-d3-rebased 64gib d3distinct` via the pinned route in subject.serve_tool. The box already serves that exact deck (row 18, MainPID 728808), so this is a re-apply of the registered deck, not a swap; the tool re-verifies the program sha, /v1/models and the 17x23 -> 391 completion and reverts its own sha-sidecared backups if the serve does not come up ready. Serving is also what gives the growth curve an unambiguous zero: a fresh d3 process starts at cached 0.013943 / committed 19.534561 (registration 1's registered reading), so every later GiB belongs to a named round.",
    "restore": {
      "registered_before_served": true,
      "mechanism": "atexit + SIGINT + SIGTERM handlers installed before the serve, plus a `post_restore` written as {\"pending\": true} at run start and replaced by the real end-state record at settle — so V0 can judge a run in flight, an aborted run still gets an end-state record, and the analysis on disk is always rendered from everything the run measured.",
      "arm_rule": {
        "admit_or_void": "keep — the d3 deck stays served and is verified in place (no gratuitous restart), because restarting the subject to 'verify' a deck that is already live would throw away the pool state the window just measured",
        "refuse": "served — the registered d0 deck via `PROBE_TIMEOUT=1200 ./serve_deck.sh <d0_deck> inkling-apu-pool64 64gib rollback-d3` (row 18's rollback command), recorded with the rollback file, its sha and the note",
        "in_flight": "pending — the {\"pending\": true} marker; a legal V0 shape so an aborted run is judged VOID rather than unreadable",
        "settle_order": "the driver computes the verdict once with post_restore pending (V0 accepts the marker; the rules that need the end state report themselves as pending) to choose the arm, executes it, writes the real record, then recomputes and rewrites analysis.txt from the complete summary. This is registered so the end state is not chosen by looking at the final answer without saying so."
      },
      "action_values": ["served", "keep", "pending"],
      "verify": ["`action` in {served, keep} and matching the arm_rule for the computed verdict",
                 "deck and deck_sha256 of whatever is served == the registered sha for that arm",
                 "program_sha256 == subject.program_sha256 (program_sha_ok)",
                 "models non-empty AND containing the arm's model id, with models_http recorded (never HTTP 200 alone, trap 25b)",
                 "registration == ready with compile_errors 0 and a null error_code",
                 "the completion probe: ran, ok, and its recorded output (the 17x23 -> 391 completion serve_deck.sh itself runs)",
                 "units: both registered units active, and the serve unit record (MainPID/ExecMainStartTimestamp/NRestarts/raw)",
                 "dmesg_gpu_events (rule V4's final count), vram_used_gib/vram_total_gib (rule V2), pool (rule E3's end-state half) and peers/peers_raw (rule V3)"],
      "never": "no systemctl outside serve_deck.sh, no other unit touched, no deck field other than draft_depth anywhere, nothing written to the casper card, no inference-infrastructure change, and never a stop left behind (trap 29: a window that can leave production down is not a window)."
    },
    "serve_timeouts": {
      "d3": { "ssh_serve_s": 3000, "probe_timeout_s": 2400,
              "derived_from": "measured 12 s at the row-18 d3 deploy (14.7-14.9 s in registrations 1 and 2); 3000 s covers a cold compile+load of the 26-kernel program at 64 GiB with ~250x headroom, and the pairing rule in registrations 1/2 (ssh timeout >= probe timeout x 2.5) holds." },
      "d0": { "ssh_serve_s": 1200, "probe_timeout_s": 900,
              "derived_from": "measured 14.9 s (registration 1) and 14.7 s (registration 2) for the d0 serve, and the row-18 rollback command itself uses PROBE_TIMEOUT=1200." }
    },
    "other_timeouts": { "http_request_s": 900, "round_wall_s": 1800, "sha256_s": 600, "ssh_generic_s": 60 }
  },

  "out_of_scope": [
    "registrations 1 and 2 and the soak-deploy action record — their files, results and verdicts are not touched, amended or re-judged",
    "a fourth registration: this window either settles the question or withdraws d3",
    "speed: composite tok/s, ratios and MDE belong to apu-deployed-d3-decode-20261207 and are not recomputed here",
    "any program change, any deck field other than draft_depth, any inference-infrastructure change, the casper card",
    "numerics beyond the 17x23 -> 391 completion that the serve and the end state require"
  ]
}
```
<!-- REGISTRATION-JSON-END -->

## 1. Question

Registrations 1 and 2 measured one cold 4×60 K fill plus warm repeats and disagreed about what the 3.3 GiB
they saw meant. The row-18 correction states the defect precisely: the salt sat at the **end** of a
225,076-byte filler, so rounds 2–6 were prefix-cache hits on a shared prefix, and the plateau was the cache
holding **one** round's KV. What trap 45 and that correction both leave open is: **when the content is
genuinely distinct every round, does `cached` grow per round, plateau, or jump — and does the deck survive
it?** This window answers it by construction rather than by assertion: the salt is in the first line, the
filler is rotated by a per-round offset, every round's bytes are recomputable from the registration, and
every round must prove it was cold before the analyzer is allowed to count it.

## 2. What makes a round count (the part registration 2 got wrong)

| evidence | where it comes from | what registration 2 recorded |
|---|---|---|
| `usage.prompt_tokens_details.cached_tokens`, per session | the completion's own `usage`; the driver stores the whole object, so a missing key is a measured absence (verified present on this SDK by a live 29-token probe returning `cached_tokens: 0`) | only `prompt_tokens` / `completion_tokens`, so a 13.8 s warm round and a 151.7 s cold one were indistinguishable in `summary.json` |
| round `wall_s` vs `MIN_COLD_ROUND_WALL_S = 120` | measured around the four concurrent sessions | 151.7 s (round 1) vs 13.8 s (rounds 2–6), in **all five** attempt directories |
| `prompt_sha256` + `prompt_bytes` vs `prompt_rule` | the analyzer recomputes the prompt for the round | the sha matched *a* rule, but the rule itself put the salt after the filler |

The analyzer **voids** a warm round (V8) and never averages it in; a warm **round 1** voids the whole run,
because round 1's content is exactly what an unsalted or replayed harness reuses. The rule prints which
evidence it used and the value it compared, so "cold" is a measured fact with a threshold, not an adjective.

## 3. What the run produces

`results/<runid>/` — `gate.json` (every registered check, its rule, its registered value and what it read),
`summary.json` (everything measured: gate state and moments, the serve record, per-round sessions/salt/sha/
three pool moments/peers/guard, the end state), `analysis.txt` (the whole rule table, the derived numbers,
the per-round table and the verdict), and `logs/` (serve logs, per-round session dumps, guard journal
windows, raw `ss` captures). Every write is `.tmp` + fsync + `rename`, and `results/LATEST` is re-pointed
by the same code path (trap 36: a gate must never judge a file it did not write in this invocation). The
report pastes the analyzer rather than restating it (trap 20).

## 4. Amendments

None. (Any later amendment appends here; the `prereg_sha256` a summary carries is what makes a stale
pairing visible — V6 — and an amendment therefore produces a new sha, never a silent rule change.)
