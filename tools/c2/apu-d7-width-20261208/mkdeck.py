#!/usr/bin/env python3
"""mkdeck.py — render arm B's deck (`draft_depth 7`) from arm A's exact bytes (the one changed field).

    mkdeck.py render [arm-a.json] [out.json]     # render + print the sha (defaults are committed files)
    mkdeck.py verify <deck.json> <expected-sha>  # the sha gate stage.sh uses
    mkdeck.py selftest                           # off-box, no ssh

Why a script and not a hand-edited file: the window's whole claim is that ONE executed field differs
between the arms (plus the name the served model id is derived from), so arm B's deck is *derived* from
arm A's bytes rather than retyped. `json.dumps(obj, indent=1)` reproduces the live arm-A file
byte-for-byte — asserted in the selftest against the committed copy of the live deck — which makes
`deck-vs-arm-a.diff` a proof rather than a description.

The legality of the value comes from the program itself and is checked here, not remembered:
`prepare.loom:95` caps `draft_depth` at 7 (`%depth_ok = scalar.cmpi ule, %draft_depth, %c7_i32`) and
`prepare.loom:136` computes the span width the program sees as `%width = %depth64 + 1`, which
`llm.loom:86992` (`config.decl @llm.width ... [range(%value, 2, 8)]`) and `llm.loom:58103`
(`%length_b = scalar.assume %length32 [range(%length32, 1, 8)]`) both allow up to 8. depth 7 -> width 8
is therefore the largest legal pairing; depth 8 would need width 9 and is refused by the program.
"""
import hashlib
import json
import os
import sys

WINDOW = "apu-d7-width-20261208"
TODAY = "2026-12-08"
HERE = os.path.dirname(os.path.abspath(__file__))

ARM_A_FILE = os.path.join(HERE, "deck-inkling-apu-pool64-d3-rebased-arm-A.json")
ARM_A_PIN_SHA = "6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07"
ARM_B_FILE = os.path.join(HERE, "deck-inkling-apu-pool64-d7-rebased.json")
ARM_B_NAME = "inkling-apu-pool64-d7-rebased"
ARM_B_DEPTH = 7

MAX_DEPTH = 7            # prepare.loom:95  (the deck field the task calls `@require draft_depth <= 7`)
MAX_WIDTH = 8            # llm.loom:86992 @llm.width [range(%value, 2, 8)] / :58103 [range(%length32,1,8)]

PROVENANCE = (" %s (tools/c2/%s): rendered from this exact file for arm B; the only changes are "
              "name -> %s and definition.draft_depth %s -> %s. The text above is the arm-A deck's "
              "own notes, unchanged.")


def render(src_text, name, draft_depth, window=WINDOW, today=TODAY):
    """Arm B's deck text: the arm-A object with `name`, `draft_depth` and the notes provenance changed;
    every other byte identical."""
    obj = json.loads(src_text)
    old_depth = obj["definition"]["draft_depth"]
    if not 0 <= draft_depth <= MAX_DEPTH:
        raise SystemExit("mkdeck: draft_depth %s is outside the program's declared 0..%d "
                         "(prepare.loom:95)" % (draft_depth, MAX_DEPTH))
    if draft_depth + 1 > MAX_WIDTH:
        raise SystemExit("mkdeck: draft_depth %s would need width %d, above the declared maximum %d "
                         "(llm.loom:86992, llm.loom:58103)"
                         % (draft_depth, draft_depth + 1, MAX_WIDTH))
    obj["name"] = name
    obj["definition"]["draft_depth"] = draft_depth
    obj["definition"]["options"]["notes"] = (
        obj["definition"]["options"].get("notes", "") + PROVENANCE % (today, window, name,
                                                                      old_depth, draft_depth))
    return json.dumps(obj, indent=1) + "\n", old_depth


def sha256(text):
    return hashlib.sha256(text.encode()).hexdigest()


def selftest():
    ok = True

    def check(name, cond, detail=""):
        nonlocal ok
        print(("PASS %-60s %s" % (name, detail)) if cond else ("FAIL %-60s %s" % (name, detail)))
        ok = ok and bool(cond)

    if not os.path.exists(ARM_A_FILE):
        print("FAIL arm-A copy missing: %s" % ARM_A_FILE)
        return 1
    arm_a = open(ARM_A_FILE).read()
    check("the committed arm-A copy hashes to the live deck sha analyze.py registers",
          sha256(arm_a) == ARM_A_PIN_SHA, sha256(arm_a)[:16])
    check("json.dumps(indent=1) round-trips the arm-A bytes unchanged",
          json.dumps(json.loads(arm_a), indent=1) + "\n" == arm_a, "")
    doc, old = render(arm_a, ARM_B_NAME, ARM_B_DEPTH)
    o, a = json.loads(doc), json.loads(arm_a)
    executed = ["max_sessions", "rows", "context_capacity", "prefill_capacity", "max_tokens",
                "continuation_epochs", "prefix_cache_capacity", "admission_overtakes", "kind"]
    check("every executed field but draft_depth survives the render",
          all(o["definition"][k] == a["definition"][k] for k in executed),
          " ".join("%s=%s" % (k, o["definition"][k]) for k in executed))
    check("the model block is unchanged (one program, two decks)", o["model"] == a["model"],
          o["model"]["path"])
    check("draft_depth is the field that changed, and the name carries the depth suffix",
          o["definition"]["draft_depth"] == 7 and old == 3 and o["name"] == ARM_B_NAME,
          "%s -> 7, name %s" % (old, o["name"]))
    lines = [(x, y) for x, y in zip(arm_a.splitlines(), doc.splitlines()) if x != y]
    check("the diff vs arm A is exactly 3 lines (name / draft_depth / notes)",
          len(lines) == 3 and lines[0][0] == ' "name": "inkling-apu-pool64-d3-rebased",'
          and lines[1][0] == '  "draft_depth": 3,',
          "changed: %s" % [l[:26] for l, _ in lines])
    check("depth 7 is legal: <= 7 (prepare.loom:95) and width 8 <= the declared max 8 (llm.loom:86992)",
          ARM_B_DEPTH <= MAX_DEPTH and ARM_B_DEPTH + 1 <= MAX_WIDTH, "7+1=8")
    for bad in (8, 9, -1):
        try:
            render(arm_a, "x", bad)
            got = "accepted"
        except SystemExit:
            got = "refused"
        check("depth %s is refused by the render rule" % bad, got == "refused", got)
    check("render is deterministic (the sha in analyze.py is reproducible)",
          sha256(doc) == sha256(render(arm_a, ARM_B_NAME, ARM_B_DEPTH)[0]), sha256(doc)[:16])
    if os.path.exists(ARM_B_FILE):
        check("the committed arm-B deck matches a fresh render",
              sha256(open(ARM_B_FILE).read()) == sha256(doc), sha256(doc)[:16])
    print("\nselftest: %s" % ("ALL PASS" if ok else "FAILURES PRESENT"))
    return 0 if ok else 1


def main(argv):
    cmd = argv[1] if len(argv) > 1 else None
    if cmd == "selftest":
        return selftest()
    if cmd == "render":
        src = argv[2] if len(argv) > 2 else ARM_A_FILE
        out = argv[3] if len(argv) > 3 else ARM_B_FILE
        text, old = render(open(src).read(), ARM_B_NAME, ARM_B_DEPTH)
        with open(out, "w") as fh:
            fh.write(text)
        print("rendered %s (draft_depth %s -> %s) sha256 %s" % (out, old, ARM_B_DEPTH, sha256(text)))
        return 0
    if cmd == "verify":
        path, want = argv[2:4]
        got = sha256(open(path).read())
        if got != want:
            print("VERIFY FAIL %s sha256 %s != expected %s" % (path, got, want))
            return 1
        print("VERIFY OK %s sha256 %s" % (path, got))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
