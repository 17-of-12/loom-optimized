#!/usr/bin/env python3
"""w27b-build-deck8192.py — build the prefill_capacity=8192 deck + drop-in from the
live deck bytes (venus-side; W27-B arm C). Pattern: w22a-rows1-deck.py.

Byte replacement of exactly one field ("prefill_capacity": 4096 -> 8192), JSON-parsed
back, diff-verified against the production deck (exactly that field differs). The drop-in
is the production 10-variant.conf with only the --model= path changed. Fail closed on any
unexpected occurrence count or field diff.
"""
import hashlib, json, sys

PROD_DECK = sys.argv[1]
PROD_DROPIN = sys.argv[2]
OUT_DECK = sys.argv[3]
OUT_DROPIN = sys.argv[4]
NEW_DECK_PATH = "/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.w27b-prefill8192.json"

def sha(b): return hashlib.sha256(b).hexdigest()

raw = open(PROD_DECK, "rb").read()
assert sha(raw) == "7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e", "prod deck sha mismatch"
text = raw.decode()

old, new = '"prefill_capacity": 4096,', '"prefill_capacity": 8192,'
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
if sorted(d) != [("/definition/prefill_capacity", 4096, 8192)]:
    sys.exit("DECK_DIFF_UNEXPECTED: %r" % d)
assert new_deck["definition"]["prefill_capacity"] == 8192
open(OUT_DECK, "w").write(text)

dip = open(PROD_DROPIN).read()
assert "--model=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json" in dip, "prod drop-in --model line unexpected"
dip2 = dip.replace("--model=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json",
                   "--model=" + NEW_DECK_PATH)
assert dip2.count("--model=") == 1 and dip2 != dip
open(OUT_DROPIN, "w").write(dip2)
print("built", OUT_DECK, sha(open(OUT_DECK, 'rb').read()))
print("built", OUT_DROPIN, sha(open(OUT_DROPIN, 'rb').read()))