#!/usr/bin/env python3
"""w23a-rows2-deck.py — build the rows=2 deck + drop-in from the live deck bytes (venus-side).

Byte replacement of exactly two fields ("rows": 4 -> 2, "max_sessions": 4 -> 2), JSON-parsed
back, diff-verified against the production deck 7581042b (exactly those two fields differ).
The drop-in is the production 10-variant.conf 7c5804bf with only the --model= path changed.
Fail closed on any unexpected occurrence count or field diff.
"""
import hashlib, json, sys

PROD_DECK = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w22a-exact-bisect/work/prod-deck.json"
PROD_DROPIN = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w22a-exact-bisect/work/prod-10-variant.conf"
OUT_DECK = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w23a-rows-geometry/work/rows2-deck.json"
OUT_DROPIN = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w23a-rows-geometry/work/rows2-dropin.conf"
ROWS2_DECK_PATH = "/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.w23a-rows2.json"

def sha(b): return hashlib.sha256(b).hexdigest()

raw = open(PROD_DECK, "rb").read()
assert sha(raw) == "7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e", "prod deck sha mismatch"
text = raw.decode()

for old, new in (('"max_sessions": 4,', '"max_sessions": 2,'), ('"rows": 4,', '"rows": 2,')):
    n = text.count(old)
    if n != 1:
        sys.exit("FIELD_OCCURRENCE_UNEXPECTED %r count=%d" % (old, n))
    text = text.replace(old, new)

new_deck = json.loads(text)
old_deck = json.loads(raw.decode())
def diff(a, b, path=""):
    out = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            out += diff(a.get(k), b.get(k), path + "/" + k)
    elif a != b:
        out.append((path, a, b))
    return out
d = diff(old_deck, new_deck)
if sorted(d) != [("/definition/max_sessions", 4, 2), ("/definition/rows", 4, 2)]:
    sys.exit("DECK_DIFF_UNEXPECTED: %r" % d)
assert new_deck["definition"]["rows"] == 2 and new_deck["definition"]["max_sessions"] == 2
open(OUT_DECK, "w").write(text)

dip = open(PROD_DROPIN).read()
assert sha(dip.encode()) == "7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302", "prod drop-in sha mismatch"
assert "--model=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json" in dip, "prod drop-in --model line unexpected"
dip2 = dip.replace("--model=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json",
                   "--model=" + ROWS2_DECK_PATH)
assert dip2.count("--model=") == 1 and dip2 != dip
open(OUT_DROPIN, "w").write(dip2)

print("rows2 deck sha:", sha(open(OUT_DECK,'rb').read()))
print("rows2 dropin sha:", sha(open(OUT_DROPIN,'rb').read()))
print("deck diff vs production:", d)