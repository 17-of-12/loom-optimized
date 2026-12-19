# Package layout — what an arm is, byte for byte

A window arm is a **package directory** plus a **deck**. The deck names the package's `model.json`;
`model.json` declares `programs: "source"`, so the service reads the program files from
`<package>/program/`. Nothing else in the package is touched by a window.

## Arm A (control) — the production package, read-only

```
$HOME/models/Inkling-attnv2-pool64/
  model.json                    sha identical between arms (G0/G1)
  tokenizer.json                sha identical between arms
  program/llm.loom              7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe
  program/storage.loom          8d386b65e7f3d79ace45c4b8fa3550c5db02989283d219f1ecd32075781d96ce
  program/prepare.loom          sha identical between arms
  program/control.loom          sha identical between arms
  .loom-package-sha256.json     manifest (if present; the driver records it, never trusts it)
```

Deck: `$HOME/loom-decks/inkling-apu-pool64-d3-rebased.json`, sha256
`6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07` — the repo copy in
`stage/deck-arm-A-int8.json` hashes to that same value, so arm A's deck is verifiable without the box.

## Arm B (treatment) — a COPY with two program files replaced

```
$HOME/models/Inkling-attnv2-pool64-kv6opt/
  model.json                    identical to arm A (asserted)
  tokenizer.json                identical to arm A (asserted)
  program/llm.loom              <arm B sha, PENDING at plan time — blocker B4>
  program/storage.loom          3c4ec0f62a46cd417f01426448490fe3f457c19ee62b53916282377790798ceb
  program/prepare.loom          identical to arm A (asserted)
  program/control.loom          identical to arm A (asserted)
  .loom-package-sha256.json     written by stage/make_package.sh
```

Deck: `$HOME/loom-decks/inkling-apu-pool64-kv6opt.json`, rendered from `stage/deck-arm-B-kv6.json`
with `name` = the deck's service id (`inkling-apu-pool64-kv6opt`) and `definition` byte-identical in
field values to arm A's deck. The deck's sha256 is written into `records/plan.json arms.B.deck_sha256`
(G0 compares it against the read-back from the live unit in every round).

## Why exactly these two files

`prepare.loom` parses the pool/context keys and enforces `@require draft_depth <= 7`; `control.loom`
is the policy program. Neither carries the KV geometry constants — the code stride
(`%kv_position_bytes`), the block stride (`%block_bytes`) and the scale sidecar
(`%sca_pos_bytes`, `%sca_block_bytes`) live in `storage.loom` (trap 42 / trap 52). The 6-bit change
therefore touches `storage.loom` (4 constants, measured in `records/plan.json
arms.B.storage_diff_compared_to_A`) and the KV-carrying kernels in `llm.loom` — and nothing else. If
registration fails with a geometry error in the rehearsal, this assumption is the first suspect and
the package is not staged blind.

## Storage / size difference (the reason G3 exists)

| | int8 (A) | kv6 g16 (B) | delta |
|---|---|---|---|
| code per plane-position | 1,024 B (128 × i8) | 768 B (128 × 6 bit) | −25.0 % |
| scale per plane-position | 64 B (8 heads × 4 × f16) | 128 B (8 heads × 8 × f16) | +100 % |
| **KV total per position** (16 planes) | **17,408 B** | **14,336 B** | **−17.6 %** |
| draft region per position (separate allocation, both arms) | 4,096 B | 4,096 B | 0 |
| **page bytes** (16 positions) | **344,064** | **294,912** | −14.29 % |
| derived pool at 64 GiB (`floor(limit/page) × 16`) | 3,195,648 | 3,728,256 | **+16.7 %** |
| 4 × 192K working set (786,432 positions) | 24.6 % of pool | 21.1 % of pool | — |

The page includes the draft allocation, which is why the pool gain (+16.7 %) is smaller than the KV
byte gain (−17.6 %). Admission is charged per page, so the pool figure — not the KV figure — is what
`G3` compares.

## Staging commands (strix-play, in this order)

```bash
# 0. stage this campaign's scripts next to the shared deck tool
mkdir -p $HOME/kv6-window-20261219 && cp -r <this dir>/{analyze.py,records,stage} $HOME/kv6-window-20261219/
cp /home/user/projects/loom-optimized/tools/serve_deck.sh $HOME/kv6-window-20261219/
mkdir -p $HOME/kv6-window-20261219/windowlib
cp /home/user/projects/loom-optimized/tools/c2/windowlib/registration_poll.py $HOME/kv6-window-20261219/windowlib/

# 1. G1 without the box half (read-only; a DEFERRED-TO-BOX row writes prearm-static.partial.json,
#    which is a status, not a pass — the driver refuses arm B until the full record exists)
python3 $HOME/kv6-window-20261219/stage/check_static.py --candidate <candidate llm.loom>

# 2. the package (dry run first, then --apply)
bash $HOME/kv6-window-20261219/stage/make_package.sh --arm-b-sha <sha>
bash $HOME/kv6-window-20261219/stage/make_package.sh --arm-b-sha <sha> --apply

# 3. the deck
python3 - <<'EOF'
import json; d=json.load(open('/home/austinsr/kv6-window-20261219/stage/deck-arm-B-kv6.json'))
json.dump(d, open('/home/austinsr/loom-decks/inkling-apu-pool64-kv6opt.json','w'), indent=1)
EOF
sha256sum $HOME/loom-decks/inkling-apu-pool64-kv6opt.json   # -> records/plan.json arms.B.deck_sha256

# 4. G1 again WITH the box half: this is the run that can write records/prearm-static.json
python3 $HOME/kv6-window-20261219/stage/check_static.py --candidate <candidate llm.loom> --box

# 5. snapshot production, then rehearse the arm's first serve (blocker B6)
bash $HOME/kv6-window-20261219/stage/snapshot_restore.sh snapshot --apply
bash $HOME/kv6-window-20261219/serve_deck.sh $HOME/loom-decks/inkling-apu-pool64-kv6opt.json \
     inkling-apu-pool64-kv6opt 64gib kv6-probe-B --probe-only
bash $HOME/kv6-window-20261219/stage/snapshot_restore.sh verify
```

None of the above has been run by the task that authored this plan.