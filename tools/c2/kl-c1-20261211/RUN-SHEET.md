# KL C1 arms — run sheet (2026-12-11)

Execute **only after the C1 lane clears its window** and the C1 verdict is in (the capture
question is "did C1 move the full-vocab distribution?"; if C1 is rejected at L1/L2-relbias,
these arms never run). Everything below is built and preflighted; nothing here has been
served. Budget: ~30–45 min per arm, 2400 s host-driver timeout per arm.

## Host and pins (all verified 2026-12-11, see records/preflight-20261211.json)

| pin | value |
|---|---|
| host | strix-play `192.168.6.143` (gfx1151 APU) |
| production unit | `loom-serve-apu`, :8402, deck `inkling-apu-pool64-d3-rebased.json`, `--memory_bytes=64gib` |
| unit file sha | `7f0f25a92c6322e24eea81bd6f770e9a8bd4e1ac1bdb7c0d9ab1c010106c4ff5` |
| drop-in dir | `/etc/systemd/system/loom-serve-apu.service.d` — **must be empty** (driver preconditions) |
| production llm.loom | `/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom` = `c8ab834b…` |
| corpus | `/tmp/kl-entropy.txt` = `030644e7…` (184,000 tokens; pinned path) |
| tokenizer | `/home/austinsr/models/Inkling-attnv2-pool64/tokenizer.json` = `440cd8cf…` |
| lane dir | `/home/austinsr/kl-c1-20261211/` (A-seq, B-seq, doc-A.json, doc-B.json, kl_arm_c1.sh `a0ba53c5…`, kl_depth2.py `4a12e557…`, venv/) |
| arm model ids | `klc1-kl-A-seq`, `klc1-kl-B-seq` (the deck doc names) |
| pool guard | `loom-pool-guard-apu` **stays running** — passive during the window (:8402 closed → it only logs `unreachable`; its only action is a restart on reachable :8402 + production model `registration: failed`) |

If any pin moved, re-verify and re-pin (driver refuses). If another lane holds the drop-in
dir, wait — one `loom-serve` per device, card windows are serialized.

## Window steps (per arm, A first then B — never in parallel)

```bash
# 0. corpus (re-stage if /tmp was cleared):
scp /home/user/projects/loom-optimized/tools/c2/kl-capture-corpus/kl-entropy.txt \
    austinsr@192.168.6.143:/tmp/kl-entropy.txt
ssh austinsr@192.168.6.143 'sha256sum /tmp/kl-entropy.txt'   # must be 030644e7…

# 1. arm A (host driver wraps in timeout 2400):
ssh austinsr@192.168.6.143 'timeout 2400 /home/austinsr/kl-c1-20261211/kl_arm_c1.sh A'
#    -> /home/austinsr/kl-c1-20261211/window/kl-A/kl-A.npz (360 rows, sha printed)
# 2. arm B:
ssh austinsr@192.168.6.143 'timeout 2400 /home/austinsr/kl-c1-20261211/kl_arm_c1.sh B'
#    -> window/kl-B/kl-B.npz
# 3. analyzer (after both arms; reads both npz files):
ssh austinsr@192.168.6.143 'cd /home/austinsr/kl-c1-20261211 && \
  venv/bin/python3 /home/user/projects/inkling/tools/kl-stats.py \
    window/kl-A/kl-A.npz window/kl-B/kl-B.npz'
```

(Analyzer: `inkling:tools/kl-stats.py <npz-A> <npz-B>` — verified signature, takes exactly the
two npz files and prints full-vocab KL, truncation-rule KL, same-top-token %, RMS delta p.
Copy it to the bench first: `scp /home/user/projects/inkling/tools/kl-stats.py austinsr@192.168.6.143:/home/austinsr/kl-c1-20261211/kl_stats.py` and pin its sha in the record — not done in preflight because it needs both npz files.)

Each driver run does, in order: preconditions (all pins above) → writes
`10-klc1.conf` (arm drop-in, ExecStart on :8405 with the arm deck, memory stays 64gib) →
`daemon-reload` + `restart loom-serve-apu` → ready poll (96×10 s) → bounded capture probe
(30×20 s, first `data:` rows ≥ 1) → 184k corpus capture in 512-token appends (timeout 1800 s)
→ 360-row npz assertion → restore (drop-in removed, dir verified empty, unit sha verified,
`daemon-reload` + `restart`) → production re-verified on :8402 (active, /v1/models, real
completion with salted prompt).

## Failure handling

- **Driver refuses at preconditions** → nothing touched; fix the pin, re-run.
- **Probe or capture fails after deploy** → the arm drop-in is still installed and
  production is DOWN. Manual restore:
  ```bash
  sudo rm -f /etc/systemd/system/loom-serve-apu.service.d/10-klc1.conf
  sudo systemctl daemon-reload && sudo systemctl restart loom-serve-apu
  ```
  then re-verify :8402 (active, /v1/models, completion). Record the arm as FAILED (no partial
  npz is ever used).
- **timeout 2400 hits** (slow registration) → same manual restore; the next attempt starts
  clean. Registration of the capture package happens at startup (source programs); the first
  arm of the session may be slower than the window estimate.

## Judgement (run phase)

Arm A (production program + capture) vs arm B (C1 program + capture), same corpus, same
tokenization, 360 chunk-boundary positions each: full-vocab KL must sit in the established
band (Inkling fp8kv reference: mean 0.00304, top-1 99.72 % at 184K) and A-vs-B KL must be
at that noise floor — i.e., C1 does not move the distribution beyond the capture
instrument's own A-vs-A noise (no A-vs-A repeat is pre-registered; if the A-vs-B delta is
ambiguous, say so and do not promote on it).
