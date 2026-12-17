# W28-A master-architect fresh review (2026-12-17, post waves 25-27) — summary

Verdicts:
A. Determinism: CLOSE as characterized host-scheduling limitation after one cheap confirmatory arm.
   Mechanism chain: packer pure function; variance in row table (arrival order + overtake cursor);
   boundary = prefill_capacity confirmed (4096/8192); ordered submission pins truncation to last arrival
   with bit-identical numerics to control's truncated family. Closure evidence: W27-B receipts + overtakes-0 arm
   + boundary document with mechanism chain and pinned artifacts. Do not pursue fair-share or SDK-side fixes
   locally: SDK binary not rebuildable, host checkout stale Nov-22; that is a maintainer spec.
   WaveTheorem impact: none on proofs; one scope sentence required: end-to-end determinism holds given a fixed
   epoch plan (row table + cursor + caps); concurrent admission order under epoch-budget overrun is outside the
   proven boundary and is a host-scheduler property, not a kernel property.
B. One card experiment remains (admission_overtakes 0 arm; concurrent stays nondet predicted); read-only /logz
   ADMIT check first (W27-A/W27-C contradicted each other). Not worth card time: B3 third-family mechanism,
   4x1026 anomaly (offline packprobe), rows-8.
C. Performance/correctness: closed; do not reopen. fp8 L2 closure stands; stop reasons written; O3 ee46b315 and
   W26-D fact fix ride the next mandatory deploy. Do not: prefill_capacity 8192 as production change; M2
   reference-rule adoption; local packing.c/host patch; deploy W25-C ABI patch (readback refuted); gdb; more
   c4_steady reps; draft>0 relitigation.
D. Wrap-up: public statement (fixed epoch plan -> bit-deterministic incl fresh restarts, logit-level max|d|=0;
   concurrent multi-session prefill whose token sum exceeds prefill_capacity -> host admission order selects
   truncated span; continuation epoch numerics differ -> T=0 text fanout; host-scheduler property).
   Maintainer handoff spec: (1) wire dead LOOM_SERVICE_TEXT_SPAN/epoch telemetry + confirm ADMIT emission;
   (2) canonical packing next_row=0 (~3 lines packing.c:50-57); (3) FIFO row assignment independent of overtake
   history; (4) optional batch-submit protocol; (5) W27-C patcher PINS path-keying weakness;
   (6) --print-effective-config.
Sequenced plan: docs doc DETERMINISM-BOUNDARY; read-only /logz probe; one card window; offline packprobe;
close ledger; O3 + fact-fix passengers.
