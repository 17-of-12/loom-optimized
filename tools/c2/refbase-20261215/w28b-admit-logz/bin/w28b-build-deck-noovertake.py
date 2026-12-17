#!/usr/bin/env python3
"""w28b-build-deck-noovertake.py — build the admission_overtakes-key-OMITTED deck +
drop-in from the live deck bytes (venus-side; W28-B arm B). Pattern:
w27b-build-deck8192.py (fail-closed: pinned source sha, unique occurrence, JSON-diff
must show exactly the one key removed).

The live deck (sha 7581042b...) ends its definition with:
    },\n  "admission_overtakes": 0\n }\n}
(no trailing newline). We delete exactly the bytes ',\n  "admission_overtakes": 0'
so the result is `}\n }\n}` — valid JSON, key absent => server default applies.
"""
import hashlib, json, sys

PROD_DECK = sys.argv[1]
PROD_DROPIN = sys.argv[2]
OUT_DECK = sys.argv[3]
OUT_DROPIN = sys.argv[4]
NEW_DECK_PATH = ("/home/austinsr/draft195/arm-docs/"
                 "deploy-inkling-4x192k-agent.w28b-noovertake.json")

def sha(b): return hashlib.sha256(b).hexdigest()

raw = open(PROD_DECK, "rb").read()
assert sha(raw) == "7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e", \
    "prod deck sha mismatch: %s" % sha(raw)
text = raw.decode()

old = ',\n  "admission_overtakes": 0'
n = text.count(old)
if n != 1:
    sys.exit("FIELD_OCCURRENCE_UNEXPECTED %r count=%d" % (old, n))
text2 = text.replace(old, "")

new_deck = json.loads(text2)
old_deck = json.loads(text)

def diff(a, b, path=""):
    out = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            out += diff(a.get(k, "<MISSING>"), b.get(k, "<MISSING>"), path + "/" + k)
    elif a != b:
        out.append((path, a, b))
    return out

d = diff(old_deck, new_deck)
if sorted(d) != [("/definition/admission_overtakes", 0, "<MISSING>")]:
    sys.exit("DECK_DIFF_UNEXPECTED: %r" % d)
assert "admission_overtakes" not in new_deck["definition"]
assert new_deck["definition"]["prefill_capacity"] == 4096  # everything else untouched
open(OUT_DECK, "w").write(text2)

dip = open(PROD_DROPIN).read()
assert "--model=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json" in dip, \
    "prod drop-in --model line unexpected"
dip2 = dip.replace("--model=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json",
                   "--model=" + NEW_DECK_PATH)
assert dip2.count("--model=") == 1 and dip2 != dip
open(OUT_DROPIN, "w").write(dip2)
print("built", OUT_DECK, sha(open(OUT_DECK, 'rb').read()))
print("built", OUT_DROPIN, sha(open(OUT_DROPIN, 'rb').read()))