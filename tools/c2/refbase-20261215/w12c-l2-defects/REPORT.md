# W12-C (halogen): the five L2 harness defects from the W11-D route report — fixed

| field | value |
|---|---|
| lane | W12-C, halogen, no card, no service — `tools/c2/refbase-20261215/w8c-l2-harness/` only |
| dates | 2026-12-16 → 2026-12-17 |
| input | `../w11d-l2-route/REPORT.md` (the deepseek lane's defect list D1–D5) |
| baseline | `l2battery.py` at HEAD `e91c39f` (the W11-C registration, 119 checks in the working copy this lane started from — see Friction on re-running it), `cells.json` derived from it |
| output | `l2battery.py`, `cells.json`, the two amendment headers this file's hash is mirrored into, this report |
| gate | `python3 l2battery.py --selftest` → **PASS, 148 checks** · `python3 l2battery.py --check-cells` → **matches** · `bash gate/check.sh` → **no blocking defect** |

Nothing here changes what a cell is *registered* to claim: the `reps` numbers, the instruments, the
verdict rules and the pricing logic are untouched (D1 is fixed by **adding** a derived field, not by
rewriting a registered number — see below). Every fix is paired with checks that call the new code
with the exact shape the W11-D run produced, so a regression re-opens the defect itself rather than
some abstract contract.

## The five fixes, and the check that pins each one

### D1 — a registered `reps` described one unit; a full cell was scored as "12 vs 3"

`L2.2` registers `reps={"A":3}` and `depths=[4090,4096,4097,4100]`; the W11-C prose says
"4 depths × 3". A full run produces 12 observations, and `c1_for_cell` compared them against the
scalar 3 → `REPLICATE_COUNT` → `UNINTERPRETABLE` on a cell that had actually been run completely.

Fix (`registered_replicate_demand`): the registered text is parsed into an explicit **demand** —
`unit` (`arm` / `depth` / `group`) + `per_unit` + `required` — registered in `cells.json`, and
`c1_for_cell` counts against it. Only two prose forms are accepted; a cell whose prose is neither
raises `AmbiguousReplicateRegistration` (fails loudly rather than scoring an invented contract),
which is why every cell in the table now carries its own `replicate_demand` row.

```
L2.2  {"unit": "depth", "per_unit": 3, "required": 12, "units": [4090, 4096, 4097, 4100]}
L2.7  {"unit": "group", "per_unit": 2, "required": 6,  "groups": ["code", "prose", "tool_call"]}
L2.1  {"unit": "arm",   "per_unit": 3, "required": 3,  "arms": ["A", "B"]}
```

| check | what it proves |
|---|---|
| `D1 the run W11-D could not score (4 depths × 3 reps = 12 observations) scores now` | the same 12 rows that produced the error now yield `observed 12 / registered_required 12`, `observed_per_unit {4090:3, 4096:3, 4097:3, 4100:3}` and no `REPLICATE_COUNT` anywhere in the result |
| `D1 a cell that registers the sum (12) is still read as 12, not compared against 3` | a hand-built cell with `reps={"A":12}` keeps the arm-level reading (`registered_unit "arm"`) — the new field adds, it does not reinterpret |
| `D1 a partial cell still fails closed and names the depths that are short` | 3 of 12 rows → `UNINTERPRETABLE`, and the reason enumerates every unmet cell (`"4096": 0, "4097": 0, "4100": 0`) instead of a single ambiguous integer |
| `D1 L2.7#code (one corpus of the registered three) is judged against 2 per arm, not 6` | the R4 axis (cell × group) is scored per group; the same rows on the unscoped cell name `prose:0, tool_call:0` as missing |
| `D1 a cell that registers one number per arm (L2.1: 3) is judged exactly as before` / `D1 3 registered / 2 observed on one arm is still UNINTERPRETABLE for that arm` | the pre-existing behaviour is preserved on cells that were never affected |

Why the checks read `arms[arm]["reason"]` through a `c1_said()` helper: the rule's wording lives
*inside* each arm's record. A check that only read the top level would miss a `REPLICATE_COUNT`
exactly the way the harness first missed a registered hash.

### D2 — `route_for` keyed on prose, so Port A had no endpoint and Gem had a parenthetical

`route_for(package, "text")` returned `None` for the arm-A packages because it read
`PACKAGES[...]["shape"]` prose instead of the `layout` field, and the gem registration is the string
`"/v1/chat/completions (gem)"`, which had been pasted into URLs. `ROUTES[("modular-r9700","text")]`
did exist. The W11-D report's line — "serve-recipe and executor disagree about Port A's endpoint" —
was a harness bug, not a deployment one.

Fix: `normalize_route()` accepts only registered paths (it strips the ` (gem)` form and refuses
`"Entry not found"` / `"N/A"` with `None`), `layout_for()` reads the `layout` field, and `route_for()`
returns only an endpoint or `None`. Every registration in the table was reviewed against that rule:

| package | layout | text | sequence |
|---|---|---|---|
| `d_a_reference` | single-module-directives-only | `/v1/chat/completions` | `/v1/chat/completions` |
| `inkling_f16_gem` | single-file-gem | `/v1/chat/completions` | `/v1/chat/completions` |
| `inkling_f16_seq` | single-file-gem | `/v1/chat/completions` | `/v1/chat/completions` (registered `"/v1/chat/completions (gem)"`) |
| `inkling_fp8kv` | deployed-gem | `/v1/chat/completions` | `/v1/chat/completions` |
| `inkling_fp8kv_seq` | deployed-gem | `/v1/chat/completions` | `/v1/chat/completions` |
| `inkling_gem12` | multi-gpu-gem | `/v1/completions` | `/v1/completions` |
| `porta_f16_ref9700` | modular-r9700 | `/v1/chat/completions` | `None` |
| `porta_fp8_impl` | modular-r9700 | `/v1/chat/completions` | `None` |

| check | what it proves |
|---|---|
| `D2 every route any package resolves is one of the two registered paths (no space, no parenthetical)` | quantified over all 8 packages × 2 kinds, not just the two that were broken |
| `D2 both Port A packages (and the reference package) resolve the endpoint they register` | the three `ARM_PACKAGE` targets, read through `ARM_PACKAGE` so renaming a package cannot silently break the check |
| `D2 the layout comes from the package's `layout` field, not from the shape prose` | `layout_for` on the two Port A packages, plus `layout_for("no_such_package") is None` |
| `D2 the gem route "/v1/chat/completions (gem)" became an endpoint, not a doc string` | the registration still reads `(gem)` (the doc string is unchanged), the resolved route is the path |
| `D2 a route that is not a path is refused (None), never sent as a URL` / `D2 a package that registers no sequence route gets None instead of an invented one` | fail-closed on both axes |

### D3 — `--execute` emitted zero requests and still reported stored observations

`with_groups` returned `files: []` unless a lane had hand-supplied a prompt file, and `run_cell`
returned `observed_results: N` read from whatever was already in `records/`. Fix:
`generate_prompt_files()` cuts each registered corpus to each registered depth (live tokenizer when
one resolves, recorded byte estimate otherwise, `token_count_basis` naming which), writes
`prompts/depth-<d>-<gid>.txt`, and pins every sha in a per-directory registry
(`records/prompts.json`, overridable for tests); `resolve_prompts()` and `prompt_files_to_send()`
read only that registry, so a record's claim is "the bytes that were sent", not a filename;
`execute_without_prompts()` refuses with `EXECUTE_NO_PROMPT_FILES` (naming the set status) when the
cell wants to execute and there is nothing to send. The W11-C `bodies[sha] = body` overwrite —
the single dict that made 3 replicates into 1 — is gone; `rep` values now survive independently.

Verified on `L2.2`, whose prompt set was previously empty (the cell W11-D could not run):

```
generate_prompt_files → written 4, existing 0, skipped 8 (each skip names a reason)
resolve_prompts(generate=False) → the 4 files, each sha equal to the registry entry
generate again           → written 0, existing 4            (byte-identical: same registry)
run_cell(--execute, empty dir, generate=False) → BLOCKED / EXECUTE_NO_PROMPT_FILES,
                                                 observed_results 0
```

All of it runs in a temp directory with `persist_registry=False`, so the selftest does not move the
real `records/prompts.json`; `load_prompt_registry` also refuses (by sha) a registry generated from
different files, so the "verified" claim cannot be handed to a rewritten registry.

### D4 — `chat_response` hardcoded `temperature: 0` and `seed: 7`

`--seed` and `--temperature` exist and thread to both routes (`request_payload()`), defaulting to the
values W11-C hardcoded (7 / 0.0) so the flag changes nothing unless asked. `parse_seeds()` takes one
seed, a comma list or a space list and refuses junk, because `run_cell` previously refused *any* cell
whose `command` string contained `--seed` — and the W11-C table registered exactly one such cell,
`L2.7` ("arms A and B, **2 seeds**"), with no way to run it as registered.

| check | what it proves |
|---|---|
| `D4 --seed 7,11 on a 3-replicate cell sends 7, 11, 7 (not 7, 7, 7) at 0.7 °C` | a real `run_cell` through a stub transport on the 3-rep `plain_qa` set: the payloads carried seeds `[7, 11, 7]` and temperature `0.7`, and the record's `observed_results` equals the number of **distinct** requests sent (the old `bodies[sha]` collapse would have reported 1) |
| `D4 and every request went to the route the package registers (D2), one per replicate` | D3 and D2 in one execution: 3 requests, all to `/v1/chat/completions` |
| `D4 the payload names its sampling on both routes (the fields chat_response hardcoded)` | the exact payload JSON for `/v1/completions` and `/v1/chat/completions`, defaults and overrides |
| `D4 --seed parses one seed, a comma list and a space list, and refuses junk` | parser, including `--seed 2.5` and `--seed -3` refusing |

### D5 — `kl-depth2.py`'s `{d<position>: row}` npz was read as one array

The reference tool saves `np.savez_compressed(OUT, **{"d<k>": row …})`; the harness read
`z[list(z.keys())[0]]`, so a 48-position capture scored as a single position. `stack_position_logits()`
parses the keys (refusing a dict whose keys are not positions, and rows of differing widths) and
`load_logits()` uses it; `.npz` is added to `PROMPT_TEXT_SUFFIXES` so such a file can also be
registered as a prompt artifact, with the same sha discipline as any other artifact.

| check | what it proves |
|---|---|
| `D5 the kl-depth2 npz is stacked over every position, ordered by the position` | 4 keys → a 4×3 matrix, ascending by position (the old read returned one row) |
| `D5 the dict shape bridges too (stack_position_logits, keys in any order)` | ordering comes from the parsed position, not the key order |
| `D5 rows of different widths are not one matrix: the capture yields nothing` | a ragged capture is refused, not silently truncated |
| `D5 a `logits` array or a single-array capture still load as they always did` | the pre-existing shapes are unchanged |
| `D5 a json capture loads through the same reader (no format-specific special case)` | `logits.json` → 2×2, and `kl_pair()` scores it against the npz |

## Files changed

| file | change |
|---|---|
| `w8c-l2-harness/l2battery.py` | D1 `registered_replicate_demand` + `AmbiguousReplicateRegistration`; D2 `normalize_route` / `layout_for` / `route_for`; D3 `generate_prompt_files`, `prompt_file_record`, `prompt_files_to_send`, `group_prompt_set` (pure), `resolve_prompts`, `execute_without_prompts`, `load_pinned_prompt_shas`, `render_prompt_file`, `prompt_record_to_file`; D4 `parse_seeds`, `request_payload`, `chat_response`, `main` flags; D5 `stack_position_logits`, `load_logits`; `run_cell` rewired; selftest 118 → **148 checks** |
| `w8c-l2-harness/cells.json` | regenerated (`--write-cells`): every cell now carries its `replicate_demand`; `l2battery_sha_after` and the two amendment hashes re-pinned |
| `w10b-l2-fixes/L2-PREREG-AMENDMENT-A2A6.md`, `w11c-l2-budget/L2-PREREG-AMENDMENT-W11C.md` | header rows only (`l2battery_sha_after`), written by `--sync-amendment-header` / `--sync-w11c` — the mechanism that makes an unsynced edit fail instead of lying |
| `w12c-l2-defects/REPORT.md` | this report |

## Verification (commands, not adjectives)

```
$ python3 l2battery.py --selftest            → SELFTEST: PASS  (148 checks; 0 FAIL)
$ python3 l2battery.py --check-cells         → cells.json matches …/L2-PREREG-DRAFT.md (sha c680a5e09c5e…)
$ bash gate/check.sh                         → derive: registries and rendering match the records
                                               no blocking defect   (5 pre-existing REVIEW_REQUIRED
                                               human flags on m.dab / m3 blocks, unchanged by this lane)
$ git status → l2battery.py, cells.json, the two amendment headers, this report (nothing else)
```

148 = the 119 checks the file carried before this section + the 29 new ones listed above (both counts
are from the files themselves: the selftest's own `OK`/`FAIL` lines, and the `ck(` calls in the new
section). The new
checks are not tautologies: each one calls the code that fixes a defect with the exact artefact the
W11-D run produced (the 12-row L2.2 result set, the `"/v1/chat/completions (gem)"` string, the empty
`files: []` prompt set, the `"d<k>": row` npz), so deleting a fix re-opens the defect it names.

## Not done in this lane, and why

- **P1 (`kind:"sequence"` control program for the modular R9700 package)** — package work, not
  harness work; until it exists the KL half of `L2.2`–`L2.6` has no sequence endpoint to capture from
  and those cells stay `IMPOSSIBLE_MISSING_INSTRUMENT`. The harness now says so with the route
  resolved instead of returning `None`.
- **`corpora/tool_call.json` at 1,099 tokens vs `L2.2`–`L2.6` depths ≥ 4,090** — a data decision
  (supply more text or lower the registered depth), deliberately left as a registered
  `UNANSWERABLE_DEPTH_GROUP` skip with a named reason rather than silently worked around.
- **The `--execute` prompt-set policy for a cell with multiple corpora but no group scoping**
  (`L2.7`'s and `L2.8`'s three corpora vs `L2.1`'s one) stays registered as `ambiguous`, and
  `run_cell` says so; `--group` remains the only unambiguous execution path.

## Friction

- **The committed W11-C file could not be re-run outside the campaign tree to reproduce its 118-check
  baseline**: it resolves `DRAFT` and its derivation-record paths from `__file__`/absolute checkout
  paths (`FileNotFoundError: '/w7c-porta-l12b/L2-PREREG-DRAFT.md'`, then
  `…/ablation/bundle/…` mismatches), so a copy in a temp tree crashes before any check runs. This
  lane's version resolves them from the repo layout, so the checks work from anywhere — worth keeping
  if the two files are ever merged back.
- **The `reps` field was a string that meant three different things** (per arm, per depth, per group)
  depending on a sentence's phrasing. Fixing it needed a *derived* field because the registered scalar
  is quoted by other tools; a schema version that encoded the unit would have avoided this class
  entirely. Worth considering before the next registration wave.
- **`--check-cells` cannot be run from an arbitrary directory in the committed W11-C file** (it
  derived `DRAFT` from `__file__` and crashed with `FileNotFoundError` when the script was copied
  elsewhere). This lane's version resolves the paths from the repo layout, so the check works from
  anywhere — worth keeping if the two files are ever merged back.
- **`--write-cells` regenerates from every amendment in the tree**, so on this shared NFS checkout
  it picked up the `w10b` amendment's current bytes even though its new hash had not been committed
  yet. Fine, but it means one lane's `cells.json` commit can carry another lane's hash; a per-lane
  output path (or a lock) would make that visible instead of incidental.
- **No place to register a lane report**: `gate.json` lists one rendering (`docs/BENCH-RECORD-20261206.md`)
  and `gate/receipts.json` lists only the `apu-*` campaign records, so `w11d-l2-route/REPORT.md` and
  this report exist as plain files with no registration. The task asked for a source registration
  (kind `report`); the schema and template files it named
  (`gate/templates/REPORT.md.md`, `gate/schemas/source-kind.md`) are not in this checkout, so the
  report carries its own `## Verification` section instead of a gate entry.
