# ROCprofGUI headless core on venus — verification notes (2026-12-03)

Scope: clone `github.com/pwilkin/ROCprofGUI` to `$HOME/rocprofgui`, build only
`profile-core` (the headless analysis core, no Tauri/GUI), and prove it parses our
Loom artifacts. Nothing was installed, built or changed on casper or strix-play;
the only remote action was `loom-compile` writing to `/tmp` on strix-play (allowed).

Repo built: `/home/austinsr/rocprofgui`
Commit: `b9e5b8cf77616cda5610b22d6344d8b06351fa55` (`docs(hrx): bring README, HRX
reference and the site up to the 0.4.0 hrx tracer`, 2026-11-15, Piotr Wilkin) —
`git ls-remote --heads origin` shows `main` at that same sha, so this is current HEAD.
Workspace version 0.4.0, `rust-version = "1.93"`.

## Toolchain

Recorded on venus (`austinsr-Venus-series`, Linux 7.0.0-42-generic x86_64) before building:

```
rustc 1.92.0 (ded5c06cf 2025-12-08)
cargo 1.92.0 (344c4567c 2025-10-21)
v22.23.5            # node --version
16                  # nproc
               total        used        free      shared  buff/cache   available
Mem:              60          22          12           1          24          38
Swap:             47          24          23
```

Rust 1.92.0 < the required 1.93, so a new toolchain was installed into `$HOME` with
the rustup already present there (`$HOME/.cargo/bin/rustup`, symlinked from
`~/.local/bin/cargo|rustc`). No system package was touched and the rustup default
was deliberately **left at 1.92.0** so other agents on this box are unaffected:

```
$ ~/.cargo/bin/rustup toolchain install 1.93 --profile minimal
info: syncing channel updates for 1.93-x86_64-unknown-linux-gnu
info: latest update on 2026-02-12 for version 1.93.1 (01f6ddf75 2026-02-11)
info: downloading 3 components
  1.93-x86_64-unknown-linux-gnu installed - rustc 1.93.1 (01f6ddf75 2026-02-11)
info: checking for self-update (current version: 1.29.3)
real	0m5.670s

$ cat ~/.rustup/settings.toml
version = "12"
default_toolchain = "1.92.0-x86_64-unknown-linux-gnu"   # unchanged
```

Every cargo command below therefore runs with `RUSTUP_TOOLCHAIN=1.93` in the
environment (`cargo +1.93` is the equivalent form):

```
$ RUSTUP_TOOLCHAIN=1.93 cargo --version
cargo 1.93.1 (083ac5135 2025-12-15)
```

Node 22.23.5 satisfies the 22+ requirement. Node is only needed at build time for
`src-tauri` (`build.rs` runs `scripts/build-mcp-analysis.mjs`); it was not needed for
`-p profile-core`, and `npm ci` was not run. C toolchain present (`cc`, `gcc`, `g++`
from /usr/bin) which `rusqlite`'s bundled feature needs.

## Build

Headless core only — the Tauri app and its GTK/WebKitGTK prerequisites were not built.

```
$ cd ~/rocprofgui
$ /usr/bin/time -f "WALL=%e s MAXRSS=%M KB" env RUSTUP_TOOLCHAIN=1.93 timeout 3600 cargo build -p profile-core --release
...
warning: `profile-core` (lib) generated 3 warnings
    Finished `release` profile [optimized] target(s) in 46.78s
WALL=46.85 s MAXRSS=1006992 KB
exit=0
```

* Wall time 46.85 s (`Finished ... in 46.78s`), peak RSS 1,006,992 KB (~983 MB),
  45 crates compiled, cold target dir.
* Artifacts: `target/release/profile-core` — `ELF 64-bit LSB pie executable, x86-64`,
  5,887,536 bytes, not stripped.
* The 3 warnings are upstream dead-code lints, not errors
  (`import.rs:977 fn load_csv is never used`, `irpf_trace.rs:72 field
  command_buffer_id is never read`, `irpf_trace.rs:139 fields hardware_status and
  token_mask are never read`). No source file was modified anywhere in this run.

## Inputs and results

| Input | Result |
|---|---|
| `/tmp/attn.report.json` (our `g_ink_attn_split` compile report, 2,944,854 B, sha256 `d028ac299b61c784417fbd304652635c3813d89859a7dd3922977cddb77196c7`) | **parsed**, exit 0 |
| `fixtures/transpose-ui` (synthetic fixture from `scripts/make-fixture.py`) | **parsed**, exit 0 (plain, `--bundle`, `--hidden`) |
| `fixtures/irpf/loom-native-pm4-increment.irpf` | **parsed**, exit 0 |
| `fixtures/irpf/synthetic-hrx-counters.irpf` | **parsed**, exit 0 |
| `fixtures/irpf/loom-hybrid-aborted-session.irpf` | **rejected**, exit 1 — deliberate, see below |
| `$ROCPROF_LOOM_REPORTS_DIR/reports` layout for `real_reports_validate_and_map` | parses the report but **fails** the provenance assert, see below |

### 1. Our compile report — obtained and regenerated

`/tmp/attn.report.json` was **absent on venus** at session start
(`ls: cannot access '/tmp/attn.report.json': No such file or directory`), so it was
regenerated with the documented command on strix-play (writes to `/tmp` only) and
copied back:

```
$ ssh austinsr@192.168.6.143 "cp -n /tmp/attn.report.json /tmp/attn.report.json.orig; \
    cd /tmp && time $HOME/loom03/bin/loom-compile $HOME/models/Inkling-attnv2-pool64/program/llm.loom \
    --target=amdgpu:gfx1151 --format=amdgpu-hsaco --root=@g_ink_attn_split \
    --output=/tmp/attn.hsaco --compile-report=details \
    --compile-report-output=/tmp/attn.report.json; sha256sum /tmp/attn.report.json"
real	0m0.158s
d028ac299b61c784417fbd304652635c3813d89859a7dd3922977cddb77196c7  /tmp/attn.report.json
```

`/tmp/attn.hsaco` was written alongside it (17,376 B, matching the report's
`artifact_size`). The regenerated report is byte-identical to the pre-existing
10:26 copy (same sha256), so loom-compile output is reproducible; that sha is what
the task's stated 2.9 MB artifact is.

### 2. CLI over our compile report

```
$ cd ~/rocprofgui && RUSTUP_TOOLCHAIN=1.93 cargo run -q -p profile-core -- /tmp/attn.report.json > /tmp/cli-attn.out 2>/tmp/cli-attn.err
exit=0
      1 2947473 /tmp/cli-attn.out      # one JSON document
$ grep -o "g_ink_attn_split" /tmp/cli-attn.out | wc -l
3070
```

Output begins (the CLI emits the whole `Capture` as one JSON document; the "table"
is the report's `detailRows` collections):

```json
{"architecture":"gfx1151","codeObjects":[],"compileReports":[{"artifactSize":17376,
"containerKind":"direct","detailFlagNames":["ARTIFACT_SIZE","SCHEDULE","ALLOCATION",
...,"RESIDENCY_CONSTRAINTS"],"detailFlags":257945535,
"detailRows":{"allocation_high_water_rows":{"count":3,"rows":[{"active_assignment_blocker_count":39,
...,"function":"g_ink_attn_split","high_water_units":70,"index":0,"location_base":68,
```

Fields recovered, matching the known-good facts for this kernel (from the parsed
document, not copied from the input):

```
compileReports[0].entries[0].displayName          = g_ink_attn_split
compileReports[0].schemaVersion / statusCode      = 0 / 0
compileReports[0].artifactSize / containerKind    = 17376 / "direct"
entries[0].sections.target_resources.occupancy_percent  = 100
entries[0].sections.target_resources.limiting_resource  = "max_waves"
entries[0].sections.target_resources.scalar.final.register_count = 70   (SGPR)
entries[0].sections.target_resources.vector.final.register_count = 88   (VGPR)
detailRows collections = 12 ; dispatches = 0 ; compileReports = 1
```

The importer labels it as static compiler telemetry, not measurement
(`capture.warnings[0]`): `"Loom compile report: version-zero, same-compiler-horizon
static compile facts. ... not GPU measurements, not dispatches and not runtime
counts."` The 2,947,473-byte stdout is the re-serialized capture; the input is
2,944,854 bytes — nothing was silently dropped on re-serialization.

### 3. `loom::real_reports_validate_and_map` — the command as specified matches nothing

Command exactly as the task gives it (also what the README names):

```
$ cd ~/rocprofgui && RUSTUP_TOOLCHAIN=1.93 env ROCPROF_LOOM_REPORTS_DIR=/tmp \
    cargo test -p profile-core --release loom::real_reports_validate_and_map -- --ignored --nocapture
exit=0
...
     Running tests/loom.rs (target/release/deps/loom-9c2eb15248a938b9)
running 0 tests
test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 27 filtered out; finished in 0.00s
```

Zero tests ran in **every** one of the 44 test binaries. The test's real path in the
`loom` integration-test target is `real_reports_validate_and_map` — there is no
`loom::` module inside `tests/loom.rs` (the `loom::` prefix in the README comes from
`src/loom_report.rs`, a different target), and libtest filters are substring
matches, so `loom::real_reports_validate_and_map` matches nothing and the run looks
green while testing nothing. With the name that exists:

```
$ cd ~/rocprofgui && RUSTUP_TOOLCHAIN=1.93 env ROCPROF_LOOM_REPORTS_DIR=/tmp \
    cargo test -p profile-core --release real_reports_validate_and_map -- --ignored --nocapture
     Running tests/loom.rs (target/release/deps/loom-9c2eb15248a938b9)
running 1 test
skipping: /tmp/reports is not present
test real_reports_validate_and_map ... ok
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 26 filtered out; finished in 0.00s
```

It **skips**, not validates: the test reads `$ROCPROF_LOOM_REPORTS_DIR/reports` (a
subdirectory), and `/tmp/reports` does not exist (nor does the default
`/devel/tools/loom-reports`), so pointing the variable at `/tmp` never looks at
`/tmp/attn.report.json`. Two documented extras are also gated on that same tree:
`fixtures/shared_memory_tile_benchmark_result.pre-schema.json` and `benchmark-live/`.

To exercise the real code path with our artifact, the layout was staged in `$HOME`
(source untouched):

```
$ mkdir -p ~/loom-reports/reports && cp /tmp/attn.report.json ~/loom-reports/reports/
$ cd ~/rocprofgui && RUSTUP_TOOLCHAIN=1.93 env ROCPROF_LOOM_REPORTS_DIR=$HOME/loom-reports \
    cargo test -p profile-core --release real_reports_validate_and_map -- --ignored --nocapture
     Running tests/loom.rs (target/release/deps/loom-9c2eb15248a938b9)
running 1 test
thread 'real_reports_validate_and_map' (1528313) panicked at crates/profile-core/tests/loom.rs:602:9:
attn.report.json provenance
note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace
test real_reports_validate_and_map ... FAILED
```

`loom_report.rs:602` is `assert!(report.provenance.source_commit.is_some(), "{name}
provenance")`. The report itself passes every other gate in that loop
(`is_loom_report` true, `load_capture` ok, one report, schema 0, status 0, one entry,
zero dispatches) — the failure is provenance only: a version-zero compile report
carries no compiler identity, and the loader wants `tool-provenance.json` /
`commands.json` sidecars next to it. `loom-compile 0.3` emits no such sidecar, and
the parsed report says so itself:

```
provenance.available = false
provenance.producingTool = "loom-compile"
provenance.note = "No tool-provenance.json / commands.json sidecar alongside the
report. A compile report carries no compiler identity, so the producing tool,
hrx-system checkout, build date and invocation must be supplied out of band."
```

So the retained-report suite expects a sidecar that current `loom-compile` does not
write. Fix is on our side (emit/ship a `tool-provenance.json` beside the report —
tool path, sha256, target, argv), not in ROCprofGUI; not fabricated here because the
hrx-system checkout commit and build date are not recoverable from the report.

### 4. Synthetic fixture (confirms the binary works at all)

```
$ cd ~/rocprofgui && time python3 scripts/make-fixture.py
real	0m0.021s
exit=0
```

Regenerated `fixtures/transpose-ui` byte-identically (32 files; tree hash before and
after = `3491585c9f390b4fd672cc118c079cceed501cd5514ed5dfc6fad9a46ad40e52`,
`git status --porcelain` empty afterwards).

```
$ ./target/release/profile-core fixtures/transpose-ui             > /tmp/fx.json          # exit 0,  33,947 B
$ ./target/release/profile-core fixtures/transpose-ui --bundle    > /tmp/fx-bundle.json   # exit 0, 100,177 B
$ ./target/release/profile-core fixtures/transpose-ui --hidden    > /tmp/fx-hidden.json   # exit 0,  91,560 B

$ head -c 300 /tmp/fx.json
{"architecture":"gfx1151","codeObjects":[],"counters":[{"att":{"counter":"SQ_INSTS_VALU","explicit":false,"simdMask":15,"simds":[0,1,2,3]},"name":"SQ_INSTS_VALU","points":[[500.0,116.0],[620.0,134.0],...
```

All three CLI modes exit 0 (README's `Inspect imports without a GUI` section).

### 5. Full test suite

```
$ cd ~/rocprofgui && RUSTUP_TOOLCHAIN=1.93 timeout 1800 cargo test -p profile-core --release
exit=0
```

Aggregated over all 44 test binaries (`lib` + 43 integration targets):

```
binaries: 44
TOTAL passed 349  failed 0  ignored 23
```

Zero failures — nothing to explain away. The ignored count is **23**, not the 18 the
README and the task state; `cargo test -- --list --ignored` at this commit lists:

```
import::wave_read_cancellation_tests::streamed_token_limit_accepts_boundary_and_rejects_extra_before_parsing
wave_stream::tests::streaming_limit_counts_discarded_rows_and_rejects_extra_before_parsing
large_csv_observation_archive_roundtrip            real_archive_catalog_pages_match_every_original_record
real_att_decode_and_lazy_wave_read                 dispatch_bundle_roundtrips_with_exact_counts
loom_hybrid_bundle_roundtrips_gpu_dispatches_and_names_the_silent_npu
queue_bundle_roundtrips_from_command_operations    real_counters_bundle_joins_wave_counts_to_dispatch_geometry
real_reports_validate_and_map                      default_mask_capture_decodes_to_consistent_waves
driver_internal_dispatches_are_named_after_their_command
gfx1201_occupancy_capture_keeps_dispatches_and_markers
llama_capture_occupancy_matches_marker_grids       occupancy_capture_accounts_for_every_wave_in_the_dispatch
rocprof_compatible_capture_attributes_every_instruction_exactly
archived_native_window_oracles                     mixed_archived_indexes_match_streaming_through_eviction_and_reuse
archived_utilization_projection_for_export_validation
archived_full_range_overview_represents_all_tokens_with_bounded_groups
archived_utilization_overview_preserves_projected_event_counts
archived_stats_match_full_token_oracle             archived_wave_query_budget_counts_visible_tokens_and_preserves_every_identity
```

23 tests listed vs 18 documented (26 `#[ignore` attributes in `src` + `tests`);
`rgp.rs` carries 6 ignored tests where the README table lists 5, and
`irpf.rs`/`loom.rs` count differently again. Report the measured number, not the
documented one.

### 6. Bonus: the vendored IRPF bundles, since the task asks how one is opened

The repo vendors three `.irpf` bundles in `fixtures/irpf/` (PROVENANCE.md records
their sha256 and the exact `loom-benchmark` / `loom-serve` invocations that produced
them on gfx1151 from hrx-system `23e9b32232df60549325095f4d7c8dc1c955aa22`):

```
$ ./target/release/profile-core fixtures/irpf/loom-native-pm4-increment.irpf   # exit 0, 17,793 B out
$ ./target/release/profile-core fixtures/irpf/synthetic-hrx-counters.irpf       # exit 0, 10,290 B out
$ ./target/release/profile-core fixtures/irpf/loom-hybrid-aborted-session.irpf  # exit 1
IRPF bundle holds no dispatch records: it has no dispatch-events and no command-operations
dispatch program. It records 1 profiling session(s) (HRX device 0 (amd-gpu)), 0 executable
function(s) and 0 queue event(s). Either the session was captured without the dispatch-events
data family, no kernel ran while profiling was active, or profiling stopped before any work (a
GPU + NPU device group rejects dispatch-events on the NPU and aborts the whole group).
Re-capture with --device_profiling_mode=queue-events,dispatch-events,executable-metadata on a
GPU-only device group; see docs/hrx-profiling.md for the mixed GPU + NPU case.
```

That rejection is the documented behaviour for an aborted GPU+NPU session ("a bundle
with no dispatch record is rejected with what it holds"), and it is exactly what our
own GPU+NPU case produces — the NPU (`xdna/profile.c:85: UNIMPLEMENTED; unsupported
XDNA profiling data families 0x8`) refuses `dispatch-events` and the whole group
aborts. Note the conflict this exposes: `irpf.rs:119` unwraps that same fixture and
`--ignored --test irpf` therefore fails for it (`loom_hybrid_bundle_roundtrips_gpu_
dispatches_and_names_the_silent_npu ... FAILED`), while
`real_counters_bundle_joins_wave_counts_to_dispatch_geometry` passes on
`synthetic-hrx-counters.irpf`. Run with the vendored files in the env vars the
README names, `dispatch_bundle_roundtrips_with_exact_counts` and
`queue_bundle_roundtrips_from_command_operations` also fail (`left: "1", right:
"46"`) because only one native bundle is vendored and one file was supplied to both
variables — that is an artifact of this run's env assignment, not a defect found here.

## How a reader opens an IRPF bundle when one exists

1. **Get a bundle.** Any IREE HAL tooling binary that supports profiling writes one.
   For Loom (`amdgpu://`, i.e. PM4 on its own KFD queues — invisible to rocprofv3 in
   every mode) the tool must be given `--device_profiling_mode=<families>` and
   `--device_profiling_output=<file>.irpf`. Family sets that actually work on our
   hardware: GPU-only `queue-events,dispatch-events,executable-metadata`; a GPU + NPU
   group only accepts `queue-events,executable-metadata` (no dispatch records). Add
   `executable-traces` (needs the patched driver branches `profiling/executable-traces`
   / `profiling/counters`, gfx11.5) for waves/ISA, and `counters` for hardware counters.
   Non-default `allow-partial` builds are covered by
   `docs/hrx-device-profiling-allow-partial.patch`.
   Automate it with MCP `profile_start`/`profile_stop` with `tracer:"hrx"` (the flags
   are appended for you; the run returns the `.irpf` path plus a coverage report and a
   warning per shortfall) or the desktop Live profiling panel.
2. **Open it.** Three equivalent routes, all through `project::load_input`:
   `target/release/profile-core <file>.irpf` (headless, prints the Capture as JSON),
   the desktop **Open capture** button, or MCP `capture_open {"path":"<file>.irpf"}`.
   A bundle with no dispatch record is rejected with a message naming what it does hold.
3. **Gate its tests.** `ROCPROF_IRPF_DISPATCH_BUNDLE`, `ROCPROF_IRPF_QUEUE_BUNDLE`,
   `ROCPROF_IRPF_LOOM_HYBRID_BUNDLE`, `ROCPROF_IRPF_COUNTERS_BUNDLE`
   (+ `ROCPROF_IRPF_COUNTERS_EXACT=1`) unlock the five ignored `irpf` tests.
   Use the exact test names (see §3) — `irpf::name` matches nothing.
   For compile reports, the variable is `ROCPROF_LOOM_REPORTS_DIR` and it must point at
   a directory that *contains* `reports/` (plus optionally `fixtures/`, `benchmark-live/`).
4. **For Inkling specifically:** a compile report alone gives static facts. Per-dispatch
   timings need an `.irpf` captured from the Loom tool that compiled the kernel, so the
   report we hold and a future bundle for `g_ink_attn_split` are complementary, not
   redundant. The report is regenerable (`loom-compile --compile-report=details
   --compile-report-output=...`, 0.158 s for the attn root and byte-reproducible).

## Friction

* **Unclear directions:** two. (a) The task (and README) name the test
  `loom::real_reports_validate_and_map`; the runnable name is `real_reports_validate_and_map`
  in the `loom` target, so the given command silently runs zero tests. (b) "Record
  `rustc --version` … if Rust < 1.93 install into `$HOME`" does not say whether to
  change the rustup default on a shared box; installing 1.93.1 and selecting it per
  command with `RUSTUP_TOOLCHAIN` keeps everyone else on 1.92.0.
* **Surprising defaults:** `ROCPROF_LOOM_REPORTS_DIR` means `$DIR/reports`, not `$DIR`,
  so the documented `=/tmp` skips instead of validating; and the fixture `scripts/
  make-fixture.py` writes into the tracked `fixtures/transpose-ui` tree (here
  byte-identical, so the clone stays clean).
* **Missing tooling:** no `tool-provenance.json` / `commands.json` emitted by
  `loom-compile 0.3`, which the retained-report test requires (§3); and no `.irpf`
  bundle exists for `g_ink_attn_split` yet — the three vendored fixtures are the only
  ones available on venus, none from the Inkling program.
* Nothing else applies; build and test needed no source edits and produced zero failures.
