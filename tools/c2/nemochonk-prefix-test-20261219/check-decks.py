#!/usr/bin/env python3
"""Deck schema / sanity checker for the NemoChonk prefix-test kit.

The key set below is not invented: it is the field table the serving binary parses, taken from
hrx-system `loom/src/loom/serve/server/configuration.c` (the tree on this host is
`/home/austinsr/prefix-src/hrx`, 0.3.1-dev; the deployed binary on strix-play is 0.3.0 and the
live production deck `inkling-apu-pool64-d3-rebased.json` uses exactly this text-kind key set):

  top level          configuration.c:718-725  name, definition, admission, base_directory,
                                              device, model, pool
  model reference    configuration.c:746-752  path (required), preset, service, variant,
                                              programs, partition
  definition (text)  configuration.c:395-461  kind, prepare, control, weights, tokenizer, rows,
                                              max_sessions, context_capacity, prefill_capacity,
                                              checkpoint_capacity, pending_requests, max_tokens,
                                              draft_depth, continuation_epochs, options, sources,
                                              session_cache_capacity, admission_overtakes,
                                              prefix_cache_capacity, cache_target_bytes,
                                              variant_capacity, image
                                              (`scheduling_quantum_ms` is NOT a text field - any
                                              other key is rejected as unknown)

  numeric ranges     configuration.c:285-334  rows/max_sessions >= 1, admission_overtakes >= 0,
                                              context/prefill >= 1, checkpoint >= 0,
                                              session_cache [0, INT32_MAX-1], prefix >= 0,
                                              cache_target_bytes >= 0, max_tokens >= 1,
                                              draft_depth [0, LOOM_SERVICE_TEXT_MAX_EPOCH_OUTPUTS-1]
                                              = [0, 15] (service/text/schedule.h:16),
                                              continuation_epochs [1, 2]
  cross rules        configuration.c:314-321  checkpoint_capacity + prefix_cache_capacity
                                                (+ session+1) must not exceed INT32_MAX
                     configuration.c:336-343  prefill_capacity >= draft_depth + 1 and
                                              continuation_epochs == 2 requires draft_depth > 0
                                              (checked by the server only when the deck does not
                                              reference a model path; asserted here regardless)
                     configuration.c:674-690  name must be visible ASCII (0x21..0x7e): it is the
                                              HTTP model selector

Card constraints (draft_depth max 7, prefill_capacity max 4096, context_capacity multiple_of 64,
continuation_epochs [1]) come from the model card and are checked against either a live
`model.json` or the derived excerpt in `ref/card-preset-20261219.json`.

Usage:
  check-decks.py                       # validate ./decks/*.json against ./ref/card-preset-*.json
  check-decks.py --decks-dir DIR --card PATH
  check-decks.py --selftest            # fixture-based self-test (valid + 11 broken fixtures)
Exit code: 0 with no errors (warnings allowed), 1 on any error or self-test failure.
"""

import argparse
import glob
import hashlib
import json
import os
import shutil
import sys
import tempfile

INT32_MAX = 2**31 - 1

TOP_KEYS = {"name", "definition", "admission", "base_directory", "device", "model", "pool"}
MODEL_KEYS = {"path", "preset", "service", "variant", "programs", "partition"}
DEFINITION_KEYS_TEXT = {
    "kind", "prepare", "control", "weights", "tokenizer", "rows", "max_sessions",
    "context_capacity", "prefill_capacity", "checkpoint_capacity", "pending_requests",
    "max_tokens", "draft_depth", "continuation_epochs", "options", "sources",
    "session_cache_capacity", "admission_overtakes", "prefix_cache_capacity",
    "cache_target_bytes", "variant_capacity", "image",
    # keys the parser accepts only for other kinds - present in the table, wrong for kind=text
    "checkpoint", "adapter", "width", "height", "text_tokens", "command_quantum",
    "specialization_cache",
}
# definition keys and the kinds they belong to (configuration.c:395-461)
NON_TEXT_KEYS = {
    "checkpoint": "image", "adapter": "image", "width": "image", "height": "image",
    "text_tokens": "image", "command_quantum": "image",
    "specialization_cache": "image/embedding/decision",
    "assets": "embedding/decision/speech/recognition/activity",
}
ADMISSIBLE_KINDS = {"text", "sequence", "image", "embedding", "decision", "speech",
                    "recognition", "activity"}

# field -> (minimum, maximum) for kind=text numbers (configuration.c:285-334)
RANGES = {
    "rows": (1, INT32_MAX),
    "max_sessions": (1, INT32_MAX),
    "context_capacity": (1, INT32_MAX),
    "prefill_capacity": (1, INT32_MAX),
    "checkpoint_capacity": (0, INT32_MAX),
    "session_cache_capacity": (0, INT32_MAX - 1),
    "prefix_cache_capacity": (0, INT32_MAX),
    "cache_target_bytes": (0, INT32_MAX),
    "max_tokens": (1, INT32_MAX),
    "draft_depth": (0, 15),
    "continuation_epochs": (1, 2),
    "admission_overtakes": (0, INT32_MAX),
    "pending_requests": (1, INT32_MAX),
    "variant_capacity": (0, INT32_MAX),
}

# Above this prefix capacity the kit has no measurement to lean on; the server computes the cost
# of every endpoint at registration (cache_policy.c:28-40), so a large jump can fail registration
# rather than warn. Warn instead of failing.
WARN_PREFIX_ABOVE = 64


def _is_uint(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def load_card(path):
    """Return (presets, constraints_by_service, sha256) for a live card or a derived excerpt."""
    with open(path, "rb") as fh:
        raw = fh.read()
    sha = hashlib.sha256(raw).hexdigest()
    doc = json.loads(raw.decode("utf-8"))
    if doc.get("kind") == "derived-card-excerpt":
        presets = {
            ref_name: doc["preset_chat_1m"]
            for ref_name in doc.get("preset_names", ["chat-1m"])
        }
        constraints = {"chat": doc.get("chat_service_constraints", {})}
        return presets, constraints, sha
    presets = doc.get("presets", {})
    constraints = {name: svc.get("constraints", {})
                   for name, svc in doc.get("services", {}).items()}
    return presets, constraints, sha


def _check_number(definition, key, errors):
    if key not in definition:
        return
    value = definition[key]
    if not _is_uint(value):
        errors.append(f"definition.{key}: must be a non-negative integer, got {value!r} "
                      "(the parser uses iree_json_parse_uint64; 1.5 and \"1\" are rejected)")
        return
    low, high = RANGES[key]
    if not (low <= value <= high):
        errors.append(f"definition.{key}: {value} outside parser range [{low}, {high}]")


def _check_card_constraints(definition, preset_name, constraints, errors):
    """Card constraints (draft_depth max, prefill max, context multiple_of, epochs enum)."""
    if not constraints:
        return
    spec = constraints.get("draft_depth")
    if isinstance(spec, dict) and definition.get("draft_depth") is not None:
        value = definition["draft_depth"]
        if _is_uint(value):
            if "minimum" in spec and value < spec["minimum"]:
                errors.append(f"definition.draft_depth: {value} below card minimum "
                              f"{spec['minimum']} ({preset_name})")
            if "maximum" in spec and value > spec["maximum"]:
                errors.append(f"definition.draft_depth: {value} above card maximum "
                              f"{spec['maximum']} ({preset_name} allows 0..{spec['maximum']})")
    spec = constraints.get("prefill_capacity")
    if isinstance(spec, dict) and definition.get("prefill_capacity") is not None \
            and _is_uint(definition["prefill_capacity"]):
        if "maximum" in spec and definition["prefill_capacity"] > spec["maximum"]:
            errors.append(f"definition.prefill_capacity: {definition['prefill_capacity']} above "
                          f"card maximum {spec['maximum']}")
    spec = constraints.get("context_capacity")
    if isinstance(spec, dict) and definition.get("context_capacity") is not None \
            and _is_uint(definition["context_capacity"]):
        multiple = spec.get("multiple_of")
        if multiple and definition["context_capacity"] % multiple:
            errors.append(f"definition.context_capacity: {definition['context_capacity']} is not a "
                          f"multiple of {multiple} (card constraint)")
    spec = constraints.get("continuation_epochs")
    if isinstance(spec, list) and definition.get("continuation_epochs") is not None \
            and _is_uint(definition["continuation_epochs"]):
        if definition["continuation_epochs"] not in spec:
            errors.append(f"definition.continuation_epochs: {definition['continuation_epochs']} not "
                          f"in the card's allowed set {spec}")


def validate_deck(deck, card_presets=None, card_constraints=None, source=""):
    """Return (errors, warnings) for one parsed deck document."""
    errors, warnings = [], []
    where = source or "<deck>"

    if not isinstance(deck, dict):
        return [f"{where}: deck must be a JSON object"], warnings
    unknown_top = sorted(set(deck) - TOP_KEYS)
    if unknown_top:
        errors.append(f"{where}: unknown top-level key(s) {unknown_top}; parser accepts "
                      f"{sorted(TOP_KEYS)}")
    name = deck.get("name")
    if name is None:
        errors.append(f"{where}: 'name' is required")
    elif not isinstance(name, str):
        errors.append(f"{where}: 'name' must be a string")
    else:
        bad = [ch for ch in name if not (0x21 <= ord(ch) <= 0x7E)]
        if bad:
            errors.append(f"{where}: name {name!r} has non-visible-ASCII/space characters "
                          f"{sorted(set(bad))}; names are HTTP model selectors "
                          "(configuration.c:674-690)")
    if "definition" not in deck:
        errors.append(f"{where}: 'definition' object is required")
        return errors, warnings
    definition = deck["definition"]
    if not isinstance(definition, dict):
        errors.append(f"{where}: 'definition' must be an object")
        return errors, warnings

    unknown_def = sorted(set(definition) - DEFINITION_KEYS_TEXT)
    if unknown_def:
        errors.append(f"{where}: unknown definition key(s) {unknown_def}; for kind=text the parser "
                      f"rejects every key outside its table (e.g. scheduling_quantum_ms is not a "
                      f"text field)")
    for key in sorted(set(definition) & set(NON_TEXT_KEYS)):
        errors.append(f"{where}: definition.{key} belongs to kind={NON_TEXT_KEYS[key]}, not text")

    kind = definition.get("kind")
    if kind is None:
        errors.append(f"{where}: definition.kind is required")
    elif kind not in ADMISSIBLE_KINDS:
        errors.append(f"{where}: definition.kind {kind!r} not one of {sorted(ADMISSIBLE_KINDS)}")
    elif kind != "text":
        warnings.append(f"{where}: definition.kind is {kind!r}; this kit serves kind=text")

    if not isinstance(definition.get("options", {}), dict) and "options" in definition:
        errors.append(f"{where}: definition.options must be an object")

    for key in RANGES:
        _check_number(definition, key, errors)

    # model reference
    preset_name = None
    model = deck.get("model")
    if model is None:
        warnings.append(f"{where}: no 'model' reference - the deck would then need inline "
                        f"prepare/control/sources; this kit always references the packaged card")
    elif not isinstance(model, dict):
        errors.append(f"{where}: 'model' must be an object")
    else:
        unknown_model = sorted(set(model) - MODEL_KEYS)
        if unknown_model:
            errors.append(f"{where}: unknown model key(s) {unknown_model}; parser accepts "
                          f"{sorted(MODEL_KEYS)}")
        path = model.get("path")
        if not path:
            errors.append(f"{where}: model.path is required when a model reference is present")
        elif not isinstance(path, str):
            errors.append(f"{where}: model.path must be a string")
        elif not os.path.isabs(path):
            errors.append(f"{where}: model.path {path!r} must be absolute (or the deck needs an "
                          f"absolute base_directory)")
        preset_name = model.get("preset")
        if isinstance(preset_name, str) and card_presets is not None:
            if preset_name not in card_presets:
                errors.append(f"{where}: model.preset {preset_name!r} is not a preset of the card "
                              f"({sorted(card_presets)})")
            else:
                want = card_presets[preset_name].get("programs")
                got = model.get("programs")
                if got is not None and want is not None and got != want:
                    errors.append(f"{where}: model.programs {got!r} does not match "
                                  f"presets.{preset_name}.programs {want!r}")
                svc = card_presets[preset_name].get("service")
                got_svc = model.get("service")
                if got_svc is not None and svc is not None and got_svc != svc:
                    errors.append(f"{where}: model.service {got_svc!r} does not match "
                                  f"presets.{preset_name}.service {svc!r}")
                var = card_presets[preset_name].get("variant")
                got_var = model.get("variant")
                if got_var is not None and var is not None and got_var != var:
                    errors.append(f"{where}: model.variant {got_var!r} does not match "
                                  f"presets.{preset_name}.variant {var!r}")

    if card_presets is not None and card_constraints is not None and preset_name in (card_presets or {}):
        _check_card_constraints(definition, preset_name,
                                card_constraints.get(card_presets[preset_name].get("service"), {}),
                                errors)

    # cross-field rules
    if "max_sessions" in definition and "rows" in definition and _is_uint(definition["rows"]) \
            and _is_uint(definition["max_sessions"]):
        if definition["rows"] > definition["max_sessions"]:
            warnings.append(f"{where}: rows {definition['rows']} > max_sessions "
                            f"{definition['max_sessions']}; the server clamps rows to max_sessions")
    if _is_uint(definition.get("draft_depth", 0)) and _is_uint(definition.get("prefill_capacity", 0)):
        if definition["prefill_capacity"] < definition["draft_depth"] + 1:
            errors.append(f"{where}: prefill_capacity {definition['prefill_capacity']} < "
                          f"draft_depth {definition['draft_depth']} + 1 (an epoch needs its anchor "
                          f"plus every proposal; configuration.c:336-343)")
    if definition.get("continuation_epochs") == 2 and definition.get("draft_depth") == 0:
        errors.append(f"{where}: continuation_epochs 2 requires a non-zero draft_depth")
    endpoints = (int(definition.get("checkpoint_capacity", 0) or 0)
                 + int(definition.get("prefix_cache_capacity", 0) or 0))
    session = definition.get("session_cache_capacity")
    if _is_uint(session) and session:
        endpoints += session + 1
    if endpoints > INT32_MAX:
        errors.append(f"{where}: combined endpoint capacity {endpoints} exceeds INT32_MAX")
    prefix = definition.get("prefix_cache_capacity")
    if _is_uint(prefix) and prefix > WARN_PREFIX_ABOVE:
        warnings.append(f"{where}: prefix_cache_capacity {prefix} exceeds the {WARN_PREFIX_ABOVE} "
                        f"this kit has measured on this package; the arm is experimental and may "
                        f"fail registration (window.sh records that per deck and continues)")
    if _is_uint(prefix) and _is_uint(definition.get("checkpoint_capacity", 0)):
        if prefix and definition.get("checkpoint_capacity") == 0:
            warnings.append(f"{where}: prefix_cache_capacity set with checkpoint_capacity 0")
    return errors, warnings


def find_card(script_dir, override):
    if override:
        return override
    matches = sorted(glob.glob(os.path.join(script_dir, "ref", "card-preset-*.json")))
    matches += sorted(glob.glob(os.path.join(script_dir, "model.json")))
    return matches[-1] if matches else None


def check_dir(decks_dir, card_path=None):
    """Validate every deck in a directory. Return (results, errors, warnings)."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    card_path = card_path or find_card(script_dir, None)
    presets, constraints = None, None
    if card_path:
        presets, constraints, _ = load_card(card_path)
    results = {}
    total_errors = total_warnings = 0
    names = {}
    for path in sorted(glob.glob(os.path.join(decks_dir, "*.json"))):
        with open(path) as fh:
            text = fh.read()
        try:
            deck = json.loads(text)
        except json.JSONDecodeError as exc:
            results[os.path.basename(path)] = ([f"{os.path.basename(path)}: invalid JSON: {exc}"], [])
            total_errors += 1
            continue
        errors, warnings = validate_deck(deck, presets, constraints, os.path.basename(path))
        results[os.path.basename(path)] = (errors, warnings)
        total_errors += len(errors)
        total_warnings += len(warnings)
        name = deck.get("name") if isinstance(deck, dict) else None
        if isinstance(name, str):
            names.setdefault(name, []).append(os.path.basename(path))
    for name, files in sorted(names.items()):
        if len(files) > 1:
            total_warnings += 1
            results.setdefault("__duplicates__", ([], [f"duplicate deck name {name!r} in {files}"]))
    return results, total_errors, total_warnings


# --------------------------------------------------------------------------- selftest fixtures

def _fixture_base(**overrides):
    definition = {
        "kind": "text", "max_sessions": 4, "rows": 4, "context_capacity": 1048576,
        "prefill_capacity": 4096, "max_tokens": 65536, "draft_depth": 7,
        "continuation_epochs": 1, "checkpoint_capacity": 16, "prefix_cache_capacity": 16,
        "admission_overtakes": 0, "options": {"notes": "fixture"},
    }
    definition.update(overrides.pop("definition", {}))
    deck = {"name": overrides.pop("name", "fixture-deck"),
            "model": {"path": "/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom/model.json",
                      "preset": "chat-1m", "programs": "text-m1-source"},
            "definition": definition}
    deck.update(overrides)
    return deck


SELFTEST_CASES = [
    ("valid baseline deck", _fixture_base(), []),
    ("unknown definition key",
     _fixture_base(definition={"scheduling_quantum_ms": 5}), ["scheduling_quantum_ms"]),
    ("name with a space", _fixture_base(name="nemo p16"), ["HTTP model selector"]),
    ("draft_depth above card max", _fixture_base(definition={"draft_depth": 8}),
     ["above card maximum 7"]),
    ("draft_depth above parser max", _fixture_base(definition={"draft_depth": 20}),
     ["parser range [0, 15]"]),
    ("prefill_capacity above card max", _fixture_base(definition={"prefill_capacity": 8192}),
     ["above card maximum 4096"]),
    ("context_capacity not multiple_of 64",
     _fixture_base(definition={"context_capacity": 100000}), ["multiple of 64"]),
    ("continuation_epochs not in card set",
     _fixture_base(definition={"continuation_epochs": 2}), ["allowed set [1]"]),
    ("draft_depth as a string", _fixture_base(definition={"draft_depth": "7"}),
     ["must be a non-negative integer"]),
    ("missing definition", {"name": "no-def"}, ["'definition' object is required"]),
    ("unknown top-level key", _fixture_base(preset="chat-1m"), ["unknown top-level key"]),
    ("preset not on the card",
     _fixture_base(model={"path": "/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom/model.json",
                          "preset": "chat-2m", "programs": "text-m1-source"}),
     ["is not a preset of the card"]),
    ("programs mismatch vs preset",
     _fixture_base(model={"path": "/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom/model.json",
                          "preset": "chat-1m", "programs": "source"}),
     ["does not match presets.chat-1m.programs"]),
    ("relative model path",
     _fixture_base(model={"path": "model.json", "preset": "chat-1m",
                          "programs": "text-m1-source"}), ["must be absolute"]),
]


def selftest(script_dir):
    """Run the fixture cases plus every shipped deck. Return True on success."""
    card_path = find_card(script_dir, None)
    if not card_path:
        print("SELFTEST FAIL: no card reference found (ref/card-preset-*.json)")
        return False
    presets, constraints, sha = load_card(card_path)
    failures = 0
    checks = 0
    for title, deck, expectations in SELFTEST_CASES:
        checks += 1
        errors, _ = validate_deck(deck, presets, constraints, f"fixture:{title}")
        joined = " | ".join(errors)
        missing = [needle for needle in expectations if needle not in joined]
        if not errors and expectations:
            print(f"FAIL {title}: no error raised, expected {expectations}")
            failures += 1
        elif missing:
            print(f"FAIL {title}: errors {joined!r} missing {missing}")
            failures += 1
        else:
            print(f"ok   {title}  ({len(errors)} error(s))")
    # every shipped deck must be clean (warnings allowed)
    results, deck_errors, deck_warnings = check_dir(os.path.join(script_dir, "decks"), card_path)
    checks += 1
    if deck_errors:
        print(f"FAIL shipped decks raised {deck_errors} error(s):")
        for fname, (errs, _w) in results.items():
            for err in errs:
                print(f"     {fname}: {err}")
        failures += 1
    else:
        print(f"ok   shipped decks  ({len(results)} files, {deck_warnings} warning(s), 0 errors)")
    # a broken file in a temp decks dir must be reported by the directory path too
    tmp_root = os.environ.get("TMPDIR", os.path.join(script_dir, "tmp"))
    os.makedirs(tmp_root, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="check-decks-selftest.", dir=tmp_root)
    try:
        for title, deck, _ in SELFTEST_CASES[:1]:
            with open(os.path.join(tmp, "good.json"), "w") as fh:
                json.dump(deck, fh)
        with open(os.path.join(tmp, "broken.json"), "w") as fh:
            fh.write("{not json")
        checks += 1
        results, errors, _ = check_dir(tmp, card_path)
        if any("invalid JSON" in e for e in results.get("broken.json", [["never read"]])[0]):
            print("ok   directory scan flags invalid JSON")
        else:
            print("FAIL directory scan did not flag invalid JSON")
            failures += 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"SELFTEST {'PASS' if not failures else 'FAIL'} ({checks - 1} fixture cases + "
          f"deck scan + directory scan, {failures} failure(s))")
    return failures == 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--decks-dir", default=None, help="directory of deck JSONs (default ./decks)")
    ap.add_argument("--card", default=None,
                    help="model.json or ref/card-preset-*.json to cross-check presets/constraints")
    ap.add_argument("--selftest", action="store_true", help="run the fixture self-test")
    ap.add_argument("--quiet", action="store_true", help="only print failures")
    args = ap.parse_args(argv)

    script_dir = os.path.dirname(os.path.abspath(__file__))
    if args.selftest:
        return 0 if selftest(script_dir) else 1

    decks_dir = args.decks_dir or os.path.join(script_dir, "decks")
    if not os.path.isdir(decks_dir):
        print(f"error: no such decks dir {decks_dir}", file=sys.stderr)
        return 2
    card_path = args.card or find_card(script_dir, None)
    if not card_path:
        print("warning: no card reference found; presets/constraints will not be cross-checked",
              file=sys.stderr)
    results, errors, warnings = check_dir(decks_dir, card_path)
    print(f"# check-decks: {decks_dir}")
    if card_path:
        print(f"# card: {card_path} ({load_card(card_path)[2][:12]}…)")
    for fname, (file_errors, file_warnings) in sorted(results.items()):
        if file_errors:
            for err in file_errors:
                print(f"ERROR {fname}: {err}")
        elif not args.quiet:
            print(f"OK    {fname}" + ("" if not file_warnings else "  (with warnings)"))
        for warn in file_warnings:
            print(f"  warn {fname}: {warn}")
    print(f"# {len(results)} deck(s), {errors} error(s), {warnings} warning(s)")
    return 0 if errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
