# Engine-probe run records (2026-11-27)

Raw JSON produced on [gpu-host] by the probes in the parent directory, copied back
verbatim so a reviewer does not need the host. Each record contains the
per-request numbers, telemetry samples, and the analyzer's verdict; the verdict
is re-derivable without trusting the stored copy:

```
python3 ../probe_prefix_reuse.py --analyze probe1-run1.json
python3 ../probe_prefill_fairness.py --analyze probe2-run2.json
python3 ../preflight_kv.py --selftest        # plus the command in ../README.md
```

| file | sha256 | what |
|---|---|---|
| `probe1-run1.json` | `f09a9261…` | prefix reuse, salt `ee1e48fcd75c`, `SHARED` |
| `probe2-run1.json` | `6e4fc54a…` | fairness pilot, salt in the file; control VOID, window valid |
| `probe2-run2.json` | `03f34a0c…` | fairness clean run, salt `833652760aa9`, `INTERLEAVED_MINIMUM` |
| `preflight-run1.json` | `f645bb2d…` | live `--live` + `--storage-loom` run, `UNDER_RESERVED`, exit 2 |

[gpu-host] copies remain at `[home]c2/engine-probes/`. The deployed
program was `472c4e015ad0d6ef…` before and after every card run (verified by
the scripts in run 2 onward, and externally for probe 1).
