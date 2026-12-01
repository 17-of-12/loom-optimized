KVINT8 APU RUN — raw evidence, 2026-11-30 (Strix Halo, 192.168.4.14, loom-serve 0.3.0)

Run 1 (int8 package, rows=4): pid 414715
  config      ~/pc-int8-p4096-c8.json (rows 4, context 147456, prefill 4096, max_tokens 2048, prefix_cache 8)
  package     ~/models/Inkling-int8kv (llm 37dd1ea0…, storage 5ac46be5…)
  serve log   ~/pc-int8-p4096.log -> copied as int8-serve-log-1.txt
  status      /v1/status -> int8-status-1.json
    registration "failed", error code 15 (DATA_LOSS), preparation 7.28 s
    compilation: 1587 kernels, 2858 reused, 0 notes/warnings/errors
    parameters.primary.phase "failed"
    pool: limit 30064771072, committed 19528679424, peak 19733762048, released 17559461888 (cleanup)
  dmesg       first fault page 0x000075cc2b202000 -> int8-dmesg-1.txt

Run 2 (int8 rows=4, repeat): pid 416248, fault page 0x00007314e5800000 (beyond last mapped region of that process)
Run 3 (int8 rows=3, arena 7.17 GiB): pid 418099, fault page 0x00007e0c3a601000 — same failure, arena SMALLER than working fp8 arena
Run 4 (int8 rows=4 under strace): pid 418707, fault page 0x00007c5f45a01000 — see strace-reservations.txt
Run 5 (int8 package, wrong storage src attempt): pid 420341, fault page 0x0000770b59e02000 (storage swap failed; identical package as run 1)
Run 6 DIAG (int8 llm 37dd1ea0 + fp8 storage 5133094f/1024): pid 420625, fault page 0x00007e288c800000
Run 7 DIAG (fp8 llm 113c95b7 + int8 storage 5ac46be5/1088): pid 421499, fault page 0x000074889d001000

fp8 controls (same host, same day): pid 416026 (fp8-control), pid 417008 (fp8-maps) — registered, ping OK;
  maps of 417008 in maps-fp8-healthy.txt; status in fp8-status-healthy.json
f16 control: Inkling-f16kv (storage.loom:54 %kv_position_bytes = 2048) loaded and ran earlier the same day
  (9.22 tok/s at 127K deep run) — pre-existing result, not re-run here.

Fault signature (all 7 int8 loads, dmesg, GCVM_L2_PROTECTION_FAULT_STATUS 0x00841051):
  Faulty UTCL2 client ID: TCP (0x8)  |  MORE_FAULTS: 0x1  |  WALKER_ERROR: 0x0
  PERMISSION_FAULTS: 0x5  (page IS mapped; access not permitted)
  MAPPING_ERROR: 0x0      (not a missing-page-table entry)
  RW: 0x1                 (write)
  => GPU write to a pool page that is present in the GPU page table but not writable:
     the host elastic-pool commit lagged the GPU writer. Not a bounds fault.

Combination matrix (registration outcome):
  llm.loom          storage.loom              result
  fp8 113c95b7 (1024)  fp8  5133094f (1024)    LOAD OK  (control, 2 runs)
  int8 37dd1ea0 (1088)  int8 5ac46be5 (1088)   FAIL     (runs 1-5, rows 3 and 4)
  int8 37dd1ea0 (1088)  fp8  5133094f (1024)   FAIL     (run 6: int8 llm alone suffices)
  fp8 113c95b7 (1024)  int8 5ac46be5 (1088)    FAIL     (run 7: 1088 storage alone suffices)

Restore (final state): pid 422290, ~/pc-p4096-c8.json on ~/models/Inkling-2-Mini-fp8kv
  /v1/models registration "ready"; completion "hello" (finish_reason stop) — restore-proof.txt
Int8 package left on disk (verified shas in package-shas.txt).

Host-side artifacts (full copies, not in repo):
  /tmp/int8-strace.log        9391 lines, 686 KB — strace -f mmap/mprotect/munmap of run 4
  /tmp/int8-strace-serve.log  serve stdout under strace
  /tmp/fp8-status.json        /v1/status of healthy fp8 (also copied to fp8-status-healthy.json)
