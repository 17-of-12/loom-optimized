# REBUILD-FEASIBILITY — W14-B, question 3: can `loom-serve` be rebuilt with the C change?

Lane W14-B, 2026-12-16. Short answer: **the C change exists and is 4 lines, it applies cleanly, and
nothing on this machine can build it.** A rebuild of `hrx-system` would not validate it against the
deployed program either, because the deployed `.loom` program and the C sources are not built from
the same tree. Details and evidence below.

```
/home/user/projects/inkling/reference/hrx-system/           git HEAD 54b42d1d14f23f84986e8f03f27d290c0046ab58
                                                            (2025-12-08), worktree clean (verified 08:41 today)
w14b-cov-host.patch                                         the C change (1573 B) — applies cleanly, see below
/tmp/w14b-probe.hsaco, /tmp/w14b-probe.json                 the SDK compile probe (07:59 today)
```

## 1. The change itself (`w14b-cov-host.patch`)

The task sized it at "~4 lines C + Loom"; the Loom half is W14-B's `w14b-cov.patch` (this lane) and
the C half is exactly four lines, all in
`loom/src/loom/serve/service/text/`:

```diff
--- control.c
+++ control.c
@@ -65,7 +65,7 @@
-      4ull * state->row_count * sizeof(int64_t),
+      5ull * state->row_count * sizeof(int64_t),

--- model.c
+++ model.c
@@ -1146,11 +1146,15 @@
     uint8_t* record =
-        model->control.host.bytes[TEXT_HOST_STATE_BINDINGS].data + count++ * 32;
+        model->control.host.bytes[TEXT_HOST_STATE_BINDINGS].data + count++ * 40;
     iree_unaligned_store_le_u64(record, i);
     iree_unaligned_store_le_u64(record + 8, read_origin);
     iree_unaligned_store_le_u64(record + 16, origin);
     iree_unaligned_store_le_u64(record + 24, row->position);
+    // W14-B: the contract's coverage field. `source_position` is the source-owned
+    // logical position at the consumed frontier (state.h:72-73) — exactly the prefix
+    // length [0, start) that `read_origin` (record + 8) is valid for.
+    iree_unaligned_store_le_u64(record + 32, row->source_position);
```

Why these four lines and no more — every place the record geometry is spelled out:

| what | where | today | after |
|---|---|---|---|
| origins/bindings region length | `control.c:68` | `4ull * state->row_count * sizeof(int64_t)` | `5ull * …` |
| record stride inside the writer | `model.c:1149` | `… .data + count++ * 32` | `… + count++ * 40` |
| the four existing field stores | `model.c:1150-1153` | `record+0 = i`, `+8 = read_origin`, `+16 = origin`, `+24 = row->position` | unchanged |
| the contract field | new, `record + 32` | — | `row->source_position` |

Field semantics taken from `state.h` (same directory):

| record word | C expression | `state.h` declaration | program name (534f6e73) |
|---|---|---|---|
| `record + 0` | `i` | `:57 iree_host_size_t index;` "Stable source-visible identity" | row index |
| `record + 8` | `read_origin` | `:66 uint32_t anchor;` "Owned reader until the cohort retires" | `%recs[0]` read slot |
| `record + 16` | `origin` | `:64 uint32_t slot;` "Owned slot" | `%recs[1]` write slot |
| `record + 24` | `row->position` | `:75 uint32_t position;` "Number of inputs actually consumed" | `%recs[3]` fork |
| **`record + 32`** | **`row->source_position`** | `:73 uint32_t source_position;` "Source-owned logical position at the consumed frontier" | `%recs[2]` **cov** (this contract) |

That `source_position` is the right value for `cov` is the substantive part of the answer to Q1: the
host *does* carry a coverage value per row, and it is not the field the program currently reads as
`fork` (`position`, the consumed count) — it is the neighbouring `source_position`. Stamping it makes
`cov == start` decidable for every step the host publishes, which is precisely the class W12-B's
program-only variant cannot cover (host-driven slot rotations where `start != fork`).

**Verification performed** (no toolchain available, see §2): the patch was applied to copies of the
two files in `/tmp/hostcheck` and re-diffed against the intended result —
`APPLIED COPY == INTENDED COPY (byte-identical)`; `patch --dry-run -p0` on pristine copies reports
both hunks clean; the source tree itself is untouched (`git status --porcelain` in hrx-system = 0
changes, re-verified after the check). No compilation was attempted, so the change is
*patch-verified*, not *compile-verified*.

## 2. Why it cannot be built here

| requirement | source of the requirement | this machine |
|---|---|---|
| Bazel (pinned) | `hrx-system/.bazelversion`; `docs`: "Bazel is the source-tree build system and the source of truth for generated CMake build files" | **absent** — `command -v bazel` → nothing; `~/.cache/bazel` does not exist |
| C/C++ **C++23** compiler with `std::expected` | `docs`: "requires a C++23 compiler and standard library with `std::expected` support" | `gcc 15.2.1` (C++23 ✓), `clang` absent |
| Python 3.12 with `venv` | `docs`: "Install Python 3.12 with `venv` support" | `python3.14` and `python3.12` both present ✓ |
| pinned dev venv (`python dev.py setup`) | `docs`: "`.venv` with the pinned build tools; it does not install a native compiler" | no `.venv` in the checkout; `python3 dev.py … --system tools list` runs (rc 0) but reports no tool roots |
| CMake path | `docs`: "CMake converts the Bazel package declarations during configuration, writing generated CMake under `<build>/.iree/cmake/`" | **`cmake` absent** — `command -v cmake` → nothing |
| third-party archives (rules_mlir et al.) | `MODULE.bazel` / `WORKSPACE`: `cxx`, `mimalloc`, `libbacktrace`, `spirv_headers`, `vulkan_headers`, `google_benchmark`, `googletest`, `libdrm_headers`, `linux_kfd_ioctl_header`, … (18 `http_archive` entries) | **absent** — none vendored in the checkout, no bazel output base to cache them in |
| `dev.py bazel build //loom/src/loom/tools/loom-compile` | `docs` quick start | needs bazel (see above) |

So the first build step (`bazel setup`) needs a download of bazel + the `http_archive` closure plus a
full MLIR/IREE-class compile. That is hours, not minutes, on this host, and it is the same cost for a
1-line or a 400-line C change.

## 3. The deeper problem: the shipped program is not built from this tree

Even a successful build would not close the loop for W14-B:

| fact | evidence |
|---|---|
| The SDK installs are `hrx_loom` **wheels**, not builds from this checkout | `/home/austinsr/loom-0.3.0/.venv/lib/python3.12/site-packages/hrx_loom-0.3.0.dist-info/` (489 entries in its RECORD) — and there is **no** `…dist-info` directory named `loom-0.3.0.*` at all |
| The program monolith we patch has no counterpart in the checkout | the only `.loom` files under `hrx-system/loom/src/loom/serve/service/text/` are `control.loom` (225 KB) and `header.loom`; the 5.9 MB `casper-deployed.w11a-det.loom` / `w8a-combined` artifact is not there, and `header.loom` carries a **fused** `@encode_state`, not the 2-function form W11-A's manifest cites |
| The deployed artifact's provenance is a cache tarball, not a build | `w8a-combined/artifacts.sha256`'s first line pins `534f6e73…` (the base every later lane copies); W11-A/W12-B/W13-B manifests list their own artifacts and their base, and W14-B's own render is `aec0ddcd…` |
| Consequence | a rebuild of `hrx-system` cannot *validate* the 4-line change against the deployed program (different source of truth), and cannot *ship* it either, because casper runs the wheel-installed `loom-serve` whose program came from the cache tarball |

This is the honest reason the program-only route (W12-B, and W14-B's refinement of it) exists at all:
it is the only change that can be *proven against the artifact casper actually runs* without a build.

## 4. Options, costed

| option | what it takes | what it proves | cost on this host | recommend |
|---|---|---|---|---|
| **A. program-only (this lane)** | 18 lines of `.loom`, patcher + 332-compile parity | the program compiles as intended on gfx1201; `cov` defined in one place | done (~95 s of compiles) | **yes** — it is already shipped and needs nothing new |
| **B. build `hrx-system` from source** | install pinned bazel → fetch 18 `http_archive` deps → build `//loom/src/loom/tools/loom-compile` + the serve tool; then produce a wheel and install it | the C change compiles; the host binary can stamp `records[2]` | hours of build + a wheel pipeline; **cannot** be checked against the deployed program (§3) | not now; only when a card window needs a host-side stamp |
| **C. take the host binary from the SDK channel** | pin the next `hrx_loom` release that contains the upstream fix, install into a side venv (the pattern already used: `/home/austinsr/loom-0.3.0/.venv`, `/home/austinsr/tmp-loom-p312`, `/home/austinsr/loom-0.3.0-cu129`) | the *published* host stamps the field | cheap (one venv); needs the change to be accepted upstream first | the real path once the 4 lines land upstream |
| **D. `func.specialize` route (W14-A)** | ship a second root for the fork branch instead of a runtime field | the fork case only | W14-A exists (`../w14a-nanbracket/`), but that lane's own subject is the fp8-KV NaN bracket, and W12-A's earlier `@infer_state` port failed its fingerprint gate (99 vectors) | no |

## 5. The 30-minute probe (what to do instead of a full build) — lane W14-E

If the campaign wants compile-level confidence in the C change without the bazel build:

1. `mkdir /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w14e-heapcheck` with a
   `Dockerfile` pinning `ubuntu:24.04`, `g++-14`, `cmake`, `python3.12`, `bazel=…` from the pinned
   `.bazelversion` (one `apt-get` + one bazel download).
2. `COPY` the checkout (or `git clone -n` at `54b42d1d`), `patch -p1 < w14b-cov-host.patch`.
3. `python3 dev.py bazel build //loom/src/loom/serve/service/text:…` (the target named in
   `text/BUILD.bazel`) with `--keep_going`, and record the log.
4. Expected outcome: either a clean compile of the two files (proves the 4 lines are well-formed and
   that `row->source_position` is in scope at `model.c:1153` — it is, per `state.h:73`), or a short
   error list to fix. Both outcomes are recorded as `build/w14e-probe.log`.
5. Explicitly **not** in the probe: linking `loom-serve`, running it, or benchmarking. Scope is
   "the patch compiles", nothing more.

## 6. What W14-B claims about Q3, in one sentence

The C change is real, four lines, patch-verified against `hrx-system@54b42d1d`, and **not buildable
on this host today** (no bazel, no cmake, deps unvendored), and building it would not validate the
change against the program casper actually runs — so the program-only `cov` (this lane) remains the
only shippable form of the contract fix until either a wheel with the fix ships (option C) or the
campaign pays the build (option B).

## Friction

1. **`docs/` in hrx-system names `model.cc`, but the file is `model.c`.** The doc says
   `model.cc/model.h`; `text/` contains `model.c` (the other 623 C files aside). Line-level
   citations must be taken from the files, not the docs.
2. **Record geometry is spelled as literals in two files** (`control.c:68` `4ull`, `model.c:1149`
   `32`) with no shared constant, so any field-count change is a two-file edit that the compiler
   cannot catch. A `kRowWordCount`-style constant in `state.h` would make the 4-line change
   single-site.
3. **No build recipe is machine-checkable from outside** (`dev.py doctor` needs the venv; there is
   no `RECORD` in the wheel linking it to a commit) — worth an investigation item so the campaign
   stops re-deriving it per lane.
