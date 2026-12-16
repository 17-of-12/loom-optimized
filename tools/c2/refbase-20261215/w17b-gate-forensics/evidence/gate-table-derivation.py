#!/usr/bin/env python3
"""Reproduce the SDK shape catalog and derive which control_state[1700+s]
slots are non-zero, using the exact formulas in

  /home/user/projects/inkling/reference/hrx-system/loom/src/loom/serve/
      service/text/abi_v1.loom          (sha256 b9c9f9e58b5163a94fbe9950953196e16821dd5f5cbb5a7f281cf13ddf6e9a56)

  level(count)   = 32 - ctlz(count - 1)            (count > 1; 0 for count == 1)
  row_begin(k)   = k * (k + 1) / 2
  capacity(k, L) = min(1 << k, L)
  catalog(L)     = for k in [0, level(L)+1): tokens = capacity(k, L);
                   for j in [0, k+1): spans = capacity(j, tokens)

and the rule in

  .../loom-optimized/evidence/programs/prepare.loom   (3a111c8a...) lines 247-258

  gate_ok = (tokens == spans) and (spans < 32)        -> writes
  control_state[1700 + spans] = (verify_stage(tag + 256) << 8) | (shape_index + 1)

Everything the gate can ever see at runtime is derived from this table plus
`first_count < 32`, so the set of batch sizes that can ever gate is the set of
`spans` values in the catalog that are < 32.
"""


def ctlz32(x):
    return 32 - x.bit_length()


def lvl(count):
    return 32 - ctlz32(count - 1) if count > 1 else 0


def row_begin(k):
    return k * (k + 1) // 2


def capacity(k, limit):
    return min(1 << k, limit)


def catalog(limit):
    last = lvl(limit)
    levels = last + 1
    pairs = []
    for k in range(levels):
        tokens = capacity(k, limit)
        base = row_begin(k)
        for j in range(k + 1):
            spans = capacity(j, tokens)
            pairs.append((base + j, tokens, spans))
    return pairs


print("limit  count  decode-shapes(tokens==spans)  gate slots s<32 (excl. s=1)")
for limit in (4, 8, 16, 64, 256, 2048, 4096, 8192, 196608):
    pairs = catalog(limit)
    decode = sorted({s for (_o, t, s) in pairs if t == s})
    slots = sorted(s for s in decode if s < 32 and s > 1)
    print("%6d %5d  %-30s %s" % (limit, len(pairs),
                                 ",".join(str(s) for s in decode if s <= 64),
                                 ",".join(str(s) for s in slots)))

print("""
read-back for the deployed program (rows=4, prefill_capacity=4096,
max_tokens=8192, rows/shape set from
  tools/c2/refbase-20261215/w10a-deploy/evidence/preflight-inputs/prod-deck.json
  tmp/ref-r9700/model.json presets/chat/execution/rows = 4):
  * the (4,4) decode shape exists in every limit >= 4, so control_state[1704]
    is non-zero and rows=4 is a gated batch size;
  * empirically confirmed in tools/c2/casper-profwin-20261214 capture: 7
    executed (4,4) verify commands (7 g_spec_accept dispatches, grid 4x1x1).
""")
