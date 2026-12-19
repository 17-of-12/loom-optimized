# Roadmap

> Superseded for active optimization planning by `/home/user/projects/loom-optimized/TODO_CAMPAIGN.md`.
> Historical direction record only.

Short, and limited to things this project can actually finish. Nothing here is a commitment to
maintain an inference engine.

## Next

**Independent program reconstruction.** The transformation chain is hash-pinned at every step but
cannot run from a fresh clone, because the base program and body sources are derived artifacts this
snapshot does not redistribute (`NOTICE.md` §3). Closing this needs either a redistributable base or
a documented procedure for obtaining one and verifying it by hash. Until then `tools/reproduce_program.sh`
refuses with an exit code of 3 and the expected hash, which is the honest state.

**Baseline-to-current under identical sampling.** The 33.6% figure is temperature 0; the deployment
figures are temperature 1.0. A same-regime comparison would let a cumulative number be claimed at
all. This needs the card, so it is a scheduled window, not a patch.

**Producer-to-combine correctness coverage.** The attention split/combine interface is the one place
the qualification ladder is thinnest: the stages are checked, the seam between them less so.

## Next, if hardware allows

**RDNA4 coverage beyond one card.** Everything here is gfx1201 on a single R9700. Other RDNA4 parts,
and RDNA3, are untested. What transfers is the method — the floor analysis, the pre-registered rules,
the refusal paths — not the numbers.

**Strix Halo (gfx1151) research arm.** Scoped in `docs/STRIX-HALO.md`. The APU trades bandwidth for
capacity: roughly four times the memory for a bit under half the bandwidth, so the question is how much
resident context it can hold before the floor makes the answer useless. Loom already compiles for
gfx1151 (verified), the program already carries 39 `@rdna3` twins that have never been measured, and the
emulator has no gfx1151 config — that config is the arm's first prerequisite.

## Deliberately not on the roadmap

- A `loom-serve` fork. Every change here is program-level or kernel-level; forking becomes a question
  for a different model, not for this release.
- Chasing sub-1% kernel deltas. The last three deployments are health-maintaining, not
  performance-proving, and the measurement resolution does not support the claim.
- Beating another engine's headline number. The interesting quantity is distance from the floor.
