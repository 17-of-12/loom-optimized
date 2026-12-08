#!/usr/bin/env python3
"""acceptance.py — speculative acceptance from the counters `/metrics` actually exports.

One shared tool for every lane, so "acceptance" means the same thing in a speculation window as it does
in a decode window. Before this file, two lanes on 2026-12-08 each reconstructed tokens/step by
arithmetic in their own analyzers (`apu-d7-width-20261208/analyze.py:452`, whose `tps_step` rendered as
`—` for its own run because its metrics parser keyed on the metric name and lost every `field=`
counter), while the LoopSeer assessment published `1.87` from a third copy of the same arithmetic
(`docs/LOOPSEER-ASSESSMENT-20261208.md:234`). This module is the single home of that arithmetic.

THE DERIVATION (stated in full because it is the whole product of this tool)
----------------------------------------------------------------------------
A speculative step proposes `width` draft tokens, the target verifies them in one pass and accepts `A`
of them, and the step therefore YIELDS `A + 1` output tokens: the `A` accepted drafts plus the one
token the target itself samples at the step's last verified position. Hence, summed over a window of
requests, with `G` = generated output tokens and `A` = accepted draft tokens:

    steps      = G - A                       (each step yields A+1 and contributes A accepted)
    proposed   = width * steps               (every step proposes the full width — see the caveat)
    acceptance = A / proposed
    tokens/step= G / steps = G / (G - A)     (the LoopSeer reconstruction, now derived from the same
                                             numbers as `acceptance` instead of a second code path)

`width = draft_depth + 1` comes from the program the service loads, not from the deck's wording:
`prepare.loom:136` (`%width = scalar.addi %depth64, %c1_w`) and the same rule spelled out for the
depth-1 fast path at `prepare.loom:293,309` (`@config_i64(%pstage_d1, %width_key, %c2_a64)`). The
legal depth range is 0..7 (`prepare.loom:95`, `%depth_ok = scalar.cmpi ule, %draft_depth, %c7_i32`)
and the width the program will accept is 2..8 (`llm.loom:86992`, `config.decl @llm.width ...
[range(%value, 2, 8)]`; the span walker's own contract `llm.loom:58103`
`%length_b = scalar.assume %length32 [range(%length32, 1, 8)]`, Loom `range(lo, hi)` being inclusive —
both proofs are in `apu-d7-width-20261208/analyze.py`, "width contract"). So `depth` implies `width`
and this tool refuses a depth outside 0..7 or a width outside the program's declared set rather than
guessing.

WHAT THE COUNTERS GIVE YOU, AND THE CAVEAT
------------------------------------------
The SDK exports the draft counters in two spellings and only one of them carries the denominator:

    schema "1"  loom_serve_model_observation_total{...,field="draft_proposed_tokens",...}  0
                loom_serve_model_observation_total{...,field="draft_accepted_inputs",...}  N
    schema "2"  loom_serve_model_observation_total{...,field="draft_accepted_inputs",...}  N
                (no `draft_proposed_tokens` at all — `lean-kernel:docs/50` row 34; the reason the
                 `apu-d7-width-20261208` window called its own acceptance rate "unobtainable",
                 `analyze.py:310-314`)

When `draft_proposed_tokens` exists (schema 1) the tool uses the MEASURED numerator and denominator
and reports `proposed_source=measured`; the derived step count and `proposed / width` are cross-checked
against each other and a disagreement is reported, not hidden. When it does not (schema 2, depth > 0)
the tool falls back to `proposed = width * steps` and reports `proposed_source=derived`, which is the
reconstruction — labelled as such, exactly as the ancestor window insisted ("labelled a
reconstruction, never printed as a measured acceptance rate").

Caveat that the reconstruction cannot remove, and which this tool prints instead of hiding: the
derivation assumes every step proposes the full width. If the drafter truncates a proposal (end of
sequence inside the span, a masked row, a short span at the end of a request) then `proposed` is
overstated and `acceptance` is understated, so a low rate at large width can be produced by truncation
rather than by the target rejecting the draft. `batches_total` is reported next to `steps` as the one
independent step-ish counter (it also counts prefill and merged rows, so it is a floor, never the
definition), and `delta_is_reset` refuses the pair when the counters went DOWN across a restart
instead of folding a reset into a delta.

USAGE
-----
    acceptance.py SELFTEST                                  # off-box, no ssh, exits non-zero on failure
    acceptance.py [--json] [--model ID] [--depth N | --width W] BEFORE AFTER   # one round, two dumps
    acceptance.py [--json] [--depth N] --window DIR         # every *-before/*-after pair in a dir
    acceptance.py [--json] [--model ID] [--depth N] --file FILE                 # one dump, no delta

BEFORE/AFTER are `/metrics` dumps: a local file, or `ssh://user@host[:port]/path`, or a URL — anything
`fetch()` can read (see `fetch` for the exact rules). `--window DIR` pairs `X-before[.txt]` with
`X-after[.txt]`, which is the layout every apu window uses (`apu-d7-width-20261208`,
`apu-deployed-d3-decode-20261207`).

EXIT CODES: 0 ok, 1 a check failed (selftest) or a refusal (bad args/unreadable dump). A missing
measurement is never reported as a zero.
"""

import glob
import json
import os
import re
import subprocess
import sys

# --------------------------------------------------------------------------- the width contract

MAX_DEPTH = 7                       # prepare.loom:95  %depth_ok = cmpi ule, %draft_depth, %c7_i32
MIN_WIDTH, MAX_WIDTH = 2, 8         # llm.loom:86992  @llm.width [range(%value, 2, 8)]
DERIVATION = ("steps = generated - accepted; proposed = width * steps; "
              "acceptance = accepted / proposed; tokens_per_step = generated / steps")


class Refuse(Exception):
    """A named refusal. The tool never manufactures a number it cannot source."""


def width_for_depth(depth):
    """width = draft_depth + 1 (prepare.loom:136). depth 0 has no drafter, so width 1 is not a
    proposal width — the caller must not ask for acceptance at depth 0 (see `rate_for`)."""
    if not isinstance(depth, int):
        raise Refuse("depth %r is not an int" % (depth,))
    if not 0 <= depth <= MAX_DEPTH:
        raise Refuse("draft_depth %s is outside the program's declared 0..%d (prepare.loom:95)"
                     % (depth, MAX_DEPTH))
    width = depth + 1
    if width > MAX_WIDTH:                                     # unreachable given MAX_DEPTH; kept honest
        raise Refuse("depth %s would need width %d, above the declared max %d (llm.loom:86992)"
                     % (depth, width, MAX_WIDTH))
    return width


MODEL_DEPTH_RE = re.compile(r"(?:^|[-_])d(\d+)(?:$|[-_.])")


def depth_from_model(model):
    """The depth a served model id names, when the id carries one: the APU deck naming convention is
    `inkling-apu-pool64-d3-rebased` / `-d7-rebased` (the deck's `name` field, which is also the served
    model id). Returns None when the id is silent (e.g. `inkling-apu-pool64`, the d0 deck) — the caller
    must then pass --depth. Inference is never a guess: a silent id is a refusal, not a default."""
    m = MODEL_DEPTH_RE.search(model)
    if m is None:
        return None
    depth = int(m.group(1))
    try:
        width_for_depth(depth)
    except Refuse:
        return None
    return depth


def check_width(width):
    if not isinstance(width, int) or not MIN_WIDTH <= width <= MAX_WIDTH:
        raise Refuse("width %r is outside the program's declared %d..%d (llm.loom:86992)"
                     % (width, MIN_WIDTH, MAX_WIDTH))
    return width


# --------------------------------------------------------------------------- reading a /metrics dump

SAMPLE_RE = re.compile(r"^(?P<name>[a-zA-Z_:][\w:]*)\{(?P<tags>[^}]*)\}\s+(?P<value>[-+0-9.eE+]+)\s*$")
MODEL_RE = re.compile(r'model="([^"]*)"')
FIELD_RE = re.compile(r'field="([^"]*)"')
SCHEMA_RE = re.compile(r'schema="([^"]*)"')
INCARNATION_RE = re.compile(r'incarnation="([^"]*)"')
PREFIX = "loom_serve_model_"


def fetch(spec):
    """Read a metrics dump from a path, an `ssh://user@host/path`, or an `http(s)://` URL.

    `ssh://` is how a lane on another box feeds this tool without a scp step:
    `ssh://austinsr@192.168.6.143/home/austinsr/.../metrics-X-before.txt`. A `http(s)://` spec is
    curled. A missing file is an error, never an empty string that parses into zero counters.
    """
    if spec.startswith("ssh://"):
        _, _, rest = spec.partition("ssh://")
        host, _, path = rest.partition("/")
        if not host or not path:
            raise Refuse("ssh:// spec needs a host and a path: %r" % spec)
        cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host, "cat", "--", path]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        except (subprocess.TimeoutExpired, OSError) as e:
            raise Refuse("ssh read failed for %s: %s" % (spec, e))
        if p.returncode != 0:
            raise Refuse("ssh read failed for %s (rc=%s): %s"
                         % (spec, p.returncode, (p.stderr or "").strip()[:200]))
        return p.stdout
    if spec.startswith("http://") or spec.startswith("https://"):
        cmd = ["curl", "-sS", "-m", "20", spec]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
        except (subprocess.TimeoutExpired, OSError) as e:
            raise Refuse("http read failed for %s: %s" % (spec, e))
        if p.returncode != 0 or not p.stdout.strip():
            raise Refuse("http read failed for %s (rc=%s)" % (spec, p.returncode))
        return p.stdout
    if not os.path.isfile(spec):
        raise Refuse("no such metrics dump: %s" % spec)
    with open(spec) as fh:
        return fh.read()


class Dump(object):
    """Every counter one `/metrics` text carries, per served model.

    Two spellings are read (the SDK emits both across versions — see the module docstring):
      * schema 2: `loom_serve_model_observation_total{model=..,field="F",schema=..} V`
      * legacy : `loom_serve_model_<FIELD>{model=..} V`
    The legacy branch is why `field=` keying alone is not enough; a `# HELP`/`# TYPE` line is not a
    sample and is skipped, which is the ancestor's lesson ("a `# HELP` line parsed as a value is worse
    than no value").
    """

    def __init__(self, text, source):
        self.source = source
        self.models = {}                       # model -> {"max_schema": str|None, "fields": {name: (schema, value)}}
        for line in text.splitlines():
            m = SAMPLE_RE.match(line.strip())
            if m is None or not m.group("name").startswith(PREFIX):
                continue
            name, tags, raw = m.group("name"), m.group("tags"), m.group("value")
            try:
                value = int(float(raw))
            except ValueError:
                continue
            mm = MODEL_RE.search(tags)
            if mm is None:
                continue
            model = mm.group(1)
            fm = FIELD_RE.search(tags)
            if name == PREFIX + "observation_total" and fm:
                field = fm.group(1)                       # schema-2 spelling: the name IS `observation`
            elif name.startswith(PREFIX):
                field = name[len(PREFIX):]                # legacy spelling: the name IS the field
            else:
                continue
            sm = SCHEMA_RE.search(tags)
            schema = sm.group(1) if sm else None
            slot = self.models.setdefault(model, {"max_schema": None, "fields": {},
                                                  "incarnation": None})
            im = INCARNATION_RE.search(tags)
            if im:
                slot["incarnation"] = im.group(1)
            prev = slot["fields"].get(field)
            # Highest schema wins when a model is reported under two schemas; a missing counter stays
            # missing (None) and is never folded into 0.
            if prev is None or (schema or "") >= (prev[0] or ""):
                slot["fields"][field] = (schema, value)
            if prev is None or (schema or "") > (slot["max_schema"] or ""):
                slot["max_schema"] = schema

    def model_names(self):
        return sorted(self.models)

    def field(self, model, *names):
        """The first named counter that exists for `model`; None when none of them does."""
        for name in names:
            if name in self.models.get(model, {}).get("fields", {}):
                return self.models[model]["fields"][name][1]
        return None

    def schema(self, model):
        return self.models.get(model, {}).get("max_schema")

    def incarnation(self, model):
        return self.models.get(model, {}).get("incarnation")


FIELDS = {
    "generated": ("output_tokens_total", "output_tokens"),
    "accepted": ("draft_accepted_inputs", "draft_accepted_tokens"),
    "proposed": ("draft_proposed_tokens", "draft_proposed_inputs"),
    "batches": ("batches_total", "batches"),
    "requests": ("requests_total", "requests"),
    "input_tokens": ("input_tokens_total", "input_tokens"),
}


def resolve_model(dump, model=None, peer=None):
    if model:
        if model not in dump.models:
            raise Refuse("dump %s has no model %r (has: %s)"
                         % (dump.source, model, ", ".join(dump.model_names()) or "none"))
        return model
    names = dump.model_names()
    if len(names) == 1:
        return names[0]
    if peer:
        shared = [n for n in names if n == peer]
        if len(shared) == 1:
            return shared[0]
        raise Refuse("dump %s has %d models %s and none is the peer's %r"
                     % (dump.source, len(names), names, peer))
    raise Refuse("dump %s has %d models %s — pass --model"
                 % (dump.source, len(names), names))


# --------------------------------------------------------------------------- one round

def rate(before_text, after_text, before_src, after_src, depth=None, width=None, model=None):
    """The acceptance record for one round, from its two metrics dumps.

    Exactly one of `depth` / `width` must be given (width = depth + 1 is the program's rule, not a
    free variable). At depth 0 the drafter does not run: `steps == generated`, tokens/step is 1.0 by
    construction and `acceptance` is None with a reason — the tool does not print 0 % for a drafter
    that never proposed, and does not print a width-derived rate either.
    """
    b = Dump(before_text, before_src)
    a = Dump(after_text, after_src)
    model = resolve_model(b, model, peer=None)
    if model not in a.models:
        raise Refuse("after-dump %s has no model %r (has: %s)"
                     % (after_src, model, ", ".join(a.model_names()) or "none"))
    if depth is None and width is None:
        inferred = depth_from_model(model)           # the deck name is the only place the depth is written
        if inferred is None:
            raise Refuse("neither --depth nor a depth-bearing model id: model %r does not name a "
                         "draft_depth, pass --depth (width = depth + 1, prepare.loom:136)" % model)
        depth = inferred
    if (depth is None) == (width is None):
        raise Refuse("give exactly one of --depth / --width")
    resolved_width = width_for_depth(depth) if depth is not None else check_width(width)
    if depth is None:
        depth = int(width) - 1                       # --width given: the depth it implies

    deltas, resets = {}, []
    for key, names in FIELDS.items():
        v0, v1 = b.field(model, *names), a.field(model, *names)
        if v0 is None or v1 is None:
            deltas[key] = None
            continue
        if v1 < v0:                       # the counters restarted between the two dumps
            resets.append("%s %d -> %d (incarnation %s -> %s)"
                          % (key, v0, v1, b.incarnation(model), a.incarnation(model)))
            deltas[key] = None
        else:
            deltas[key] = v1 - v0

    generated = deltas.get("generated")
    accepted = deltas.get("accepted")
    measured_proposed = deltas.get("proposed")
    rec = {
        "model": model,
        "before": before_src, "after": after_src,
        "before_incarnation": b.incarnation(model), "after_incarnation": a.incarnation(model),
        "before_schema": b.schema(model), "after_schema": a.schema(model),
        "depth": depth, "width": resolved_width,
        "before_counters": {k: (b.field(model, *FIELDS[k]) if k in FIELDS else None)
                            for k in ("generated", "accepted", "proposed")},
        "after_counters": {k: (a.field(model, *FIELDS[k]) if k in FIELDS else None)
                           for k in ("generated", "accepted", "proposed")},
        "generated": generated, "accepted": accepted,
        "batches": deltas.get("batches"), "requests": deltas.get("requests"),
        "input_tokens": deltas.get("input_tokens"),
        "proposed_measured": measured_proposed,
        "derivation": DERIVATION,
        "notes": [],
    }
    if resets:
        rec["delta_is_reset"] = True
        rec["notes"].append("counters decreased between the dumps: %s" % "; ".join(resets))
    else:
        rec["delta_is_reset"] = False

    if generated is None or accepted is None:
        rec["error"] = ("no rate: the %s counter (one of %s) is absent in one of the dumps "
                        "(generated %s, accepted %s) — reported as absent, never as zero"
                        % ("generated/output_tokens_total" if generated is None
                           else "accepted/draft_accepted_inputs", "/".join(FIELDS[
                               "generated" if generated is None else "accepted"]), generated, accepted))
        rec.update({"steps": None, "proposed": None, "proposed_source": None,
                    "acceptance": None, "tokens_per_step": None})
        return rec

    steps = generated - accepted                      # the derivation's first line
    rec["steps"] = steps
    if steps < 0:                                     # guarded above; belt for the d0 path
        rec["error"] = "negative step count"
        return rec

    if generated == 0:                                 # both dumps agree: no traffic in the window
        rec["error"] = ("no output tokens between the dumps (generated 0, accepted 0) — nothing "
                        "measured, and 0 is not a rate")
        rec.update({"proposed": None, "proposed_source": None, "acceptance": None,
                    "acceptance_pct": None, "tokens_per_step": None})
        return rec

    if steps == 0 and depth != 0:
        rec["error"] = ("generated %s with accepted %s equal and non-zero at width %s: every token would "
                        "have to be a draft accepted from a zero-length proposal — refusing"
                        % (generated, accepted, resolved_width))
        rec["proposed"] = measured_proposed if measured_proposed is not None else None
        rec["proposed_source"] = "measured" if measured_proposed is not None else None
        rec["acceptance"] = None
        rec["tokens_per_step"] = None
        return rec

    if depth == 0:
        # No drafter at depth 0: proposed exists as a counter (schema 1) and is 0. tokens/step is 1.0
        # by construction; a rate would be 0/0 and is refused rather than printed as 0 %.
        rec["proposed"] = measured_proposed
        rec["proposed_source"] = "measured" if measured_proposed is not None else "absent"
        rec["acceptance"] = None
        rec["notes"].append("depth 0: the drafter does not run, so acceptance is undefined "
                            "(proposed %s); tokens_per_step is 1.0 by construction"
                            % ("absent" if measured_proposed is None else measured_proposed))
        rec["tokens_per_step"] = 1.0 if generated else None
        if generated != steps:
            rec["notes"].append("depth 0 but steps %s != generated %s" % (steps, generated))
        return rec

    if measured_proposed is not None:
        rec["proposed"] = measured_proposed
        rec["proposed_source"] = "measured"
        if measured_proposed > 0:
            implied = measured_proposed / float(resolved_width)
            rec["steps_from_measured_proposed"] = round(implied, 4)
            rec["steps_consistent"] = abs(implied - steps) <= max(1.0, 0.02 * steps)
            if not rec["steps_consistent"]:
                rec["notes"].append("proposed/width=%.3f disagrees with generated-accepted=%d "
                                    "(the derivation and the counter disagree; the rate is reported from "
                                    "the counters, the derivation is kept for audit)"
                                    % (implied, steps))
        else:
            rec["steps_consistent"] = None
            rec["notes"].append("draft_proposed_tokens delta is 0 while generated %s and accepted %s: "
                                "a drafter that ran but proposed nothing (proposals may not be counted "
                                "for every row kind); rate refused" % (generated, accepted))
            rec["acceptance"] = None
            rec["tokens_per_step"] = round(generated / float(steps), 4) if steps else None
            return rec
    else:
        rec["proposed"] = resolved_width * steps
        rec["proposed_source"] = "derived"            # schema 2: the reconstruction, labelled as such
        rec["steps_consistent"] = None

    rec["acceptance"] = round(accepted / float(rec["proposed"]), 6)
    rec["acceptance_pct"] = round(100.0 * accepted / float(rec["proposed"]), 3)
    rec["tokens_per_step"] = round(generated / float(steps), 4)
    rec["accepted_per_step"] = round(accepted / float(steps), 4)
    if rec["accepted"] > rec["proposed"]:
        rec["notes"].append("accepted %s exceeds proposed %s — the derivation cannot hold for this pair"
                            % (accepted, rec["proposed"]))
    return rec


def rate_files(before_src, after_src, depth=None, width=None, model=None):
    return rate(fetch(before_src), fetch(after_src), before_src, after_src,
                depth=depth, width=width, model=model)


def _tag(stem):
    """`metrics-b1-A-D32-before` -> the round tag `b1-A-D32` (the `metrics` prefix and the
    before/after suffix are layout; the tag is the round)."""
    if not stem.startswith("metrics"):
        return None
    return stem[len("metrics"):].lstrip("-_.") or None


def find_pairs(window_dir):
    """Every (`before`, `after`) metrics pair in a window directory, as the apu windows lay them out:
    `metrics-<tag>-before.txt` / `metrics-<tag>-after.txt` (also accepts no `.txt` and `_`)."""
    pairs = {}
    for path in sorted(glob.glob(os.path.join(window_dir, "**", "*.*"), recursive=True)):
        base = os.path.basename(path)
        stem, ext = os.path.splitext(base)
        if ext not in (".txt", ".prom", ""):
            continue
        for kind in ("before", "after"):
            for suffix in ("-%s" % kind, "_%s" % kind, ".%s" % kind):
                if not stem.endswith(suffix):
                    continue
                tag = _tag(stem[:-len(suffix)])
                if tag:
                    pairs.setdefault(tag, {})[kind] = path
    return sorted((tag, v["before"], v["after"]) for tag, v in pairs.items()
                  if "before" in v and "after" in v)


# --------------------------------------------------------------------------- rendering

def format_row(rec):
    def s(v, fmt="%s"):
        return "—" if v is None else (fmt % v if isinstance(v, (int, float)) and not isinstance(v, bool)
                                      else str(v))
    src = {"measured": "measured", "derived": "derived*", "absent": "—"}.get(
        rec.get("proposed_source"), "—")
    cols = [
        s(rec.get("model")),
        "d%s/w%s" % (s(rec.get("depth")), s(rec.get("width"))),
        "gen=%s" % s(rec.get("generated")),
        "acc=%s" % s(rec.get("accepted")),
        "steps=%s" % s(rec.get("steps")),
        "proposed=%s(%s)" % (s(rec.get("proposed")), src),
        "rate=%s" % ("—" if rec.get("acceptance_pct") is None
                     else "%.3f%%" % rec["acceptance_pct"]),
        "tok/step=%s" % s(rec.get("tokens_per_step"), "%.4f"),
        "accept/step=%s" % s(rec.get("accepted_per_step"), "%.4f"),
        "batches=%s" % s(rec.get("batches")),
        "req=%s" % s(rec.get("requests")),
    ]
    if rec.get("error"):
        cols.append("ERROR: %s" % rec["error"])
    for note in rec.get("notes", []):
        cols.append("note: %s" % note)
    return "  ".join(cols)


# --------------------------------------------------------------------------- selftest

# The d7 window's stored counts, read out of its committed metrics files. Every number here is the
# counter value in that file (not a remembered one): a pair is (file, generated, accepted, steps,
# proposed, acceptance, tokens_per_step) with the arithmetic exact, so a wrong parse cannot pass by
# rounding. The window itself rendered `tps_step=—` for these rounds (its parser keyed on the metric
# name and lost every `field=` counter — fixed in `apu-d7-width-20261208` commit ee2e3fa), so this
# table is the reconstruction that run should have printed, produced here from its raw dumps.
D7_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "apu-d7-width-20261208",
                      "results", "20261208T202027Z")
D7_WINDOW = "apu-d7-width-20261208"
# tag, depth, width, generated, accepted, steps, proposed, rate, tokens_per_step
D7_EXPECTED = [
    ("b1-A-D32",  3, 4, 266, 106, 160, 640, 106 / 640.0, 266 / 160.0),
    ("b1-A-D132", 3, 4, 266, 114, 152, 608, 114 / 608.0, 266 / 152.0),
    ("b2-B-D32",  7, 8, 266, 108, 158, 1264, 108 / 1264.0, 266 / 158.0),
    ("b2-B-D132", 7, 8, 266, 105, 161, 1288, 105 / 1288.0, 266 / 161.0),
    ("b3-B-D32",  7, 8, 266, 109, 157, 1256, 109 / 1256.0, 266 / 157.0),
    ("b3-B-D132", 7, 8, 266, 96, 170, 1360, 96 / 1360.0, 266 / 170.0),
    ("b4-A-D32",  3, 4, 266, 102, 164, 656, 102 / 656.0, 266 / 164.0),
    ("b4-A-D132", 3, 4, 266, 103, 163, 652, 103 / 652.0, 266 / 163.0),
]
# The ancestor d3-vs-d0 window (20261207). Two things are checked here that the d7 dumps alone cannot:
# the schema-1 d0 arm (proposed counter present and 0 -> acceptance refused, tokens/step exactly 1.0),
# and the d3-rebased arm whose published reconstruction (`docs/LOOPSEER-ASSESSMENT-20261208.md:234`,
# and `apu-d7-width-20261208/analyze.py` PRIOR_RECORDS `d3_tokens_per_step`) is `1.87`.
D3_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "apu-deployed-d3-decode-20261207",
                      "results", "20261207T180901Z")
D3_WINDOW = "apu-deployed-d3-decode-20261207"


class _Results(object):
    def __init__(self):
        self.lines = []
        self.failed = 0

    def check(self, name, cond, detail=""):
        ok = bool(cond)
        if not ok:
            self.failed += 1
        self.lines.append("%s %-66s %s" % ("PASS" if ok else "FAIL", name, detail))

    def dump(self):
        print("\n".join(self.lines))


def _exact(rec, gen, acc, steps, proposed, rate_value, tps):
    return (rec.get("generated") == gen and rec.get("accepted") == acc
            and rec.get("steps") == steps and rec.get("proposed") == proposed
            and rec.get("acceptance") == round(rate_value, 6)
            and rec.get("tokens_per_step") == round(tps, 4))


def selftest():
    r = _Results()

    # 1. the width contract itself, straight from the program's declared range.
    r.check("width_for_depth is depth+1 for every legal depth 0..7",
            all(width_for_depth(d) == d + 1 for d in range(0, 8)),
            " ".join("%d->%d" % (d, width_for_depth(d)) for d in range(0, 8)))
    for bad in (8, 9, -1, 99):
        r.check("depth %s refused (prepare.loom:95)" % bad,
                _raises(bad), "Refuse")

    # 2. the d7 window's dumps: the run whose own report printed `tps_step=—`.
    if not os.path.isdir(D7_DIR):
        r.check("d7 window results present: %s" % D7_DIR, False, "missing directory")
    else:
        pairs = dict((tag, (b, a)) for tag, b, a in find_pairs(D7_DIR))
        r.check("all 8 d7 metric pairs discovered", len(pairs) == 8, "found %d" % len(pairs))
        for tag, depth, width, gen, acc, steps, proposed, rate_value, tps in D7_EXPECTED:
            if tag not in pairs:
                r.check("d7 pair %s" % tag, False, "no before/after files")
                continue
            rec = rate_files(pairs[tag][0], pairs[tag][1], depth=depth)
            r.check("d7 %s (depth %d): gen %d acc %d steps %d proposed %d rate %.3f%% tok/step %.4f"
                    % (tag, depth, gen, acc, steps, proposed, 100 * rate_value, tps),
                    rec.get("width") == width and _exact(rec, gen, acc, steps, proposed,
                                                         rate_value, tps),
                    "proposed_source=%s" % rec.get("proposed_source"))
        # The width table the window produced from these numbers is the answer the speculation lane
        # asked for; the selftest pins both sides of it: the d3 rate, the d7 rate, and the fact that
        # accepted-per-step (accepted/steps) barely moves while the rate halves.
        d3_rate, d7_rate = D7_EXPECTED[0][7], D7_EXPECTED[2][7]
        d3_per_step = D7_EXPECTED[0][4] / float(D7_EXPECTED[0][5])
        d7_per_step = D7_EXPECTED[2][4] / float(D7_EXPECTED[2][5])
        r.check("d7 window: d3 rate %.4f%% vs d7 rate %.4f%% (rate falls with width) while "
                "accepted-per-step moves %.4f -> %.4f (it does not)"
                % (100 * d3_rate, 100 * d7_rate, d3_per_step, d7_per_step),
                abs(d3_rate - 0.165625) < 1e-9 and abs(d7_rate - 0.0854430) < 1e-5
                and D7_EXPECTED[0][5] == 160 and D7_EXPECTED[2][5] == 158,
                "d3 106/640=16.5625%%, d7 108/1264=8.544%%; accept/step %.4f vs %.4f"
                % (d3_per_step, d7_per_step))

    # 3. the ancestor window: the schema-1 d0 arm and the d3 arm whose published figure is 1.87.
    if not os.path.isdir(D3_DIR):
        r.check("ancestor d3 window results present: %s" % D3_DIR, False, "missing directory")
    else:
        pairs = dict((tag, (b, a)) for tag, b, a in find_pairs(D3_DIR))
        r.check("ancestor pairs discovered (deploy + preflight + 4 probes)", len(pairs) >= 4,
                "found %d" % len(pairs))
        if "probe-A-1-D32" in pairs:
            rec = rate_files(pairs["probe-A-1-D32"][0], pairs["probe-A-1-D32"][1], depth=0)
            r.check("d0 arm probe-A-1-D32: gen 145 accepted 0 -> tokens/step 1.0, rate refused "
                    "(no drafter), proposed measured 0",
                    rec.get("generated") == 145 and rec.get("accepted") == 0
                    and rec.get("tokens_per_step") == 1.0 and rec.get("acceptance") is None
                    and rec.get("proposed_measured") == 0, format_row(rec))
        if "probe-B-2-D32" in pairs:
            rec = rate_files(pairs["probe-B-2-D32"][0], pairs["probe-B-2-D32"][1], depth=3)
            # 146->45 = 101 generated, 70->29 = 41 accepted, 60 steps, 240 proposed, 101/60 = 1.6833
            r.check("d3 arm probe-B-2-D32: gen 101 acc 41 steps 60 proposed 240 rate 17.083% "
                    "tok/step 1.6833",
                    _exact(rec, 101, 41, 60, 240, 41 / 240.0, 101 / 60.0), format_row(rec))

    # 4. the reconstruction the two lanes published, reproduced from the counters it cites.
    #    `docs/LOOPSEER-ASSESSMENT-20261208.md:234`: "211 accepted ... 29->240 against 454 generated"
    #    -> 1.87. The same numbers, the same formula, this module.
    fake_before = ('loom_serve_model_output_tokens_total{model="m",kind="text",incarnation="1"} 85\n'
                   'loom_serve_model_observation_total{model="m",kind="text",incarnation="1",'
                   'topic="text",schema="2",field="draft_accepted_inputs",unit="tokens"} 29\n')
    fake_after = ('loom_serve_model_output_tokens_total{model="m",kind="text",incarnation="1"} 539\n'
                  'loom_serve_model_observation_total{model="m",kind="text",incarnation="1",'
                  'topic="text",schema="2",field="draft_accepted_inputs",unit="tokens"} 240\n')
    rec = rate(fake_before, fake_after, "inline:before", "inline:after", depth=3)
    r.check("LoopSeer 1.87 reproduced (454 generated, 211 accepted, 243 steps, 972 proposed)",
            rec.get("generated") == 454 and rec.get("accepted") == 211 and rec.get("steps") == 243
            and rec.get("proposed") == 972 and rec.get("tokens_per_step") == round(454 / 243.0, 4),
            "tok/step %s rate %s%%" % (rec.get("tokens_per_step"), rec.get("acceptance_pct")))

    # 5. the schema-1 path where the denominator exists: use it, and cross-check it against the
    #    derivation instead of trusting either one.
    b1 = ('loom_serve_model_output_tokens_total{model="m",kind="text",incarnation="1"} 100\n'
          'loom_serve_model_observation_total{model="m",kind="text",incarnation="1",topic="text",'
          'schema="1",field="draft_proposed_tokens",unit="tokens"} 200\n'
          'loom_serve_model_observation_total{model="m",kind="text",incarnation="1",topic="text",'
          'schema="1",field="draft_accepted_inputs",unit="tokens"} 50\n')
    a1 = ('loom_serve_model_output_tokens_total{model="m",kind="text",incarnation="1"} 350\n'
          'loom_serve_model_observation_total{model="m",kind="text",incarnation="1",topic="text",'
          'schema="1",field="draft_proposed_tokens",unit="tokens"} 600\n'
          'loom_serve_model_observation_total{model="m",kind="text",incarnation="1",topic="text",'
          'schema="1",field="draft_accepted_inputs",unit="tokens"} 200\n')
    rec = rate(b1, a1, "inline:before", "inline:after", depth=3)
    r.check("schema-1 dump uses the measured denominator (proposed 400, accepted 150 -> 37.5%) and "
            "proposed/width agrees with generated-accepted (both 100)",
            rec.get("proposed_source") == "measured" and rec.get("proposed") == 400
            and rec.get("acceptance_pct") == 37.5 and rec.get("steps") == 100
            and rec.get("steps_consistent") is True, format_row(rec))
    a1_bad = a1.replace('field="draft_proposed_tokens",unit="tokens"} 600',
                        'field="draft_proposed_tokens",unit="tokens"} 1200')
    rec = rate(b1, a1_bad, "inline:before", "inline:after", depth=3)
    r.check("a disagreement between proposed/width (300) and generated-accepted (100) is reported, "
            "not hidden", rec.get("steps_consistent") is False and "disagrees" in " ".join(rec["notes"]),
            "steps_from_measured_proposed=%s" % rec.get("steps_from_measured_proposed"))

    # 6. a restart between the dumps is a refusal, never a negative delta folded into a rate.
    b2 = ('loom_serve_model_output_tokens_total{model="m",kind="text",incarnation="2"} 631\n'
          'loom_serve_model_observation_total{model="m",kind="text",incarnation="2",topic="text",'
          'schema="2",field="draft_accepted_inputs",unit="tokens"} 281\n')
    a2 = ('loom_serve_model_output_tokens_total{model="m",kind="text",incarnation="1"} 90\n'
          'loom_serve_model_observation_total{model="m",kind="text",incarnation="1",topic="text",'
          'schema="2",field="draft_accepted_inputs",unit="tokens"} 58\n')
    rec = rate(b2, a2, "inline:before", "inline:after", depth=3)
    r.check("counters decreasing across a restart refuse the round (no negative delta, no rate)",
            rec.get("delta_is_reset") is True and rec.get("steps") is None
            and rec.get("acceptance") is None, format_row(rec))

    # 7. a `# HELP` line never becomes a value; an absent counter is absent, not 0.
    helpy = ("# HELP loom_serve_model_output_tokens_total Total output tokens\n"
             "# TYPE loom_serve_model_output_tokens_total counter\n")
    r.check("a dump with only HELP/TYPE lines yields no counters and refuses",
            Dump(helpy, "inline").field("x") is None and "x" not in Dump(helpy, "inline").models,
            "no models parsed")
    empty_after = ('loom_serve_model_observation_total{model="m",kind="text",incarnation="1",'
                   'topic="text",schema="2",field="draft_accepted_inputs",unit="tokens"} 5\n')
    no_gen = rate(fake_before, empty_after, "inline:b", "inline:a", depth=3)
    r.check("an after-dump with no output_tokens_total yields an error record, not a 0 rate",
            "generated" in (no_gen.get("error") or "")
            and "output_tokens_total" in (no_gen.get("error") or "")
            and no_gen.get("acceptance") is None
            and no_gen.get("generated") is None,
            no_gen.get("error") or "no error")

    # 8. model resolution: one model is inferred, two models demand --model, and the peer's model is
    #    used when a before-dump carries more than one.
    multi = (fake_after.replace('model="m"', 'model="m"') + "\n"
             + 'loom_serve_model_output_tokens_total{model="other",kind="text",incarnation="1"} 1\n')
    r.check("a multi-model after-dump resolves the before-dump's model",
            rate(fake_before, multi, "b", "a", depth=3).get("model") == "m", "resolved m")
    r.check("--model naming a model that the dump does not carry is a refusal",
            _raises_arg(rate, fake_before, fake_after, "b", "a", None, None, "wrong-model"), "Refuse")
    b5 = fake_before.replace('model="m"', 'model="inkling-apu-pool64-d5-x"')
    a5 = fake_after.replace('model="m"', 'model="inkling-apu-pool64-d5-x"')
    inferred = rate(b5, a5, "b", "a")
    r.check("a model id that names its depth is used when neither --depth nor --width is given",
            inferred.get("depth") == 5 and inferred.get("width") == 6
            and inferred.get("generated") == 454 and inferred.get("steps") == 243,
            "inkling-apu-pool64-d5-x -> depth %s width %s, gen %s steps %s"
            % (inferred.get("depth"), inferred.get("width"), inferred.get("generated"),
               inferred.get("steps")))
    r.check("a silent model id with no --depth is a refusal, not a default depth",
            _raises_arg(rate, fake_before, fake_after, "b", "a"), "Refuse")

    print("\n".join(r.lines))
    print("\nselftest: %s" % ("ALL PASS" if r.failed == 0 else "%d FAILURE(S)" % r.failed))
    print("sources: %s/%s, %s/%s"
          % (D7_WINDOW, os.path.basename(D7_DIR), D3_WINDOW, os.path.basename(D3_DIR)))
    return 0 if r.failed == 0 else 1


def _raises(depth):
    try:
        width_for_depth(depth)
    except Refuse:
        return True
    return False


def _raises_arg(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except Refuse:
        return True
    return False


# --------------------------------------------------------------------------- CLI

def main(argv):
    args = list(argv[1:])
    if not args:
        print(__doc__.strip())
        return 2
    as_json = False
    if args[0] == "--selftest":
        return selftest()
    if args[0] == "--json":
        as_json, args = True, args[1:]
    depth = width = model = None
    window = None
    positional = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--file":
            positional.append(args[i + 1])
            i += 2
            continue
        if a in ("--depth", "--width", "--model", "--window"):
            if i + 1 >= len(args):
                print("acceptance: %s needs a value" % a, file=sys.stderr)
                return 2
            v = args[i + 1]
            if a == "--depth":
                depth = int(v)
            elif a == "--width":
                width = int(v)
            elif a == "--model":
                model = v
            else:
                window = v
            i += 2
            continue
        positional.append(a)
        i += 1

    try:
        if window:
            pairs = find_pairs(window)
            if not pairs:
                print("acceptance: no metrics pairs found under %s" % window, file=sys.stderr)
                return 1
            records = []
            for tag, before, after in pairs:
                rec = rate_files(before, after, depth=depth, width=width, model=model)
                rec["tag"] = tag
                records.append(rec)
            if as_json:
                print(json.dumps(records, indent=1, sort_keys=True))
            else:
                print("# acceptance from %s (%d rounds) — %s" % (window, len(records), DERIVATION))
                for rec in records:
                    print("%-28s %s" % (rec["tag"], format_row(rec)))
            return 0
        if len(positional) == 1:
            dump = fetch(positional[0])
            d = Dump(dump, positional[0])
            if as_json:
                print(json.dumps({m: {"schema": d.schema(m), "incarnation": d.incarnation(m),
                                      "fields": {k: v[1] for k, v in d.models[m]["fields"].items()}}
                                  for m in d.model_names()}, indent=1, sort_keys=True))
            else:
                for m in d.model_names():
                    print("%s schema=%s incarnation=%s" % (m, d.schema(m), d.incarnation(m)))
                    for k, (sch, v) in sorted(d.models[m]["fields"].items()):
                        print("  %-28s %s%s" % (k, v, "" if sch is None else " (schema %s)" % sch))
            return 0
        if len(positional) != 2:
            print("acceptance: give BEFORE AFTER, --window DIR, --file FILE, or --selftest",
                  file=sys.stderr)
            return 2
        rec = rate_files(positional[0], positional[1], depth=depth, width=width, model=model)
    except Refuse as e:
        print("acceptance: REFUSE: %s" % e, file=sys.stderr)
        return 1

    if as_json:
        print(json.dumps(rec, indent=1, sort_keys=True))
    else:
        print(format_row(rec))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
