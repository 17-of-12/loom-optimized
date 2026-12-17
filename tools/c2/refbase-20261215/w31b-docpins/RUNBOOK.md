# W31-B — `check_doc_pins.py`: checking the hash tables in documents

**Lane:** W31-B (implement-halogen) · **Date:** 2026-12-17 · **Campaign:** `refbase-20261215`
**Files:** `check_doc_pins.py`, `corpus.txt`, `exclusions.txt` (this directory)
**Also in scope:** the annotation of `lean-kernel:docs/34-DEPLOYMENT-LEDGER.md` finding #1 and the
gate that now runs this script there.

---

## 1. What it does

Reads a document and verifies every sha256 **claim** it can parse — a (path, hash) pair the
document asserts — against the bytes on disk and, where a repository publishes one, its
`SHA256SUMS`. It exists because of the failure class W29-C documented in
`docs/DETERMINISM-BOUNDARY-20261217.md` §4: four of that document's §8 rows named a file whose
real hash was something else, and W30-A's corrections added a fifth pairing error. Those were
found by hand. This script finds them mechanically, and its selftest asserts the wording of each
diagnosis so that a check which cannot fail does not pass.

`tools/verify.py` (loom-optimized's publication gate) verifies **cards** — it walks `models/**`,
checks each card's `files` block and the `SHA256SUMS` schema. It never reads prose, so it cannot
see the class of defect this lane is about. The closest precedent is not verify.py but
`lean-kernel/scripts/deploy-ledger-check.py`: a campaign-local Python script that parses one
document format, publishes its output as evidence, and is wired into the gate that reads that
document. This script follows that pattern.

## 2. The formats it reads (and refuses to guess at)

A **claim** requires a path and a hash in one of five real shapes. Anything else is not a claim:
a 64-hex token that appears in prose with no adjacent path is counted as *unpaired* and reported,
never attributed to a file. An unpaired hash may be legitimately unpairable (a session id, a
prompt hash) — the earlier W22-B defect (a checksum recorded with no file) is reported separately
as `MISSING-PATH` only when the pair exists and the file does not.

| form | shape | notes |
|---|---|---|
| `table` | a markdown table whose header declares a hash column (`sha256`, `sha256sum`, `sha`, `hash`, `digest`) | the path comes from the other cells (the cell before the hash column wins); a table like `\| salt \| prompt bytes \|` yields nothing at all |
| `sumline` | `<64hex>  <path>` (md5sum/sha256sum style, two or one spaces) | inside a fenced block, the path is qualified by the block's origin (see below) |
| `inline` | `` `path` sha256 `hash` `` or `path sha256 hash`, spanning at most one line break | the connector (`sha256`/`hash`/`digest`) is optional for the backticked form, required for the bare form, so a 12-hex salt or a bare `HEAD` never becomes a claim |
| `anchor` | `file: 1.0.0` + `sha256: <hex>` (c2 manifest style) or `**Program:** \`x.loom\` sha256 \`<hex>\`` | also captures `variant=`/`file=`-keyed hashes, which W30-C's D3/D4 rows are |
| `not-a-file` | a table cell that says the hash is **not a file** (a text fingerprint) | skipped explicitly, with the reason printed, rather than silently |

Hashes shorter than 64 hex are claims only in the `prefix…` form (`f1caac39f93c…`) and are matched
by prefix; a bare 12-hex token (a salt, a `sha256_16` column, a `$0$` password prefix) is never a
file claim.

**Path resolution is deliberately unsound-free.** `inkling:…` / `lean-kernel:…` /
`loom-optimized:…` resolve in that repository; `casper:/opt/loom/x` and known remote absolute
prefixes (`/opt/loom`, `/home/austinsr`, `/srv/models`, `local:…`) are skipped and named; a path
inside an `ssh` read-back block takes the block's host and `cd` as its origin; a relative path
resolves against the document's own directory, then its repository (exact path first, then
`<dir>/<name>` suffix matches); and **a bare filename is only ever resolved inside the document's
own repository**. Each rule exists because a weaker version produced a wrong answer — see
`exclusions.txt` and W30-C D3, where the same filename in a different repository was accepted as
evidence about a different file.

## 3. Statuses

`PASS` · `FAIL` · `MISSING-PATH` (no such file, but the hash is the hash of a file that does exist
— the W22-B class) · `SKIP` (a path on another host, or an absolute path this machine does not
have) · `SKIP-NOT-A-FILE` · `SKIP-UNKNOWN-ROOT` (a root prefix like `local:` that is not this
tree's to answer for) · `SKIP-UNREACHABLE` (a system path such as `/etc/…` that no repository
manifest can publish). Exit code 0 requires zero `FAIL` and zero missing corpus documents; 2 means
nothing was checked (the vacuous-pass guard).

## 4. Choosing the corpus (W31-B's scope decision)

`corpus.txt` records the command that produced it (first line, `#@`) and `--emit-corpus` prints
it. W31-B's corpus is the **closure set named by W29-C friction and W30-B row 408** — the
documents this lane was asked to close out — plus every top-level `docs/*.md`, plus the tool's own
`RUNBOOK.md`, plus the ledger `lean-kernel:docs/34-DEPLOYMENT-LEDGER.md`:

* `docs/DETERMINISM-BOUNDARY-20261217.md`, `docs/TOOLING.md`, `docs/README.md`
* `tools/c2/refbase-20261215/w29-maintainer-spec/SPEC.md`, `w29c-verify/REPORT.md`
* `tools/c2/refbase-20261215/w30c-closeout/CLOSEOUT-20261217.md`, `w30a-corrections/REPORT.md`
* `tools/c2/refbase-20261215/w25c-abi-v1-surface/{REPORT.md,sources/PINS.md}`,
  `w28a-sr-bundle/REPORT.md`, `w28b-admit-logz/REPORT.md`, `w28c-fair-share/REPORT.md`,
  `w26a-armd/REPORT.md`, `w27a-packing-order/REPORT.md`, `w27b-ordered-submit/REPORT.md`,
  `w22a-exact-bisect/REPORT.md`
* every `docs/*.md` (so a card or a matrix that gains a table is checked without a new decision)
* `tools/c2/refbase-20261215/w31b-docpins/RUNBOOK.md`, `lean-kernel:docs/34-DEPLOYMENT-LEDGER.md`

**Why not every document in every repository.** The task set this lane is not "audit 3,400
historical reports"; it is the closure of the DETERMINISM-BOUNDARY table. Running over the whole
tree produces ~116 failures and ~386 unpaired hashes, dominated by two legitimate artefacts of
history: reports that quote hashes **as of a commit whose files later moved** (`tmp/` artifacts
regenerated the same day) and content hashes embedded in prose (the sha of a card, a session, a
prompt). W31-B does not silently absorb those: each one enters the corpus either as a passing
claim, or as an `exclusions.txt` entry **with a written reason**, or it stays out of the corpus and
the reason is recorded here. Expanding the corpus is a later decision with the whole set of
failures in front of it, not a side effect of this lane.

## 5. exclusions.txt — an argument on paper

`exclusions.txt` holds `path` (whole document) or `path:line` entries, each tab-separated from its
reason. Excluded claims are **printed on every run** and included in `--json`, and an entry whose
subject no longer has a claim is reported as stale. A whole-document entry is appropriate only when
the *whole* document cannot be checked from here or its hashes were all recorded against a state
that no longer exists; W31-B's entries do not hide any failure in the closure set — the remaining
ones were fixed at source (see §6).

## 6. What W31-B fixed at source (verified before editing)

`docs/DETERMINISM-BOUNDARY-20261217.md` carried three bad claims, each confirmed with
`sha256sum` + `SHA256SUMS` + `git log` before editing, and each corrected in place with the
W30-A house form (original value kept, correction dated and attributed), plus a §4 row:

| claim | reality |
|---|---|
| §1 item 5 / §8 row 188 `w28b-admit-logz/records/w5/w28b-admit-map.md` = `0901726d8e54…` | the `.md` is `a291997d3166…` (`SHA256SUMS` 14837); `f764639` regenerated it the same day, and the value quoted belonged to the earlier generation |
| §8 row 188 "correlator map sha256_16 `b0ed3ef33b0943f0`" | `b0ed3ef33b0943f0` is the hash prefix of the **`.json`** (`558ce2b3f02a1916…` per SHA256SUMS 14836 — itself the W30-A pairing error D3), not of the `.md` |
| §1 item 6 "The live deck `deploy-inkling-4x192k-agent.json` sha256 `7581042bd1cf…`" | `7581042bd1cf…` is `w18b-det-ablation-stage/decks/deckA-draft0-7581042b.json` (and its byte-copy `w18a-deck-deploy/evidence/prod-deck.draft0.json`, SHA256SUMS 12940/12935); `inkling:deploy/deploy-inkling-4x192k-agent.json` is a **different** deck (`56b20a1a755a…`). §8 row 181 already named the right path — the two sections now agree |

## 7. The ledger annotation (`lean-kernel:docs/34-DEPLOYMENT-LEDGER.md`)

W30-C's discrepancies 1–2 against that file were two values printed as current but standing for a
superseded state, and both are now annotated in place (per `gate/README.md` a published value is
never silently rewritten — the annotation is dated and attributed, the original text stays):

* the `Correction 2026-12-13 … Verified 2026-12-13: ExecMainPID=2024147` paragraph now carries
  **"Checked again 2026-12-17 by lane W31-B (`ssh austinsr@192.168.4.15 systemctl show
  loom-serve-gfx12`): `ExecMainPID=2845150`, `ActiveEnterTimestamp=2026-12-17 01:04:35 EST` —
  `ExecMainPID` is not a ledger value, it changes on every restart"**;
* the 2026-12-02 snapshot table's row *"`10-variant.conf` (the only drop-in), sha
  `1f25787d9b2265…`"* gains a pointer: the service now has **two** drop-ins — `10-variant.conf`
  `7c5804bf71b4…` and `20-stop-timeout.conf` `4aa498974491…` (both re-read from casper the same
  day, and the numbers W30-C's closeout §1.2 records) — and the anchor's `sha=` field is the
  *model's* hash, not the drop-in's;
* the row-18 note quoted `PREREGISTRATION.md sha 23756d5ab82b…`, a bare filename whose file
  actually lives at `loom-optimized:tools/c2/apu-d7-width-20261208/PREREGISTRATION.md`
  (`1464338803b7…`, SHA256SUMS 1897) while the checker resolved the bare name to a **different**
  window's `tmp/l5-20261210/PREREGISTRATION.md` — the same `.md`/`.json`-style pairing confusion as
  D3. The row now names the full path and reads "was `23756d5ab82b…`, corrected 2026-12-17 by lane
  W31-B".

The annotation and the gate wiring are committed in lean-kernel (`docs/34-DEPLOYMENT-LEDGER.md`,
`scripts/cpu-only-check.sh`); this directory holds the tool that produced the findings.

## 8. Gate wiring

* **loom-optimized** — not wired into `gate/check.sh` (that gate runs `tools/verify.py` and
  `tools/lint_card.py` for cards). The campaign-script precedent is what applies: this script lives
  in the campaign directory, is invoked explicitly, and lands a report beside the campaign.
* **lean-kernel** — wired into `scripts/cpu-only-check.sh`, the gate that reads the ledger this
  tool checks. The call records `check_doc_pins.result` in
  `evidence/cpu-only-check-last-run.json` and the script prints a per-check table, so the result
  survives the session and the finding cannot be re-litigated from memory.

## 9. Operating it

```
cd tools/c2/refbase-20261215/w31b-docpins
python3 check_doc_pins.py --selftest          # controls; exit 0 only if every one passes
python3 check_doc_pins.py --all               # the corpus
python3 check_doc_pins.py --all --quiet       # failures + summary only
python3 check_doc_pins.py --doc ../../docs/DETERMINISM-BOUNDARY-20261217.md
python3 check_doc_pins.py --all --json | ...  # machine-readable
python3 check_doc_pins.py --emit-corpus       # the command that rebuilds corpus.txt
python3 check_doc_pins.py --all --deep-hash   # hash whole trees to answer "whose hash is this"
```

Adding a document: append its path to `corpus.txt` (relative, absolute, or `repo:`-qualified). If
it cannot be checked from this machine, add an `exclusions.txt` entry with a reason instead — an
unexplained gap is the defect this tool exists to remove.

## 10. Friction

* **Unclear direction:** the task named "docs/34 annotation (#1)" without saying whether the
  correction belongs in lean-kernel's ledger row or in loom-optimized's §4 table. Both documents
  have their own correction conventions and both applied here (§6, §7); the ambiguity was worth a
  line in the task.
* **Surprising default:** `tools/make-manifest.sh` publishes `local:` and `file://` paths only and
  silently drops an absolute path outside its root, so hashes of `/etc/systemd/…`-style paths can
  never be in a manifest; the first version of this tool called them failures. Fixed via
  `SKIP-UNREACHABLE`.
* **Missing tooling:** there was no way to check prose hashes at all before this script (the
  finding in W30-C was hand-found); `verify.py` covers cards only. This script is the first.
