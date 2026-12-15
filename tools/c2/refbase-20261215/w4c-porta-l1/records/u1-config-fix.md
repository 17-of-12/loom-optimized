# W4-C — proposed W2-D U1 fix (NOT applied to w2d's tree; written here as the exact diff)

## The three stale config keys (confirmed 2026-12-15 by reading the file)

`w2d-porta-impl/tmp_ref/program/config.loom` (patched tree) currently holds, next to the
already-halved `@inkling.kv_token_bytes = 2048`:

| key | value in patched tree | correct fp8 value | derivation |
|---|---:|---:|---|
| `@inkling.ring_bytes` (:41) | 167772160 | **83886080** | 40 local visits x 2,097,152 B (fp8 ring visit) — equals the patched hooks constant `%o167772160 = index.constant 83886080` (hooks_attn.loom:62,:95) |
| `@inkling.slot_bytes` (:43) | 171606016 | **87719936** | ring 83,886,080 + conv 3,833,856 — equals patched `storage.loom %recurrent_bytes` (port-a.diff row `recurrent_bytes 171606016 -> 87719936`) |
| `@inkling.conv_origin` (:39) | 167772160 | **83886080** | conv state begins after the ring — equals patched hooks `%o167772160 = index.constant 83886080` used as `%conv_origin = %cv0 + %o167772160` |

The values in the right-hand column are exactly the task's stated patched values
(83886080 / 87719936 / 83886080); all three were confirmed against the patched
`hooks_attn.loom` (grep shows `%o167772160 = index.constant 83886080` at :62 and :95)
and the patched `storage.loom`/`l0.py` A6/A6b arithmetic. W2-D's U1 note says the plan
changes only config.loom:33; U1 also flagged there is no program consumer of these keys
(l0.py A5c: "that key and @inkling.slot_bytes have no consumer in the program").

## The exact diff

```
--- a/program/config.loom
+++ b/program/config.loom
@@ -36,8 +36,8 @@
 config.def @inkling.kv_token_bytes = 2048 : index    <- line 33, already patched
 
 (config.def @inkling.conv_visit_bytes / conv_bytes lines, untouched)
 
-config.def @inkling.conv_origin = 167772160 : index  <- line 39
+config.def @inkling.conv_origin = 83886080 : index
 
-config.def @inkling.ring_bytes = 167772160 : index   <- line 41
+config.def @inkling.ring_bytes = 83886080 : index
 
-config.def @inkling.slot_bytes = 171606016 : index   <- line 43
+config.def @inkling.slot_bytes = 87719936 : index
```

Machine-checked hunk (generated with `diff -u` against the real file text):

```diff
--- a/program/config.loom   (w2d-porta-impl/tmp_ref/program/config.loom, as patched today)
+++ b/program/config.loom   (after the U1 fix)
@@ -2,8 +2,8 @@
 
 config.def @inkling.conv_bytes = 3833856 : index
 
-config.def @inkling.conv_origin = 167772160 : index
+config.def @inkling.conv_origin = 83886080 : index
 
-config.def @inkling.ring_bytes = 167772160 : index
+config.def @inkling.ring_bytes = 83886080 : index
 
-config.def @inkling.slot_bytes = 171606016 : index
+config.def @inkling.slot_bytes = 87719936 : index
```

(`kv_token_bytes` is line 33 — already `2048` in the patched tree; `conv_origin`,
`ring_bytes`, `slot_bytes` are lines 39/41/43 of the patched file; `conv_visit_bytes`/
`conv_bytes` between them are untouched.)

## The two L0 post-conditions to change (in w2d-porta-impl/l0.py; NOT edited here)

**1. `A5c` (l0.py:286).** Today:

```python
check("A5c config.loom diff is exactly @inkling.kv_token_bytes (all other keys "
      "byte-identical to the reference)",
      {k for k in set(cfg) | set(cfg0) if cfg.get(k) != cfg0.get(k)} == {"kv_token_bytes"}
      and cfg["kv_token_bytes"] == plane and cfg0["kv_token_bytes"] == plane0, ...)
```

After the fix the changed-key set has four members; the post-condition becomes:

```python
check("A5c config.loom diff is exactly {kv_token_bytes, conv_origin, ring_bytes, "
      "slot_bytes} (all other keys byte-identical to the reference)",
      {k for k in set(cfg) | set(cfg0) if cfg.get(k) != cfg0.get(k)} ==
          {"kv_token_bytes", "conv_origin", "ring_bytes", "slot_bytes"}
      and cfg["kv_token_bytes"] == plane
      and cfg["ring_bytes"] == cfg["local_visits"] * ring_visit   # 40 x 2097152 = 83886080
      and cfg["slot_bytes"] == st["recurrent_bytes"]              # 87719936
      and cfg["conv_origin"] == ha["o167772160"]                   # 83886080 == hooks
      and cfg0["kv_token_bytes"] == plane0, ...)
```

**2. `A7` (l0.py:341).** Today it asserts the whole conv tuple — including
`cfg["conv_origin"]` — is *identical to the reference* (`== cfg0["conv_origin"]`, i.e.
167772160). After the fix `conv_origin` moves, so the post-condition splits into
"conv size untouched" + "conv origin follows the ring", while the bytes stay f16:

```python
check("A7 conv state size untouched (79872 B/visit, 48 visits, 3833856 B) and its "
      "origin equals the patched ring end",
      (cfg["conv_visit_bytes"], cfg["conv_bytes"], ha["o79872"]) ==
          (cfg0["conv_visit_bytes"], cfg0["conv_bytes"], ha0["o79872"])
      and cfg["conv_bytes"] == cfg0["conv_bytes"] == 3833856
      and cfg["conv_origin"] == ha["o167772160"] == cfg["ring_bytes"]
      and cfg0["conv_origin"] == cfg0["ring_bytes"] == 167772160, ...)
```

`A6`/`A6b`/`A6c` read `storage.loom`, not `config.loom`, and are unaffected; `A5b`
already compares the hooks constant against `local_visits x ring_visit` and passes with
either value of the config key.
