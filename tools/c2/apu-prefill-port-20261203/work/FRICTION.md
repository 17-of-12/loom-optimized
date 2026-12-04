# FRICTION — apu-prefill-port-20261203

Friction hit while building the arms and what was done about it.  (The task's own
friction from the earlier session — `patch_arm_d.py` lacking `--target`/`--adapt` — is
resolved: the CLI is now `SRC DST [--ref] [--target rdna3|generic]
[--adapt all|none|csv of fp8,nofar,epi] [--expect-sha256] [--expect-ref-sha256]
[--dry-run]`, and every realisable/unrealisable combination is validated in
`check_combination()` rather than guessed.)

1. **The named tooling is not where the work is.** The task points at
   `tools/c2/apu-spanl1-lds-20261203/compile_all_compare.sh` and the
   `apu-spanl1-wide-20261203` twin, but those take *two* programs and emit one combined
   ELF plus `all-compare.txt`; single-kernel compiles (`--root=@kernel`) come from
   `../apu-prefill-gemm-20261203/work/compile.sh`, and the report→row extraction from
   that dir's `extract.py`. `work/compile.sh` now wraps both so a future arm in this
   directory does not have to rediscover which script does what.

2. **`all-compare.txt` is a single file per output directory.** Running the comparator
   for the second arm overwrote the first arm's output. Both runs are captured in
   `work/compile-all.log` before the overwrite, and the pair outputs should be written to
   `<out>/all-compare-<tag>.txt` by the tool itself.

3. **The reference body cannot be dropped in verbatim.** Its ts2 signature declares
   `%far_m/%far_l/%far_end`, our driver launches ts2 with 15 arguments, so a body that
   keeps the far path fails with
   `error [STRUCTURE/013]: 'argument' has 15 values but 'kernel ABI argument' has 18`
   (measured on `r_plain.llm`, quoted in `work/compile-all.log` §4). The patcher used to
   generate that file happily; it now refuses `--adapt` sets that keep the far path
   unless the source really declares those buffers.

4. **`--target` was doing two jobs at once** (declaration *and* which KV text to emit)
   in the first revision, so `--target generic` silently produced the fp8-arena variant.
   Declaration and adaptations are now orthogonal: `--target` picks the `kernel.def`
   line, `--adapt` picks the gates, and the combination matrix is documented and
   enforced.

5. **Arm E is a no-op, and proving that needed two independent measurements.** The
   single-kernel compile gives a byte-identical `.hsaco` (`c0c8df71…`), and the
   whole-program compare gives `IDENTICAL` across the program. One artifact per arm is
   fine; the second one is what rules out a `--root` resolution quirk.

6. **`patch_arm_e.py` patched all four flash2 kernels at once**, which is the right
   default (that is what `e_generic.llm` and the program-level result are) but left no
   way to build `e_ts2.llm` alone. Added `--kernel CSV` (validated against
   `known.json`) and `--target generic|rdna4`; the four per-kernel files now exist and
   their ts2 build matches `e_generic.llm` byte for byte.

7. **`irops.py` only understood `kernel.def export("X")`** and could not find
   `kernel.def target(@rdna3) export("X")`. It now parses both forms and records the
   target in the census header (`work/IR-census.txt`).

8. **A3 turned out to be a no-op, and the tool caught it rather than a human.** The
   upstream report describes the reference as storing unconditionally, so the builder
   implements A3 as "wrap the 8 stores in `scf.if %mine { … }`". On the real donor body the
   guard is already there, so the run reports no A3 edit — correct, but only visible
   because every invocation prints its line-level edit map. Reviewing a patch to a 5.8 MB
   program without that map means diffing 5.8 MB; both builders now print the map and
   support `--dry-run`, and `work/PATCH-log.txt` is that log for all builds.

9. **Report.json artifacts are 45 MB for eight compiles.** They are stored gzipped
   (`work/*.report.json.gz`, matching `../apu-prefill-gemm-20261203/work/`), with the
   pre-gzip hashes recorded in `work/compile-all.log`; `extract.py` needs `zcat` on them
   now.
