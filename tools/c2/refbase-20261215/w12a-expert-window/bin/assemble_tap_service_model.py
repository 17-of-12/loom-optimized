#!/usr/bin/env python3
"""W12-A: apply the kl-patch-seq service.loom hunk + model.json sequence block
to the tap package's service wrapper, fail-closed.

The W11-B patcher (patch_expert_tap.py) covers the four program files only.
The sequence service additionally needs (docs/KL-CAPTURE-NOTES.md section 4):
  service.loom  the @sequence_prepare_request_v1 forwarding root (the only
                sequence role missing from the card service wrapper) + the
                @prepare_request decl. Anchor verified present exactly once in
                the deployed service.loom a390abcf... on 2026-12-16.
  model.json    services.sequence + variants.gguf.services.sequence +
                presets.sequence. The kl-patch-seq key llm.capture_logits is
                RENAMED here to the tap package's llm.expert_tap (the tap
                package declares no @llm.capture_logits; an undeclared config
                key is not set).

Usage: assemble_tap_service_model.py <dir>
  reads  <dir>/service.loom.base, <dir>/model.json.base
  writes <dir>/service.loom, <dir>/model.json  (in place otherwise)
  prints sha256 of each output.
Exits non-zero on any anchor mismatch (count != 1) or missing structure.
"""
import hashlib
import json
import sys

SERVICE_OLD = '''func.def public @sequence_request_options_v1(%defaults: buffer, %request: buffer, %nonce: i64) -> (buffer) {
  %result_0 = func.call @request_options(%defaults, %request, %nonce) : (buffer, buffer, i64) -> (buffer)
  func.return %result_0 : buffer
}
'''

SERVICE_NEW = SERVICE_OLD + '''
func.decl @prepare_request(%defaults: buffer, %request: buffer, %nonce: i64, %tokens: buffer) -> (buffer)

func.def public @sequence_prepare_request_v1(%defaults: buffer, %request: buffer, %nonce: i64, %tokens: buffer) -> (buffer) {
  %result_0 = func.call @prepare_request(%defaults, %request, %nonce, %tokens) : (buffer, buffer, i64, buffer) -> (buffer)
  func.return %result_0 : buffer
}
'''


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def patch_service(path):
    with open(path) as f:
        text = f.read()
    n = text.count(SERVICE_OLD)
    if n != 1:
        raise SystemExit("FAIL-CLOSED [service.loom]: anchor occurs %d times, expected 1" % n)
    if "@sequence_prepare_request_v1" in text:
        raise SystemExit("FAIL-CLOSED [service.loom]: already patched (double-apply refused)")
    if "@prepare_request" in text:
        raise SystemExit("FAIL-CLOSED [service.loom]: @prepare_request already present (unexpected base)")
    with open(path, "w") as f:
        f.write(text.replace(SERVICE_OLD, SERVICE_NEW))
    print("service.loom: patched (1 hunk, anchor count 1)")


def patch_model_json(path):
    with open(path) as f:
        m = json.load(f)
    if "sequence" in m.get("services", {}):
        raise SystemExit("FAIL-CLOSED [model.json]: services.sequence already present (double-apply refused)")
    if "sequence" in m.get("variants", {}).get("gguf", {}).get("services", {}):
        raise SystemExit("FAIL-CLOSED [model.json]: variants.gguf.services.sequence already present")
    if "sequence" in m.get("presets", {}):
        raise SystemExit("FAIL-CLOSED [model.json]: presets.sequence already present")
    chat = m["variants"]["gguf"]["services"]["chat"]  # KeyError = fail closed
    m["services"]["sequence"] = {"kind": "sequence", "version": 1}
    m["variants"]["gguf"]["services"]["sequence"] = {
        "programs": ["source"],
        "config": {
            "llm.card": True,
            "llm.logits": False,
            "llm.expert_tap": True,
        },
        "parameters": chat["parameters"],
    }
    m["presets"]["sequence"] = {
        "service": "sequence",
        "variant": "gguf",
        "programs": "source",
        "execution": {
            "rows": 2,
            "context_capacity": 196608,
            "prefill_capacity": 4096,
        },
    }
    # FIX-3 2026-12-16: NO draft_depth here. The casper binary's configuration
    # parser validates the selected preset's execution fields against the kind:
    #   "model field 'draft_depth' does not apply to kind 'sequence'"
    #   (configuration.c:570, code 3; runs 1+2 of 2026-12-16, verbatim in
    #   work/run1-aborted/ + REPORT.md). rows/context_capacity/prefill_capacity
    #   passed the same parser in run 2. draft0 semantics are intrinsic to
    #   kind 'sequence' (no drafting; @llm_verify never runs), so the PLAN's
    #   draft_depth-0 requirement is satisfied by the kind itself.
    with open(path, "w") as f:
        json.dump(m, f, indent=2)
        f.write("\n")
    print("model.json: sequence service + variant (llm.expert_tap) + preset added")


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    d = sys.argv[1]
    patch_service(d + "/service.loom")
    patch_model_json(d + "/model.json")
    for n in ("service.loom", "model.json"):
        print("%s: %s" % (n, sha256(d + "/" + n)))


if __name__ == "__main__":
    main()
