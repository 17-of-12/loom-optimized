# C2 (arm B v2) pin verification — bench8/apu-two-20261212, 2026-12-12T05:25Z

Everything below was re-read before any card was spent (the HANDOFF rule: "re-verify sha, do
not re-copy blindly"). Repo side read from this worktree; box side read over
`ssh -o BatchMode=yes austinsr@192.168.6.143`.

## Repo pins (this worktree, branch bench8/apu-two-20261212 @ 3b62878)

| file | sha256 (full / first 12) | pinned by |
|---|---|---|
| `tools/c2/c2-register-20261211/work/armB/llm.armB.v2.loom` | `3e9165f75fe23f0aa59e6163df7a2d80f5b66d0563bc93adb23bab2dd56002dc` | APU-WINDOW-PREREG-v2 (the v2 arm-B pin) |
| `tools/c2/c2-route-20261210/work/g_moe_route_bucket_split128i.loom` | `8b9a7cbaaa1e129183783d880a07cf8305e4a56e0472d0b1c92bad96237262c2` | same pin (merged kernel embedded verbatim) |
| arm A program (via the live readback below) | `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` | base pre-registration arms.A |
| `tools/serve_deck.sh` (canonical, staged as `serve_deck.sh`) | `77b18b7c3f4b3aa723bde04b4ef73b636cc6776934f5318c50fb2af24b084fde` | L4 contract C3 (one implementation) |
| `tools/c2/windowlib/registration_poll.py` (staged as `windowlib/…`) | `06a414420630c85e107a93d70e890531fbefdc2f85c8ef6952ffbde51d307725` | L4 contract C1 |
| `c2/window/plan.json` (this lane's plan, v2) | `62e59c0e671ba5d84635b54519cdcb805eebd00196e912a2f905d95dd042c577` | this lane (arms.B re-pinned per the v2 addendum) |
| `c2/window/gate_c2.py --selftest` | `ALL EXPECTATIONS MET (21 cases)` (run locally and again in both staged trees) | apu-c2-20261211 gate |

## Live box pins (read-only, 2026-12-12T05:25Z)

```
3e9165f75fe23f0a  /home/austinsr/models/Inkling-attnv2-pool64-c2route/program/llm.loom      == arms.B (v2)  ✓
c8ab834bde52a74f  /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom               == arms.A       ✓
5133094f7abd220a  /home/austinsr/models/Inkling-attnv2-pool64/program/storage.loom           == pinned storage ✓
6db07d0a50da0eb1  /home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json               == arm-A deck     ✓
20dab588f4bebbaa  /home/austinsr/loom-decks/inkling-apu-pool64-c2route.json                  == arm-B deck     ✓
23edcdb0838690e8  /home/austinsr/apu-spanl1-lds-20261203/burstn.py (same md5 as every window tree)  == driver     ✓
systemctl is-active loom-serve-apu loom-pool-guard-apu -> active active                                          ✓
/v1/status -> inkling-apu-pool64-d3-rebased registration "ready", compilation.errors 0, ctx 196608               ✓
one device holder: loom-serve (the service under systemd); no stray serve process                                  ✓
```

Also on the box and left untouched: the v1 arm-B program as
`llm.loom.pre-v2.20261212T025448Z` = `b3690433fabb6219f15bac49d9c5a23e708588d0b18aa95183a4d93359591f36`
(the superseded v1; `c2-counter-20261212/records/box-rehearsal-readback-20261212.txt`), and the
v1 window tree `$HOME/apu-c2-20261211` with its DEPLOY-FAILED data.

## Arm-B structural census, taken from the staged plan against the live arm-B program

`spanwin_c2.py --phase g4-audit` logic run with source `plan-deck` (see
`g4-audit-armB-plan-deck-prewindow-20261212.json` in this dir):

```
g4-audit B (plan-deck): PASS (program 3e9165f75fe2, 107477 lines, 36 checks, 0 mismatch(es))
launch @g_moe_route_bucket_split128i 96/96   launch @g_moe_bucket_split128i 0/0
launch @g_ink_moe_topk_lv 48/48              launch @g_ink_moe_topk 96/96
launch @g_cnt256_zero 2/2  def @g_cnt256_zero 1/1
14 dead defs: 0 defs + 0 live references each  ·  merged kernel 8b9a7cba embedded verbatim
```

The in-window g4-audits (after `serve B`, and the post-block one the gate reads) are the record
of the program actually served during the measured rounds.

## Prior load proof for this exact program (no card spent by this lane to obtain it)

`tools/c2/c2-counter-20261212/records/box-rehearsal-readback-20261212.txt`: v2 served with the
c2route deck 2026-12-12T02:54:53Z, `registration ready t=12s`, `0 errors`, completion probe
`17 x 23 -> 391`, one 192,011-token prefill + 64-decode round (pool peak 27,283,308,544 B),
production restored and re-probed. This window re-runs the rehearsal as its own round-0 artifact.

## Staged trees (files only; staging touches no unit)

```
/home/austinsr/apu-two-20261212-c2          the measured window
/home/austinsr/apu-two-20261212-c2-abort    the live abort test
```
