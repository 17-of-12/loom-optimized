# Publishing policy

This project exists to be read and re-run. It is not a product and nothing here is for sale, so the
default is **publish**, and the burden is on anyone who wants to withhold something.

## The rule

Publish by default. Withhold a file only if it falls into one of four cases, and name the case:

1. **Third-party rights.** We cannot re-license what we do not own: model weights, the `hrx_loom` SDK,
   the upstream generator, the emulator.
2. **Other people's private material.** Session transcripts are a person's working conversation; the
   card host runs a co-tenant's model whose configuration is not ours to publish.
3. **Bulk regenerable data.** Fixtures and per-case dumps where the generator is published and the
   bytes are reproducible by anyone who wants them.
4. **Live harm.** Nothing in this repository qualifies. A working exploit against a host still running
   vulnerable software would, and that is a third-party case again.

**"This is our edge" is not a case.** There is no edge to defend: the numbers, the failures and the
corrections are all already public, and a reader who cannot rerun the harness cannot check any of them.
Every use of category 3 is a judgement about repository quality, not about rights, and it is open to
argument in an issue.

## Checklist for a release

1. `sha256sum -c SHA256SUMS` from a **fresh clone**, not from the working tree.
2. Every file in `SHA256SUMS` is tracked by git — a manifest generated from the filesystem will
   happily cover an untracked file, and a `.gitignore` will hide a program you thought you shipped.
3. Redaction pass, then re-run the thing the redaction could have broken (the chain, the gate
   self-tests). Redacting program bytes breaks replay silently.
4. `docs/NOT-PUBLISHED.md` updated, with the category and the reason for each omission.
5. CI green, and the release asset downloaded and verified from the public URL.
6. If a patcher was edited after the artifacts it reproduces, the historical revision goes in
   `tools/c2/pinned/` with its own hash assertion. A warning in a document is not a pin.

## What we would like back

Independent reproductions, contradicting measurements, and corrections. A measurement that challenges
these numbers is worth more than one that confirms them, and the READMEs say so in the contribution
section because it is true, not as a courtesy.
