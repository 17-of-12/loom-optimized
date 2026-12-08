#!/usr/bin/env python3
"""The registered decision rule for apu-d3-exhaustion-20261208.

WHAT THIS WINDOW IS. The **second, different** gate for `draft_depth 3` on strix-play: pool exhaustion
under repeated *distinct* content, not a retention delta. The first registration
(`tools/c2/apu-d3pool-residency-20261208`, prereg sha `980f414e8d61d6eb`, attempt `20261208T110236Z`,
verdict REFUSE R1/R2) stands unedited: its rule set is not imported here and nothing in this file changes
its verdict. `lineage` in the registration states why a second gate is legitimate and why it is not a
loosening; `## 2` of that file is the honest argument.

WHAT THIS FILE IS. The single executable statement of *this* window's rule. It reads
  1. PREREGISTRATION.md in this directory — the registration: every threshold, every gate check id, the
     prompt rule, the failure signatures and the verdict precedence; and
  2. results/<runid>/summary.json — everything the driver measured, and nothing else;
then prints the full rule table and the verdict and writes results/<runid>/analysis.txt atomically.

Nothing is configurable except the summary path (`PG_DOC` may name another registration file, which is how
a simulated run is judged against a captured one): a threshold passed in on the command line is an
unregistered rule. driver.py imports `load_registration`, `shape`, `prompt_for`, `build_gate`,
`base_state`, `peer_peers` and `write_summary` from here instead of keeping second copies — that
duplication is the ancestor's Amend-1 defect class ("a gate table whose thresholds differed from the
registered ones", plus "the registered statistic computed by hand").

  --print-rule                        echo the registration as JSON
  --selftest                          the registration is internally complete; write every synthetic case
                                      through the real write path and read it back
  --dry-run                           selftest + the rendered table for every synthetic case
  analyze.py results/<runid>/summary.json    the real thing

The registered aggregation is `max()` plus a classification, never a mean (trap 20). The selftest greps
this file's own source to prove it.
"""
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PREREG = os.path.join(HERE, "PREREGISTRATION.md")
RESULTS = os.path.join(HERE, "results")
SYNTH_DIR = os.path.join(RESULTS, "synth")
BEGIN = "<!-- REGISTRATION-JSON-BEGIN -->"
END = "<!-- REGISTRATION-JSON-END -->"
SCHEMA = 1

# (case, what it simulates, the verdict the registered rule must give for it)
SYNTHETICS = [
    ("clean", "six distinct-content rounds all answered, committed inside the ceiling, `cached` "
              "plateauing inside the content bound, no guard restart", "ADMIT"),
    ("exhaustion", "the d3 serve answers HTTP 503 'waiting for capacity' from round 4 on and every later "
                   "snapshot reports registration=failed / error.code 8", "REFUSE"),
    ("guard", "every session answered, but loom-pool-guard-apu logged action=restart in round 3", "REFUSE"),
    ("margin", "everything answered, but committed on the d3 process peaked at 52.0 GiB over the "
               "registered 48.0", "REFUSE"),
    ("unbounded", "`cached` grew past the content bound: the pool kept more than the content it served "
                  "could occupy", "REFUSE"),
]


# --------------------------------------------------------------------------- registration and plumbing

def f(x):
    """Strict float: a missing or malformed value is None, never silently 0.0 (the ancestor's Amend-1
    fix, kept — a silent 0.0 turns an unreadable pool number into a passing one)."""
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def doc_path():
    """`PG_DOC` overrides; otherwise this directory's PREREGISTRATION.md. Deliberately not a `--prereg`
    argument: one file per window, and every summary records the sha it was produced against (V6)."""
    return os.environ.get("PG_DOC") or PREREG


def load_registration(path=None):
    """(registration dict, sha256 of the whole file). The sha is what a summary records in
    `prereg_sha256`, so a summary produced against an amended registration is detectable (V6) — which is
    why an amendment is a new section with a new sha and never an edit of a rule."""
    path = path or doc_path()
    if not os.path.exists(path):
        raise ValueError("no registration at %s" % path)
    raw = open(path).read()
    sha = hashlib.sha256(open(path, "rb").read()).hexdigest()
    m = re.search(re.escape(BEGIN) + r"(.*?)" + re.escape(END), raw, re.S)
    if not m:
        raise ValueError("no registration JSON block in %s" % path)
    body = m.group(1).split("```json", 1)[1].rsplit("```", 1)[0]
    reg = json.loads(body)
    if int(reg.get("schema", -1)) != SCHEMA:
        raise ValueError("registration schema %r != %d" % (reg.get("schema"), SCHEMA))
    return reg, sha


def row(rows, rid, status, detail):
    """Append one rule row and return its status, so a rule records and reports in one call."""
    rows.append({"id": rid, "status": status, "detail": detail})
    return status


def write_summary(result_dir, name, doc):
    """The ONE write path for every artefact under results/ — used by the driver, the analyzer and the
    selftest alike. `.tmp` + fsync + rename, so no reader ever sees a half-written file and no synthetic
    case is judged through a route the live run does not use (trap 36: a gate must never judge a file it
    did not write in this invocation)."""
    if not os.path.isdir(result_dir):
        os.makedirs(result_dir, exist_ok=True)
    tmp = os.path.join(result_dir, name + ".tmp")
    payload = doc if isinstance(doc, str) else json.dumps(doc, indent=1, sort_keys=True) + "\n"
    with open(tmp, "w") as fh:
        fh.write(payload)
        fh.flush()
        os.fsync(fh.fileno())
    os.rename(tmp, os.path.join(result_dir, name))
    _point_latest(result_dir)


RUN_DIR = re.compile(r"^\d{8}T\d{6}Z$")


def _point_latest(result_dir):
    """Keep `results/LATEST` pointing at the run directory whose file was just written.

    The ancestor left `/tmp/gate-final.log` behind and a later gate read it as a fresh result (trap 36). The
    same failure exists inside a tool dir — two attempts on one night, and the second has to say which one
    the analysis belongs to — so every write re-points the link, and `results/LATEST` can never disagree
    with the newest attempt. Only timestamped attempt dirs qualify: `results/synth` is a fixture directory,
    not a run, and must not steal the pointer from a real attempt.
    """
    run_dir = os.path.basename(result_dir)
    parent = os.path.dirname(result_dir)
    if not RUN_DIR.match(run_dir) or not os.path.isdir(parent):
        return
    link = os.path.join(parent, "LATEST")
    tmp = link + ".tmp"
    if os.path.islink(link) and os.readlink(link) == run_dir:
        return
    if os.path.islink(link) or os.path.exists(link):
        os.remove(link)
    os.symlink(run_dir, tmp)
    os.replace(tmp, link)


# --------------------------------------------------------------- the registered shape (one home per fact)

def shape(reg):
    """`thresholds` + `measurement` + `measurement.shape` as one dict.

    ROUNDS / SESSIONS_PER_ROUND / TOKENS_PER_SESSION / MAX_COMMITTED_GIB / PLATEAU_TOL_GIB / DEADLINE_MIN
    live in `thresholds`, where every registered number and its derivation lives; the prompt construction
    (base_filler, filler_reps, instruction, max_tokens, per_session_timeout_s, concurrency, endpoint) lives
    in `measurement.shape`. Merging the two is how the driver and the analyzer agree on ONE value instead
    of each keeping a copy.
    """
    out = dict(reg["thresholds"])
    out.update({k: v for k, v in reg["measurement"].items() if k != "shape"})
    out.update(reg["measurement"].get("shape", {}))
    return out


def salt_for(runid, rnd, reg):
    """sha256('<scope>:<runid>:<round>')[:<len>] — a pure function of the registration and the runid.

    `docs/50-OPEN-ITEMS.md` row 16: a deterministic harness sends byte-identical prompts, so the second one
    is served from the prefix cache (the first registration measured 150.9 s cold against 12.5 s warm for
    the same string). A *derived* salt, not a random one, means the analyzer can rebuild every round's
    exact bytes from the summary alone and refuse a round whose hash does not match, or whose salt repeats
    an earlier round's.
    """
    s = reg["measurement"]["salt"]
    src = "%s:%s:%d" % (s["scope"], runid, int(rnd))
    return hashlib.sha256(src.encode()).hexdigest()[: int(s["len"])]


def prompt_for(runid, rnd, reg):
    """The exact prompt string the driver must send for round `rnd`, and the salt it embeds.

    Registered in `measurement.prompt_rule`. The driver sends this string and records its sha256; the
    analyzer recomputes it here, so a driver that sent something else — or sent one round's prompt twice —
    is caught rather than trusted.
    """
    m = reg["measurement"]
    sh = shape(reg)
    salt = salt_for(runid, rnd, reg)
    tag = m["salt"]["template"].format(round=int(rnd), rounds=int(sh["ROUNDS"]), salt=salt)
    text = sh["base_filler"] * int(sh["filler_reps"]) + "\n\n" + tag + " " + sh["instruction"]
    return text, salt


def content_bound_gib(reg):
    """E3's registered bound: every token this window can feed the deck, at the worst registered rate.

    ROUNDS x SESSIONS_PER_ROUND x TOKENS_PER_SESSION x max(MAX_CACHED_BYTES_PER_TOKEN,
    PHYSICAL_CONTENT_BYTES_PER_TOKEN) / 2^30. 7,338 B/token is the first registration's own measured rate
    on this deck at d3; 3,072 B/token is the physical KV layout. The max is derived here so no constant in
    prose can be retuned.
    """
    t = reg["thresholds"]
    toks = int(t["ROUNDS"]) * int(t["SESSIONS_PER_ROUND"]) * int(t["TOKENS_PER_SESSION"])
    rate = max(int(t["MAX_CACHED_BYTES_PER_TOKEN"]), int(t["PHYSICAL_CONTENT_BYTES_PER_TOKEN"]))
    return toks * rate / float(2 ** 30), toks, rate


def classify(series, tol):
    """`flat` (nothing moved) | `jump` (exactly one round moved) | `plateau` (moved, then stopped) |
    `monotonic` (every round still moving) | `mixed`, using PLATEAU_TOL_GIB as the definition of "moved".

    The registered aggregation is max(); this is classification only and no rule consumes it as an
    aggregate. It exists because the brief asks whether the pool plateaus or keeps climbing, and the word
    must be defined in code rather than eyeballed in a report.
    """
    vals = [v for v in series if v is not None]
    if len(vals) < 2:
        return "no-rounds", []
    deltas = [round(vals[i] - vals[i - 1], 6) for i in range(1, len(vals))]
    large = [d > tol for d in deltas]
    if not any(large):
        return "flat", deltas
    if sum(large) == 1 and len(deltas) >= 3:
        return "jump", deltas
    half = (len(deltas) + 1) // 2
    if any(large[:-half]) and not any(large[-half:]):
        return "plateau", deltas
    if all(large):
        return "monotonic", deltas
    return "mixed", deltas


# ------------------------------------------------------- the gate state (shared with the driver)

def peer_peers(ss_text):
    """Parse `ss -tn state established '( sport = :<port> )'` output into peer endpoint strings.

    Rows look like `ESTAB 0 0 192.168.6.143:8402 192.168.6.115:52000`; the header line and any row without
    five fields are skipped, and IPv6 peers keep their brackets until `peer_ips` strips them. Both the raw
    text and the parsed peers are recorded per capture moment, so a peer that appeared mid-run is
    attributable to the moment it was seen instead of being averaged away.

    `ss` prints two header shapes depending on version and options — with a `State` column
    (`State Recv-Q Send-Q ...`) and without one (`Recv-Q Send-Q Local Address:Port Peer Address:Port`).
    Requiring the 5th field to *look* like an endpoint is what keeps a header out of the peer set; the
    first live run on this box parsed the header word `Peer` as a peer and refused its own gate.
    """
    out = []
    for line in str(ss_text or "").splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0] in ("State", "Recv-Q") or "=UNCONN" in line:
            continue
        peer = parts[-1] if len(parts) == 5 else parts[4]
        if not re.match(r"^[0-9A-Fa-f:.%\w]+:\d+$", peer):
            continue                                            # a header cell, not an endpoint
        out.append(peer)
    return out


def peer_ips(peers):
    """The IP part of each peer endpoint ('[::1]:5200' -> '::1', '1.2.3.4:5' -> '1.2.3.4')."""
    ips = set()
    for p in peers or []:
        p = str(p)
        if p.startswith("[") and "]" in p:
            ips.add(p[1:p.index("]")])
        elif ":" in p:
            ips.add(p.rsplit(":", 1)[0])
        else:
            ips.add(p)
    return ips


def base_state(reg):
    """The state dict the gate reads: exactly the registered `gate.state_fields`, every slot empty.

    The driver fills each slot from a live probe. The selftest asserts this set equals the registered list,
    so a driver that probes something else — or forgets one — fails a test instead of shipping a gate with a
    hole in it. A slot left empty makes the check that reads it FAIL: the fail-closed rule the ancestor's
    Amend 1 patched for two fields (`pool_page_faults`, `vram_used_by_service`), generalised here to all of
    them, which is why no check in this file can default a missing measurement into a pass.
    """
    return {
        "hostname": None, "units": {}, "serve_processes": None,
        "serve_unit": None, "serve_unit_raw": None,
        "guard_unit": None, "guard_unit_raw": None,
        "ss_established_raw": None, "ss_established": None, "controller_peer": None,
        "dmesg_gpu_events": None, "vram_raw": None, "vram_used_gib": None, "vram_total_gib": None,
        "serve_tool_sha": None, "live_deck": None, "d0_deck_sha": None, "d3_deck_sha": None,
        "program_sha": None, "models_http": None, "models": None, "status": None, "pool": None,
    }


def _subject(reg):
    """The registered subject block, resolved once instead of re-walked by every check."""
    return reg["subject"]


def _want(actual, expected, name):
    """FAIL when unreadable, FAIL on mismatch, PASS quoting both values."""
    if actual in (None, ""):
        return (False, "%s unreadable (registered %s)" % (name, expected))
    return (actual == expected, "%s=%s%s" % (name, actual,
                                             "" if actual == expected else " != registered %s" % expected))


def _readable(value, fields, name):
    """FAIL unless `value` is a dict carrying every field, and say which are missing."""
    if not isinstance(value, dict):
        return (False, "%s unreadable (%s)" % (name, type(value).__name__))
    missing = [k for k in fields if value.get(k) in (None, "")]
    return (not missing, "%s=%s%s" % (name, json.dumps(value, sort_keys=True)[:170],
                                      "" if not missing else " missing " + ",".join(missing)))


def _readable_fields(st, fields):
    """FAIL unless every named state field is present — used where the evidence is raw text plus the
    numbers parsed from it (vram, dmesg), so an unreadable source cannot pass as a zero."""
    missing = [k for k in fields if st.get(k) is None or st.get(k) == ""]
    return (not missing, json.dumps({k: st.get(k) for k in fields}, sort_keys=True)[:170])


def _hostname(st, reg):
    return _want(st.get("hostname"), reg["host"]["name"], "hostname")


def _units(st, reg):
    want = list(reg["host"]["units"])
    have = st.get("units") or {}
    bad = [u for u in want if have.get(u) != "active"]
    return (bool(have) and not bad,
            "registered %s; observed %s%s" % (",".join(want) or "none",
                                              ",".join(sorted(have)) or "none",
                                              "" if not bad else "; not active: " + ",".join(bad)))


def _serve_processes(st, reg):
    """Exactly one `loom-serve` process: a second server on a held device exits 1 silently (AGENTS §1c),
    so two of them means something else is being served on the card this measurement belongs to."""
    procs = st.get("serve_processes")
    if procs is None:
        return (False, "serve_processes unreadable (want exactly 1)")
    n = len(procs) if isinstance(procs, list) else procs
    return (n == 1, "serve_processes=%s (want exactly 1: one server per device, a second exits 1 silently)"
            % n)


def _unit(st, key, raw_key, name):
    """Judge a systemd unit record: the parsed fields and the raw `systemctl show` text both present."""
    ok, detail = _readable(st.get(key), ("main_pid", "exec_main_start", "n_restarts"), name)
    if ok and not st.get(raw_key):
        return (False, "%s parsed but its raw `systemctl show` output is missing" % name)
    return (ok, detail)


def _serve_unit(st, reg):
    return _unit(st, "serve_unit", "serve_unit_raw", "loom-serve-apu")


def _guard_baseline(st, reg):
    return _unit(st, "guard_unit", "guard_unit_raw", "loom-pool-guard-apu")


def _quiet(st, reg):
    """The peer set the run was licensed by: the registered allow-list plus this controller's own address.

    `ss -tn state established '( sport = :8402 )'` is the only evidence; `controller_peer` comes from
    $SSH_CLIENT (never guessed) and is tolerated because it is the control connection itself. A peer that
    is neither is a co-tenant, and a co-tenant on a shared deck makes every pool number somebody else's.
    The parsed list must also be exactly what the recorded raw output parses to, so a record cannot keep a
    friendly subset of a capture it also stores.
    """
    raw, peers = st.get("ss_established_raw"), st.get("ss_established")
    if raw in (None, "") or peers is None:
        return (False, "ss evidence incomplete (raw %s, parsed %s)"
                % ("present" if raw else "missing", "present" if peers is not None else "missing"))
    if not st.get("controller_peer"):
        return (False, "controller_peer unreadable — the driver reads it from $SSH_CLIENT; guessing it "
                       "would let any peer be excused as \"the controller\"")
    if peers != peer_peers(raw):
        return (False, "ss_established %s is not what the recorded raw ss output parses to (%s): a peer "
                       "was dropped or added between capture and record"
                % (",".join(peers) or "none", ",".join(peer_peers(raw)) or "none"))
    allow = set(reg["host"]["allowed_peers"])
    allow.add(str(st["controller_peer"]).split(":")[0])
    bad = sorted(ip for ip in peer_ips(peers) if ip not in allow)
    return (not bad, "%d established peer(s) on the served port; %d outside the allow-list%s%s"
            % (len(peers), len(bad), "" if not bad else ": ", ", ".join(bad[:3])))


def _models_present(st, reg):
    m = st.get("models")
    if m is None:
        return (False, "models unreadable (http %s)" % st.get("models_http"))
    return (bool(m), "%d model(s) listed (http %s) — HTTP 200 alone is not readiness (trap 25b)"
            % (len(m), st.get("models_http")))


def _model_for_deck(reg, deck):
    s = _subject(reg)
    return {"d0": s["d0_model_id"], "d3": s["d3_model_id"]}.get(deck)


def _models_list_live(st, reg):
    want = _model_for_deck(reg, st.get("live_deck"))
    if want is None:
        return (False, "live deck %r is not a registered deck" % st.get("live_deck"))
    return (want in (st.get("models") or []),
            "live deck %s publishes %s; /v1/models lists %s"
            % (st.get("live_deck"), want, ",".join(st.get("models") or []) or "nothing"))


def _registration_of(st, reg):
    """The registration state of the model this window cares about, read the way the SDK really answers.

    One detail cost the first live run its gate: `/v1/status` answers `{"loom": {...}}` in one build and
    `{"data": [{..., "loom": {...}}, ...]}` (a model list) in another. Reading only the first shape made a
    service that was plainly `ready` read as `unreadable`. The shared reader is here, and the driver uses
    the same function, so the gate and the record can never disagree about what the endpoint said.
    """
    ok, loom = _loom_for_deck(st, reg)
    if not ok:
        return (False, "loom.registration unreadable (%s)" % loom)
    return _want(loom.get("registration"), "ready", "loom.registration")


def _compile_errors_of(st, reg):
    ok, loom = _loom_for_deck(st, reg)
    if not ok:
        return (False, "loom.compilation.errors unreadable (%s)" % loom)
    comp = loom.get("compilation")
    errs = comp.get("errors") if isinstance(comp, dict) else None
    return _want(errs, 0, "loom.compilation.errors")


def _loom_for_deck(st, reg):
    """(ok, loom_record_or_reason) — the record for the live deck's model, else the first one present."""
    want = _model_for_deck(reg, st.get("live_deck"))
    recs = loom_records(st.get("status"))
    if not recs:
        return False, "no loom record in the /v1 status"
    match = [loom for mid, loom in recs if want and mid == want]
    if not match:
        match = [loom for _mid, loom in recs]
    return True, match[0]


def loom_records(status):
    """Every `(model_id, loom)` pair a /v1/status payload carries, in either shipped shape.

    Accepts the decoded object or its JSON text (a captured host state stores whichever the probe got), so
    a reader that used to work on a captured file can fail on a live endpoint purely over the envelope.
    """
    if isinstance(status, str):
        try:
            status = json.loads(status)
        except ValueError:
            return []
    if not isinstance(status, dict):
        return []
    out = []
    if isinstance(status.get("loom"), dict):
        out.append((status.get("id"), status["loom"]))
    for rec in (status.get("data") or []):
        if isinstance(rec, dict) and isinstance(rec.get("loom"), dict):
            out.append((rec.get("id"), rec["loom"]))
    return out


def _guard_watches_live(st, reg):
    """The guard must supervise the process that is actually serving.

    Reading the guard without this check gives a false silence: a guard configured for the d0 model while a
    d3 serve answers would keep reporting the d0 unit and never notice the d3 one, so its log would look
    quiet for a reason unrelated to the deck under test.
    """
    gu = st.get("guard_unit")
    if not isinstance(gu, dict) or gu.get("model") in (None, ""):
        return (False, "guard_unit.model unreadable")
    want = _model_for_deck(reg, st.get("live_deck"))
    if want is None:
        return (False, "live deck %r is not registered" % st.get("live_deck"))
    return (gu.get("model") == want,
            "guard --model=%s; the live deck publishes %s" % (gu.get("model"), want))


def _deck_sha(st, reg, have_key, want_key, label):
    have, want = st.get(have_key), _subject(reg).get(want_key)
    if have in (None, ""):
        return (False, "%s sha unreadable" % label)
    return (have == want, "%s sha %s%s" % (label, str(have)[:16],
                                           "" if have == want else " != registered " + str(want)[:16]))


def _live_deck(st, reg):
    live = st.get("live_deck")
    return (live in ("d0", "d3"),
            "live deck resolves to %s%s" % (live, "" if live in ("d0", "d3") else
                                            " — a box left on an unregistered deck needs its own "
                                            "disposition, not a second swap"))


def _vram_baseline(st, reg):
    """VRAM is read and reported, never used as a pool proxy: on this deck the model's residency is GTT and
    `mem_info_vram_*` reports the 1.0 GiB BAR aperture (docs/50 row 18, trap 43). The check is that the
    registered probe — `host.vram_probe`, the sysfs path through the device's own PCI address rather than a
    rocm-smi index — actually produced both numbers; the 64 GiB pool is read separately in `pool`.
    """
    note = _readable_fields(st, ("vram_raw", "vram_used_gib", "vram_total_gib"))
    if not note[0]:
        return note
    return (True, "vram %.4f/%s GiB via the registered probe (%s); the pool is swap-backed and read "
                  "separately (docs/50 row 18)"
            % (st["vram_used_gib"], st["vram_total_gib"], reg["host"]["vram_probe"]))


def _dmesg_baseline(st, reg):
    return _readable_fields(st, ("dmesg_gpu_events",))


def _pool_baseline(st, reg):
    """The pool the run was sold: same limit, same backing, and a legible registration."""
    p = st.get("pool")
    if not isinstance(p, dict):
        return (False, "pool unreadable (%s)" % type(p).__name__)
    missing = [k for k in reg["measurement"]["snapshot_fields"] if k not in p]
    if missing:
        return (False, "pool record missing %s" % ",".join(missing))
    if f(p.get("limit_gib")) != f(_subject(reg)["pool_limit_gib"]):
        return (False, "pool limit %s != registered %s"
                % (p.get("limit_gib"), _subject(reg)["pool_limit_gib"]))
    return (True, "pool %s (limit %s, registered %s)"
            % (json.dumps({k: p[k] for k in ("ts", "cached_gib", "committed_gib", "limit_gib")},
                          sort_keys=True)[:140], p.get("limit_gib"), _subject(reg)["pool_limit_gib"]))


GATE_IMPL = {
    # check id -> how to judge it from (state, registration). Keyed by exactly the ids in the registered
    # `gate.checks` list — the selftest refuses drift in either direction — so the gate table a run records
    # cannot grow a check with no rule, and no rule can exist without a registered check.
    "HOSTNAME": _hostname,
    "UNITS": _units,
    "SERVE_PROCESSES": _serve_processes,
    "SERVE_UNIT": _serve_unit,
    "GUARD_BASELINE": _guard_baseline,
    "GUARD_MODEL": _guard_watches_live,
    "QUIET": _quiet,
    "MODELS_NON_EMPTY": _models_present,
    "MODELS_LIST_ARM": _models_list_live,
    "REGISTRATION": _registration_of,
    "COMPILE_ERRORS": _compile_errors_of,
    "SERVE_TOOL_SHA": lambda st, reg: _deck_sha(st, reg, "serve_tool_sha", "serve_tool_sha256",
                                                "serve tool"),
    "D0_DECK_SHA": lambda st, reg: _deck_sha(st, reg, "d0_deck_sha", "d0_deck_sha256", "d0 deck"),
    "D3_DECK_SHA": lambda st, reg: _deck_sha(st, reg, "d3_deck_sha", "d3_deck_sha256", "d3 deck"),
    "PROGRAM_SHA": lambda st, reg: _deck_sha(st, reg, "program_sha", "program_sha256", "llm.loom"),
    "LIVE_DECK": _live_deck,
    "VRAM_BASELINE": _vram_baseline,
    "DMESG_BASELINE": _dmesg_baseline,
    "POOL_BASELINE": _pool_baseline,
}


def build_gate(state, reg):
    """(decision, rows) built by iterating the registered checks — the table IS the registration.

    Used by driver.py for the live probe and by the synthetics, so the gate a live run records and the gate
    the analyzer judges come from one function. Any FAIL — including one caused by a missing input field —
    makes the decision REFUSE.
    """
    rows, ok_all = [], True
    for spec in reg["gate"]["checks"]:
        fn = GATE_IMPL.get(spec["id"])
        if fn is None:
            ok_all = False
            rows.append({"id": spec["id"], "status": "FAIL", "rule": spec["rule"],
                         "registered": str(spec.get("registered")),
                         "detail": "registered check with no implementation"})
            continue
        ok, detail = fn(state, reg)
        ok_all = ok_all and ok
        rows.append({"id": spec["id"], "status": "PASS" if ok else "FAIL", "detail": detail,
                     "rule": spec["rule"], "registered": str(spec.get("registered"))})
    return ("PASS" if ok_all else "REFUSE"), rows


REQUIRED_SECTIONS = ("schema", "window", "runid", "started_utc", "ended_utc", "wall_s", "deadline_s",
                     "mode", "url", "prereg_sha256", "gate", "serve", "baseline", "rounds",
                     "peers", "post_restore")
# `gate.state_fields` (checked against `base_state` by the selftest) and `measurement.snapshot_fields`
# (checked against every pool record here) are the registered answers to "what must a run record". These
# two constants are the only other field lists in the file, and they cover the *live structure* the driver
# writes; every field named in the registration is required here too, so no rule can be judged on a summary
# that quietly left the input out.
REQUIRED_SERVE_FIELDS = ("deck", "deck_sha256", "draft_depth", "command", "rc", "attempted_utc",
                         "models", "models_non_empty", "registration", "compile_errors", "error_code",
                         "completion", "probe_ran", "probe_ok", "pool", "pool_raw", "unit", "log",
                         "unreachable", "unreachable_reason", "serve_tool_sha_at_record")
REQUIRED_ROUND_FIELDS = ("round", "salt", "prompt_sha256", "prompt_bytes", "started_utc", "finished_utc",
                         "wall_s", "wall_limit_s", "sessions", "peers_during_raw", "peers_during",
                         "serve_unit", "snapshot", "guard")
REQUIRED_SESSION_FIELDS = ("label", "ok", "http_status", "error", "prompt_tokens", "completion_tokens",
                           "seconds", "content")
REQUIRED_UNIT_FIELDS = ("main_pid", "exec_main_start", "n_restarts", "raw")
REQUIRED_GUARD_FIELDS = ("window_start", "window_end", "action_restart", "action_trim", "action_pin",
                         "state_bad", "error_lines", "ready_samples", "restart_detail", "inline")
REQUIRED_INLINE_FIELDS = ("ok", "unit", "raw", "head")
REQUIRED_RESTORE_FIELDS = ("ok", "rc", "deck", "deck_sha256", "program_sha256", "program_sha_ok",
                           "models", "models_non_empty", "registration", "compile_errors", "error_code",
                           "completion", "completion_contains_391", "probe_ran", "probe_ok", "units",
                           "units_active", "dmesg_gpu_events", "pool", "pool_raw", "unit",
                           "vram_used_gib", "vram_total_gib", "peers_after", "peers_after_raw",
                           "rollback_file", "rollback_sha256", "rollback_note", "log")


def v0_rows(summ, reg):
    """V0 — the summary is well-formed and every field a later rule reads exists. Returns (rows, usable).

    Why a field list and not `.get()` at each use site: a `.get()` default turns a missing measurement into
    a passing one (the ancestor's first Amend, on two fields). And it becomes a *complete* field list: the
    pool-record fields come from the registration itself (`measurement.snapshot_fields`), so adding a field
    to what the window measures automatically adds it to what a run must record.
    A run that ended at a refused pre-flight legitimately has no serve/rounds/post_restore, so those are
    required only when the recorded gate passed.
    """
    snap_fields = list(reg["measurement"]["snapshot_fields"])
    rows = []
    if not isinstance(summ, dict):
        return rows, row(rows, "V0 schema", "FAIL", "summary is %s, not an object"
                         % type(summ).__name__) == "PASS"
    if summ.get("schema") != SCHEMA:
        row(rows, "V0 schema", "FAIL", "summary schema %r != %d" % (summ.get("schema"), SCHEMA))
        return rows, False
    missing = [k for k in REQUIRED_SECTIONS if k not in summ]
    if missing:
        row(rows, "V0 sections", "FAIL", "missing %s" % ",".join(missing))
        return rows, False
    if not isinstance(summ["gate"], dict) or not isinstance(summ["gate"].get("checks"), list):
        row(rows, "V0 gate", "FAIL", "gate is %s with no `checks` array" % type(summ["gate"]).__name__)
        return rows, False
    if summ["gate"].get("decision") not in ("PASS", "REFUSE"):
        row(rows, "V0 gate.decision", "FAIL", "gate decision %r not in {PASS, REFUSE}"
            % summ["gate"].get("decision"))
        return rows, False
    if summ["gate"]["decision"] == "PASS":
        for field in ("serve", "post_restore"):
            if not isinstance(summ.get(field), dict):
                row(rows, "V0 %s" % field, "FAIL", "the gate passed but %s is %s"
                    % (field, type(summ.get(field)).__name__))
                return rows, False
        for field, want in (("serve", REQUIRED_SERVE_FIELDS), ("post_restore", REQUIRED_RESTORE_FIELDS)):
            miss = [k for k in want if k not in summ[field]]
            if miss:
                row(rows, "V0 %s fields" % field, "FAIL", "%s missing %s" % (field, ",".join(miss)))
                return rows, False
    if not isinstance(summ.get("baseline"), dict):
        row(rows, "V0 baseline", "FAIL", "baseline is not an object")
        return rows, False
    miss = [k for k in snap_fields if k not in summ["baseline"]]
    if miss:
        row(rows, "V0 baseline fields", "FAIL", "baseline missing %s" % ",".join(miss))
        return rows, False
    if not isinstance(summ.get("peers"), dict) or \
            any(k not in summ["peers"] for k in ("before", "after", "before_raw", "after_raw")):
        row(rows, "V0 peers", "FAIL", "the peers block needs before/after and before_raw/after_raw")
        return rows, False
    if not isinstance(summ.get("rounds"), list):
        row(rows, "V0 rounds", "FAIL", "rounds is %s, not a list" % type(summ["rounds"]).__name__)
        return rows, False
    for i, r in enumerate(summ["rounds"]):
        if not isinstance(r, dict):
            row(rows, "V0 rounds[%d]" % i, "FAIL", "round %d is not an object" % i)
            return rows, False
        miss = [k for k in REQUIRED_ROUND_FIELDS if k not in r]
        if miss:
            row(rows, "V0 rounds[%d]" % i, "FAIL", "round %s missing %s"
                % (r.get("round", i + 1), ",".join(miss)))
            return rows, False
        for sub, want in (("snapshot", snap_fields), ("serve_unit", REQUIRED_UNIT_FIELDS)):
            miss = [k for k in want if k not in (r.get(sub) or {})]
            if miss:
                row(rows, "V0 rounds[%d].%s" % (i, sub), "FAIL", "round %s %s missing %s"
                    % (r.get("round", i + 1), sub, ",".join(miss)))
                return rows, False
        miss = [k for k in REQUIRED_GUARD_FIELDS if k not in (r.get("guard") or {})]
        if miss:
            row(rows, "V0 rounds[%d].guard" % i, "FAIL", "round %s guard missing %s"
                % (r.get("round", i + 1), ",".join(miss)))
            return rows, False
        miss = [k for k in REQUIRED_INLINE_FIELDS if k not in (r["guard"].get("inline") or {})]
        if miss:
            row(rows, "V0 rounds[%d].guard.inline" % i, "FAIL", "round %s guard.inline missing %s"
                % (r.get("round", i + 1), ",".join(miss)))
            return rows, False
        for j, s in enumerate(r["sessions"]):
            miss = [k for k in REQUIRED_SESSION_FIELDS if k not in (s or {})]
            if miss:
                row(rows, "V0 rounds[%d].sessions[%d]" % (i, j), "FAIL", "round %s session %s missing %s"
                    % (r.get("round", i + 1), (s or {}).get("label", "?"), ",".join(miss)))
                return rows, False
    return rows, row(rows, "V0 schema", "PASS",
                     "schema %d; every registered section and nested field present (%d rounds)"
                     % (SCHEMA, len(summ["rounds"]))) == "PASS"


# --------------------------------------------------------------------------- the rules, in order

def r_v6(summ, reg, sha):
    """V6 — the summary names the registration the analyzer loaded, and names this window."""
    if summ["prereg_sha256"] != sha:
        return row([], "V6 pairing", "FAIL", "summary prereg_sha256 %s != loaded registration %s"
                   % (summ["prereg_sha256"], sha))
    if summ["window"] != reg["window"]:
        return row([], "V6 pairing", "FAIL", "summary window %r != registered %r"
                   % (summ["window"], reg["window"]))
    if summ["mode"] not in ("live", "simulated"):
        return row([], "V6 mode", "FAIL", "mode %r not in {live, simulated}" % summ["mode"])
    if summ["mode"] == "live" and not str(summ["url"]).startswith("http"):
        return row([], "V6 live url", "FAIL", "a live run records no url to have probed")
    return row([], "V6 pairing", "PASS",
               "produced by the registration this analyzer loaded (%s...); mode %s"
               % (sha[:12], summ["mode"]))


def r_gate(rows, summ):
    """G — the recorded pre-flight decision, judged for self-consistency with its own rows."""
    gate = summ["gate"]
    checks = gate["checks"]
    bad = [c for c in checks if not isinstance(c, dict) or "status" not in c or "id" not in c]
    if bad:
        return row(rows, "G gate", "FAIL", "%d malformed gate rows" % len(bad))
    n_fail = len([c for c in checks if c["status"] != "PASS"])
    if gate["decision"] == "PASS" and n_fail:
        return row(rows, "G gate", "FAIL", "decision PASS with %d non-PASS rows" % n_fail)
    if gate["decision"] == "REFUSE" and not n_fail:
        return row(rows, "G gate", "FAIL", "decision REFUSE with 0 failing rows")
    return row(rows, "G gate", "PASS",
               "recorded pre-flight decision %s from %d checks (%d PASS / %d not)"
               % (gate["decision"], len(checks), len(checks) - n_fail, n_fail))


def r_serve(rows, summ, reg):
    """S — the d3 serve the driver recorded: the pinned tool's own result, not a guess about it."""
    if summ["gate"]["decision"] == "REFUSE":
        return row(rows, "S d3 serve", "SKIP", "the gate refused, so no serve was attempted")
    s = summ["serve"]
    if int(s["rc"]) != 0 or s["deck_sha256"] != reg["subject"]["d3_deck_sha256"]:
        return row(rows, "S d3 serve", "FAIL", "serve rc %s and deck sha %s != the registered d3 deck %s"
                   % (s["rc"], s["deck_sha256"], reg["subject"]["d3_deck_sha256"]))
    if int(s["draft_depth"]) != int(reg["subject"]["draft_depth"]):
        return row(rows, "S d3 serve", "FAIL", "serve record draft_depth %s != registered %s"
                   % (s["draft_depth"], reg["subject"]["draft_depth"]))
    if s["serve_tool_sha_at_record"] != reg["subject"]["serve_tool_sha256"]:
        return row(rows, "S d3 serve", "FAIL", "served with tool sha %s != registered %s"
                   % (s["serve_tool_sha_at_record"], reg["subject"]["serve_tool_sha256"]))
    if s["unreachable"]:
        return row(rows, "S d3 serve", "FAIL", "d3 serve unreachable: %s" % str(s["unreachable"])[:160])
    if s["registration"] != "ready":
        return row(rows, "S d3 serve", "FAIL", "registration %s after the serve: the tool's own "
                   "verification failed, which is a refusal of the lever" % s["registration"])
    if f(s["compile_errors"]) != 0.0:
        return row(rows, "S d3 serve", "FAIL", "compile_errors %s after the serve" % s["compile_errors"])
    if not s["models_non_empty"]:
        return row(rows, "S d3 serve", "FAIL", "/v1/models empty after the serve (trap 25b)")
    if s["probe_ran"] and not s["probe_ok"]:
        return row(rows, "S d3 serve", "FAIL", "the d3 serve answered but its completion probe failed")
    return row(rows, "S d3 serve", "PASS",
               "d3 deck %s... served via the pinned tool (rc %s): registration ready, compile_errors 0, "
               "/v1/models non-empty%s"
               % (str(s["deck_sha256"])[:8], s["rc"],
                  "" if not s["probe_ran"] else ", completion probe ok"))


def all_sessions(summ):
    return [(r["round"], s) for r in (summ.get("rounds") or []) for s in (r.get("sessions") or [])]


def signature_of(session):
    """Classify one session result against the registered failure_signatures.E1_terminal_deck_state.

    A 503 / 'waiting for capacity' answer is a *result* — the deck refused, which is E1 — while a timeout
    or a connection reset is a broken measurement (V1). Folding the first into the second is how a gate
    reports an exhaustion as a harness problem and then wonders why nobody believed it.
    """
    if session.get("ok"):
        return None
    text = ("%s %s" % (session.get("error") or "", session.get("content") or "")).lower()
    if str(session.get("http_status")) == "503" or "waiting for capacity" in text:
        return "answered HTTP %s (waiting for capacity)" % session.get("http_status")
    if "capacity" in text:
        return "answered HTTP %s (capacity)" % session.get("http_status")
    if "registration" in text:
        return "answered with a registration failure (http %s)" % session.get("http_status")
    return None


def r_rounds(rows, summ, reg):
    """V1 — round count, the distinctness proof, session completeness and prompt-token fidelity."""
    t = shape(reg)
    want = int(t["ROUNDS"])
    rounds = summ["rounds"]
    if len(rounds) != want:
        return row(rows, "V1 rounds", "FAIL", "%d rounds recorded; the registration requires %d"
                   % (len(rounds), want))
    bad, salts = [], set()
    for r in rounds:
        want_prompt, want_salt = prompt_for(summ["runid"], r["round"], reg)
        if r["salt"] != want_salt:
            bad.append("round %s salt %s != derived %s" % (r["round"], r["salt"], want_salt))
            continue
        if r["prompt_sha256"] != hashlib.sha256(want_prompt.encode()).hexdigest():
            bad.append("round %s prompt_sha256 does not match the registered prompt_rule" % r["round"])
            continue
        if int(r["prompt_bytes"]) != len(want_prompt.encode()):
            bad.append("round %s prompt_bytes %s != the rule's %d"
                       % (r["round"], r["prompt_bytes"], len(want_prompt.encode())))
            continue
        if int(r["wall_limit_s"]) != int(t["per_session_timeout_s"]):
            bad.append("round %s used wall_limit_s %s; registered per_session_timeout_s is %s"
                       % (r["round"], r["wall_limit_s"], t["per_session_timeout_s"]))
            continue
        if len(r["sessions"]) != int(t["SESSIONS_PER_ROUND"]):
            bad.append("round %s has %d sessions; registered sessions_per_round is %s"
                       % (r["round"], len(r["sessions"]), t["SESSIONS_PER_ROUND"]))
            continue
        salts.add(r["salt"])
    if bad:
        return row(rows, "V1 rounds", "FAIL", "; ".join(bad[:4]))
    if len(salts) != want:
        return row(rows, "V1 distinctness", "FAIL", "%d distinct salts for %d rounds (docs/50 row 16)"
                   % (len(salts), want))
    tol = float(t["SESSION_PROMPT_TOKEN_TOLERANCE"])
    cap, broken = [], []
    for rnd, s in all_sessions(summ):
        sig = signature_of(s)
        if s["ok"]:
            pt = f(s["prompt_tokens"])
            if pt is None or abs(pt - t["TOKENS_PER_SESSION"]) > t["TOKENS_PER_SESSION"] * tol:
                broken.append("round %s session %s prompt_tokens %s (want %s +/-%.0f%%)"
                              % (rnd, s["label"], s["prompt_tokens"], t["TOKENS_PER_SESSION"],
                                 tol * 100))
        elif sig:
            cap.append("round %s session %s %s" % (rnd, s["label"], sig))
        else:
            broken.append("round %s session %s failed without a capacity signature: %s"
                          % (rnd, s["label"], str(s["error"])[:70]))
    if broken:
        return row(rows, "V1 sessions", "FAIL", "; ".join(broken[:4]))
    for note in cap[:3]:
        row(rows, "V1 capacity answer", "NOTE", note)
    return row(rows, "V1 sessions", "PASS",
               "%d rounds x %s sessions; every prompt hash matches the registered rule, all %d salts "
               "distinct, every prompt_tokens within %.0f%% of %s%s"
               % (want, t["SESSIONS_PER_ROUND"], want, tol * 100, t["TOKENS_PER_SESSION"],
                  (" (%d capacity answers routed to E1)" % len(cap)) if cap else ""))


def d3_snapshots(summ):
    """[(label, snapshot)] for the d3 process itself: rounds 1..N."""
    return [("round_%s" % r["round"], r["snapshot"]) for r in (summ.get("rounds") or [])]


def all_snapshots(summ):
    """Every registered snapshot moment: `baseline` (the d0 process), the d3 rounds, and `post_restore`.

    The three belong to two processes — pool state belongs to one loom-serve process, so the pre-serve
    reading is the d0 process's and the post-restore one is the restored process's. E1 scans all of them;
    E2 and E3 judge the d3 series plus the post-restore value.
    """
    out = [("baseline", summ.get("baseline"))]
    out.extend(d3_snapshots(summ))
    pr = summ.get("post_restore") or {}
    out.append(("post_restore", pr.get("pool") if isinstance(pr.get("pool"), dict) else None))
    return out


def r_readiness(rows, summ, reg):
    """V2 — every registered moment carries a legible pool and registration reading, and the pool is the
    registered size (a reading from a differently sized pool is not this window's measurement)."""
    bad = []
    for label, s in all_snapshots(summ):
        if not isinstance(s, dict):
            bad.append("%s: no snapshot" % label)
            continue
        if s.get("registration") not in ("ready", "failed"):
            bad.append("%s: registration %r (neither ready nor failed)" % (label, s.get("registration")))
        ce = f(s.get("compile_errors"))
        if ce is not None and ce != 0.0:
            bad.append("%s: compile_errors %s" % (label, s.get("compile_errors")))
        lim = f(s.get("limit_gib"))
        if lim is None or f(s.get("committed_gib")) is None or f(s.get("cached_gib")) is None:
            bad.append("%s: unreadable pool numbers" % label)
        elif abs(lim - float(reg["subject"]["pool_limit_gib"])) > 1e-6:
            bad.append("%s: pool limit %s != registered %s"
                       % (label, lim, reg["subject"]["pool_limit_gib"]))
        if f(s.get("vram_used_gib")) is None:
            bad.append("%s: vram unreadable" % label)
    if bad:
        return row(rows, "V2 readiness", "FAIL", "; ".join(bad[:3]))
    b = summ["baseline"]
    row(rows, "V2 vram", "PASS",
        "baseline vram %s / %s GiB — the 1.0 GiB BAR aperture; the 64 GiB pool is swap-backed and is read "
        "separately (trap 43 / docs/50 row 18)" % (b["vram_used_gib"], b["vram_total_gib"]))
    return row(rows, "V2 readiness", "PASS",
               "all %d registered snapshot moments carry a readable pool and a legible registration "
               "against the registered %s GiB pool"
               % (len(all_snapshots(summ)), reg["subject"]["pool_limit_gib"]))


def r_peers(rows, summ):
    """V3 — contamination, judged against the peer set the run was licensed by at pre-flight."""
    base = set(summ["peers"]["before"])
    seen = set()
    for r in summ["rounds"]:
        seen |= set(r.get("peers_during") or [])
    seen |= set(summ["peers"]["after"])
    bad = sorted(seen - base)
    if bad:
        return row(rows, "V3 contamination", "FAIL",
                   "peers at a capture moment that the pre-flight baseline did not have: %s "
                   "(labelled contaminated, never averaged over)" % ", ".join(bad[:4]))
    return row(rows, "V3 contamination", "PASS",
               "no peer beyond the pre-flight baseline at any of the %d capture moments; baseline %s"
               % (len(summ["rounds"]) + 2, ",".join(sorted(base)) or "none"))


def r_gpu(rows, summ, reg):
    """V4 — a new GPU event voids the run: a fault is a different failure mode (trap 46)."""
    base, final = f(summ["baseline"]["dmesg_gpu_events"]), f(summ["post_restore"]["dmesg_gpu_events"])
    if base is None or final is None:
        return row(rows, "V4 gpu health", "FAIL", "dmesg baseline %r / final %r not both numeric"
                   % (base, final))
    allow = int(reg["thresholds"]["MAX_NEW_DMESG_GPU_EVENTS"])
    if final > base + allow:
        return row(rows, "V4 gpu health", "FAIL",
                   "%.0f -> %.0f dmesg GPU events (+%d over a +%d allowance): a GPU fault is a different "
                   "failure mode (trap 46), so H2 stays open rather than being answered by a crash"
                   % (base, final, final - base, allow))
    return row(rows, "V4 gpu health", "PASS", "%.0f -> %.0f dmesg GPU events (allowance +%d)"
               % (base, final, allow))


def r_deadline(rows, summ, reg):
    """V5 — the hang detector (trap 29/40: a run that can hang is not a run)."""
    limit = int(reg["thresholds"]["DEADLINE_MIN"]) * 60
    if int(summ["deadline_s"]) != limit:
        return row(rows, "V5 deadline", "FAIL", "summary deadline_s %s != registered %d"
                   % (summ["deadline_s"], limit))
    if f(summ["wall_s"]) is None:
        return row(rows, "V5 deadline", "FAIL", "no wall_s")
    if summ["wall_s"] > limit:
        return row(rows, "V5 deadline", "FAIL", "%.0fs against the registered %ds ceiling"
                   % (summ["wall_s"], limit))
    return row(rows, "V5 deadline", "PASS", "%.0fs against the registered %ds ceiling"
               % (summ["wall_s"], limit))


def r_serve_restart(rows, summ):
    """V7 — the serve moved during the run with no guard `action=restart` behind it: a crash.

    Compares the serve record taken at serve time against EVERY round's own unit record. The post-restore
    unit is deliberately not compared: the restore replaces the process by design, and comparing
    pre-serve against post-restore is the ancestor's V7 defect (it called the restore's own restart a
    crash, and the fix — keep a per-round unit record — is kept here).
    """
    base = summ["serve"]["unit"]
    rounds = [r for r in summ["rounds"] if isinstance(r.get("serve_unit"), dict)]
    if not rounds:
        return row(rows, "V7 serve restart", "FAIL", "no round carries a serve_unit record to compare")
    moved = [r["round"] for r in rounds
             if (r["serve_unit"]["main_pid"], r["serve_unit"]["exec_main_start"]) !=
             (base["main_pid"], base["exec_main_start"])]
    restarts = sum(int(r["guard"]["action_restart"] or 0) for r in summ["rounds"])
    if not moved:
        return row(rows, "V7 serve restart", "PASS",
                   "loom-serve-apu unchanged through every round (MainPID %s, started %s, NRestarts %s)"
                   % (base["main_pid"], base["exec_main_start"], base["n_restarts"]))
    if restarts:
        return row(rows, "V7 serve restart", "PASS",
                   "the unit moved in round(s) %s and %d logged guard action=restart entr%s account for "
                   "it (E4 judges that; a guard restart is never scored as a clean hold)"
                   % (",".join(str(x) for x in moved), restarts, "y" if restarts == 1 else "ies"))
    return row(rows, "V7 serve restart", "FAIL",
               "the unit moved in round(s) %s (%s -> %s) with no guard action=restart anywhere: an "
               "unexplained restart is a crash, and a crash is not a pool measurement"
               % (",".join(str(x) for x in moved), base["main_pid"], rounds[0]["serve_unit"]["main_pid"]))


def r_E1(rows, summ, reg):
    """E1 — the terminal deck state. The hypothesis under test, not an incidental health check."""
    serve = summ["serve"]
    sigs = []
    if serve["registration"] == "failed":
        sigs.append("the d3 serve itself reported registration=failed")
    for label, s in all_snapshots(summ):
        if not isinstance(s, dict):
            continue
        if s.get("registration") == "failed":
            sigs.append("%s registration=failed" % label)
        if s.get("error_code") not in (None, ""):
            sigs.append("%s error.code=%s" % (label, s.get("error_code")))
        if label != "post_restore" and not s.get("models_non_empty"):
            sigs.append("%s /v1/models empty" % label)
    for rnd, sess in all_sessions(summ):
        sig = signature_of(sess)
        if sig:
            sigs.append("round %s session %s %s" % (rnd, sess["label"], sig))
    if not sigs:
        return row(rows, "E1 terminal state", "PASS",
                   "no terminal signature anywhere: registration ready and /v1/models non-empty at every "
                   "d3 round and after the restore, no non-null error.code, no 503/waiting-for-capacity")
    return row(rows, "E1 terminal state", "FAIL",
               "; ".join(sigs[:6]) + ("" if len(sigs) <= 6 else " (+%d more)" % (len(sigs) - 6)))


def r_E2(rows, summ, reg):
    """E2 — committed headroom: 48.0 GiB of the registered 64 GiB pool (the registered 16.0 GiB margin)."""
    limit = float(reg["thresholds"]["MAX_COMMITTED_GIB"])
    pool = summ["serve"].get("pool")
    vals = [f(pool["committed_gib"])] if isinstance(pool, dict) else []
    vals += [f((r.get("snapshot") or {}).get("committed_gib")) for r in summ["rounds"]]
    vals = [v for v in vals if v is not None]
    if not vals:
        return row(rows, "E2 committed", "FAIL", "no committed readings on the d3 process")
    mx, margin = max(vals), float(reg["subject"]["pool_limit_gib"]) - limit
    if mx > limit:
        return row(rows, "E2 committed", "FAIL",
                   "max committed %.3f GiB > %.1f (%.1f%% of the %.1f GiB pool; the first registration "
                   "reached 28.785 at d3)"
                   % (mx, limit, mx / float(reg["subject"]["pool_limit_gib"]) * 100.0,
                      reg["subject"]["pool_limit_gib"]))
    return row(rows, "E2 committed", "PASS",
               "max committed %.3f GiB <= %.1f (the registered %.1f GiB margin under the pool; the first "
               "registration's d3 reading was 28.785)" % (mx, limit, margin))


def r_E3(rows, summ, reg):
    """E3 — the eviction question, asked the way the first gate's own data says it must be asked: is the
    pool holding more than the content it served could occupy, and is the series still climbing?"""
    bound, toks, rate = content_bound_gib(reg)
    d3 = [(lab, f((s or {}).get("cached_gib"))) for lab, s in d3_snapshots(summ)]
    vals = [v for _, v in d3 if v is not None]
    if len(vals) != int(reg["thresholds"]["ROUNDS"]):
        return row(rows, "E3 cached", "FAIL", "%d round cached readings, expected %s"
                   % (len(vals), reg["thresholds"]["ROUNDS"]))
    mx = max(vals)
    klass, deltas = classify([f(summ["baseline"]["cached_gib"])] + vals,
                             float(reg["thresholds"]["PLATEAU_TOL_GIB"]))
    pr = summ["post_restore"]
    post = f(pr["pool"].get("cached_gib")) if isinstance(pr.get("pool"), dict) else None
    row(rows, "E3 series", "NOTE",
        "cached %s -> %s; classified `%s` at tol %.2f GiB, deltas %s"
        % (" -> ".join("%.3f" % v for _, v in d3),
           "%.3f after restore" % post if post is not None else "n/a after restore",
           klass, float(reg["thresholds"]["PLATEAU_TOL_GIB"]), ",".join("%+.3f" % d for d in deltas)))
    bad = []
    if mx > bound:
        bad.append("max cached %.3f GiB > the content bound %.3f GiB (%s tokens at %d B/token): the pool "
                   "holds more than the content that produced it can occupy, which is what not evicting "
                   "looks like" % (mx, bound, "{:,}".format(toks), rate))
    if post is not None and post > float(reg["thresholds"]["MAX_POST_RESTORE_GIB"]):
        bad.append("post-restore cached %.3f GiB > %.2f: the d3 state survived the restart"
                   % (post, float(reg["thresholds"]["MAX_POST_RESTORE_GIB"])))
    if bad:
        return row(rows, "E3 cached", "FAIL", "; ".join(bad))
    return row(rows, "E3 cached", "PASS",
               "max cached %.3f GiB <= the content bound %.3f GiB (%s tokens at %d B/token); the d3 "
               "series is `%s`, so the pool stopped adding before it ran out"
               % (mx, bound, "{:,}".format(toks), rate, klass))


def r_guard(rows, summ, reg):
    """E4 + attribution — a guard restart is an observation, not a pass.

    The guard is left enabled (production's supervisor, and its own `--trim-cached-gib 1.0` is the
    mechanism by which this deck returns `cached` to its floor when a server idles — disabling it would
    measure a configuration no deployment runs). Its actions are classified from its own log vocabulary so
    "what the guard did" and "what the deck did" are two readings of one log instead of one number that
    could be either. A **restart** refuses (the deck did not hold the rounds unaided); a **trim** or
    **pin** is normal idle behaviour, counted and printed but never itself a refusal.
    """
    guards = [r["guard"] for r in summ["rounds"]]
    restarts = sum(int(g["action_restart"] or 0) for g in guards)
    logged = sum(1 for g in guards for line in (g.get("restart_detail") or [])
                 if "action=restart" in line)
    trims = sum(int(g["action_trim"] or 0) for g in guards)
    pins = sum(int(g["action_pin"] or 0) for g in guards)
    bad_state = sum(int(g["state_bad"] or 0) for g in guards)
    errors = sum(int(g["error_lines"] or 0) for g in guards)
    samples = sum(int(g["ready_samples"] or 0) for g in guards)
    inline_bad = [r["round"] for r in summ["rounds"] if r["guard"]["inline"].get("ok") is False]
    detail = ("restarts %d (logged %d), trims %d, pins %d, bad-state samples %d, error lines %d, "
              "heartbeat samples %d" % (restarts, logged, trims, pins, bad_state, errors, samples))
    att = "PASS" if logged >= restarts else "FAIL"
    row(rows, "V6 guard attribution", att,
        "every counted action is backed by the guard journal window recorded for that round: %s" % detail)
    if restarts and att == "FAIL":
        return row(rows, "E4 guard", "FAIL",
                   "%d restart(s) counted but only %d logged `action=restart` line(s) back them: the "
                   "count came from a source other than the guard's own log (%s)" % (restarts, logged, _restart_detail(summ)))
    if inline_bad:
        return row(rows, "E4 guard", "FAIL",
                   "loom-pool-guard-apu could not be read from round(s) %s while its journal shows no "
                   "restart: the supervisor this window depends on was unreachable (%s)"
                   % (",".join(str(x) for x in inline_bad), detail))
    if restarts > int(reg["thresholds"]["MAX_GUARD_RESTARTS"]):
        return row(rows, "E4 guard", "FAIL",
                   "%d guard action=restart in the run window (%s): the deck did not hold %s rounds "
                   "unaided — the guard cleared a state this window was measuring. Trims and pins are "
                   "normal idle behaviour and never refuse on their own; a restart is."
                   % (restarts, _restart_detail(summ), reg["thresholds"]["ROUNDS"]))
    return row(rows, "E4 guard", "PASS", "no guard restart in the window; %s" % detail)


def _restart_detail(summ):
    out = []
    for r in summ["rounds"]:
        for line in (r["guard"].get("restart_detail") or []):
            if "action=restart" in line:
                out.append("round %s: %s" % (r["round"], line[:110]))
    return ", ".join(out[:3]) or "no detail recorded"


# --------------------------------------------------------------------------------------- the verdict

VOID_ROWS = ("V0 schema", "V6 pairing", "V1 rounds", "V1 distinctness", "V1 sessions",
             "V2 readiness", "V3 contamination", "V4 gpu health", "V5 deadline", "V7 serve restart")
REFUSE_ROWS = ("G gate", "S d3 serve", "E1 terminal state", "E2 committed", "E3 cached", "E4 guard")


def evaluate(summ, reg, sha):
    """The whole table, then the verdict — the order is the registered `decision_rule.precedence`.

    V0/V6 short-circuit because nothing downstream is meaningful without them, and a refused gate has no
    serve to judge. Once the run itself is admissible, every V-rule and every E-rule is evaluated and
    printed before the verdict is taken — an early-return analyzer hides the rules it never reached, which
    is how a gate reports one failure while four went unjudged.
    """
    rows, usable = v0_rows(summ, reg)
    if not usable:
        return rows, "VOID"
    if r_v6(summ, reg, sha) != "PASS":
        return rows, "VOID"
    if r_gate(rows, summ) == "FAIL":
        return rows, "REFUSE"
    if r_serve(rows, summ, reg) == "FAIL":
        return rows, "REFUSE"
    for rule in (lambda: r_rounds(rows, summ, reg), lambda: r_readiness(rows, summ, reg),
                 lambda: r_peers(rows, summ), lambda: r_gpu(rows, summ, reg),
                 lambda: r_deadline(rows, summ, reg), lambda: r_serve_restart(rows, summ),
                 lambda: r_E1(rows, summ, reg), lambda: r_E2(rows, summ, reg),
                 lambda: r_E3(rows, summ, reg), lambda: r_guard(rows, summ, reg)):
        rule()
    statuses = {}
    for x in rows:
        statuses.setdefault(x["id"], x["status"])
    for rid in VOID_ROWS:
        if statuses.get(rid) == "FAIL":
            return rows, "VOID"
    for rid in REFUSE_ROWS:
        if statuses.get(rid) == "FAIL":
            return rows, "REFUSE"
    return rows, "ADMIT"


def render(rows, verdict, summ, reg, sha):
    t = shape(reg)
    bound, toks, rate = content_bound_gib(reg)
    labels = [" ".join(e.split(":")[0].split()) if ":" in e else e.split("->")[0].strip()
              for e in reg["decision_rule"]["precedence"]]
    out = ["# analysis — %s" % reg["window"],
           "registration sha   %s" % sha,
           "summary runid      %s   mode %s   schema %s"
           % (summ.get("runid"), summ.get("mode"), summ.get("schema")),
           "window             %s -> %s (%.0fs against a %s s ceiling)"
           % (summ.get("started_utc"), summ.get("ended_utc"), f(summ.get("wall_s")) or 0.0,
              summ.get("deadline_s")),
           "registered shape   %s rounds x %s sessions x %s tokens x %s completions"
           % (t["ROUNDS"], t["SESSIONS_PER_ROUND"], t["TOKENS_PER_SESSION"], t["max_tokens"]),
           "registered bound   %.3f GiB cached = %s tokens x %d B/token"
           % (bound, "{:,}".format(toks), rate),
           "precedence         %s" % " -> ".join(labels),
           "", "## rules"]
    for r in rows:
        out.append("%-28s %-5s %s" % (r["id"], r["status"], r["detail"]))
    if summ.get("rounds"):
        out.extend(["", "## rounds",
                    "rd  salt          prompt_bytes  wall_s  peers  registration  committed  cached   "
                    "serve_pid  guard r/t/p"])
        for r in summ["rounds"]:
            s, g, u = r["snapshot"], r["guard"], r["serve_unit"]
            out.append("%-3s %-13s %-13s %-7s %-6s %-13s %-10s %-8s %-10s %s/%s/%s"
                       % (r["round"], str(r["salt"])[:12], r["prompt_bytes"], r["wall_s"],
                          len(r.get("peers_during") or []), s["registration"], s["committed_gib"],
                          s["cached_gib"], u["main_pid"], g["action_restart"], g["action_trim"],
                          g["action_pin"]))
        pr = summ["post_restore"]
        out.extend(["", "post_restore: ok=%s rc=%s deck_sha=%s... registration=%s models_non_empty=%s "
                    "completion_391=%s units_active=%s dmesg=%s pool=%s vram=%s/%s rollback=%s"
                    % (pr.get("ok"), pr.get("rc"), str(pr.get("deck_sha256"))[:8],
                       pr.get("registration"), pr.get("models_non_empty"),
                       pr.get("completion_contains_391"), pr.get("units_active"),
                       pr.get("dmesg_gpu_events"), json.dumps(pr.get("pool"), sort_keys=True)[:120],
                       pr.get("vram_used_gib"), pr.get("vram_total_gib"),
                       str(pr.get("rollback_file"))[-44:])])
    out.extend(["", "VERDICT: %s" % verdict])
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------------------ synthetic cases

SYNTH_RUNID = {"clean": "20261208T000000Z", "exhaustion": "20261208T000001Z",
               "guard": "20261208T000002Z", "margin": "20261208T000003Z",
               "unbounded": "20261208T000004Z"}


def mk_snapshot(reg, **over):
    """One pool snapshot record: every registered `measurement.snapshot_field`, defaults filled, `over`
    winning. Every snapshot in every synthetic case is built here, so a case cannot be judged on a record
    the live driver would not produce, and adding a field to the registration cannot leave a synthetic
    summary short of it (V0 would then fail the fixture rather than the rule being tested).
    """
    s = reg["subject"]
    base = {"ts": None, "cached_gib": 0.0, "committed_gib": 0.0, "limit_gib": s["pool_limit_gib"],
            "reserved_gib": 0.0, "peak_gib": 0.0, "pending_gib": 0.0, "pool_backing": s["pool_backing"],
            "registration": "ready", "compile_errors": 0, "error_code": None, "models_non_empty": True,
            "vram_used_gib": 0.5094, "vram_total_gib": 1.0, "dmesg_gpu_events": 0}
    base.update(over)
    return base


def synth_state(reg):
    """A gate state that passes every registered check, built from the registration itself.

    Used by the synthetics so that a simulated case cannot pass by carrying a lucky captured state; the
    live driver fills the same dict — the registered `gate.state_fields`, nothing more — from real probes.
    """
    s, h = reg["subject"], reg["host"]
    st = base_state(reg)
    st.update({
        "hostname": h["name"],
        "units": dict((u, "active") for u in h["units"]),
        "serve_processes": ["4001 loom-serve-apu"],
        "serve_unit": {"main_pid": "4001", "exec_main_start": "2026-12-08T00:00:00Z", "n_restarts": "0"},
        "serve_unit_raw": "MainPID=4001\nExecMainStartTimestamp=2026-12-08T00:00:00Z\n\n",
        "guard_unit": {"main_pid": "900", "exec_main_start": "2026-12-01T00:00:00Z", "n_restarts": "0",
                       "model": s["d0_model_id"]},
        "guard_unit_raw": "MainPID=900\nExecMainStartTimestamp=2026-12-01T00:00:00Z\n\n",
        "ss_established_raw": "State Recv-Q Send-Q Local Address:Port Peer Address:Port\n"
                              "ESTAB 0 0 127.0.0.1:8402 127.0.0.1:5200\n",
        "ss_established": ["127.0.0.1:5200"],
        "controller_peer": "127.0.0.1",
        "models_http": 200, "models": [s["d0_model_id"]],
        "status": {"loom": {"registration": "ready", "compilation": {"errors": 0}}},
        "pool": mk_snapshot(reg, ts="2026-12-08T00:00:00Z", cached_gib=0.013943, committed_gib=16.9),
        "serve_tool_sha": s["serve_tool_sha256"], "d0_deck_sha": s["d0_deck_sha256"],
        "d3_deck_sha": s["d3_deck_sha256"], "program_sha": s["program_sha256"], "live_deck": "d0",
        "vram_raw": "545288192\n1073741824\n", "vram_used_gib": 0.5094, "vram_total_gib": 1.0,
        "dmesg_gpu_events": 0,
    })
    return st


def synth_summary(case, reg, sha):
    """Build one case's summary from the registration alone (round count, salts, prompt hashes, deck shas,
    pool size) and write it through the driver's own write path.

    The cases differ ONLY in the quantities the rules judge; everything else is generated, so a case
    cannot pass by carrying a lucky constant and no case is judged through a route a live run does not use.
    """
    t = shape(reg)
    n = int(t["ROUNDS"])
    runid = SYNTH_RUNID[case]
    series = {"clean": [0.039, 3.282, 3.282, 3.283, 3.283, 3.283],
              "exhaustion": [0.039, 3.282, 3.283, 3.283, 3.283, 3.283],
              "guard": [0.039, 3.282, 3.283, 3.283, 3.283, 3.283],
              "margin": [0.039, 3.282, 3.283, 3.283, 3.283, 3.283],
              "unbounded": [1.969, 3.938, 5.906, 7.875, 9.844, 11.813]}[case]
    committed = {"margin": [28.785, 33.11, 38.44, 44.01, 52.0, 52.0]}.get(case, [28.785] * n)
    dead = case == "exhaustion"                       # the deck stops answering from round 4 on
    state = synth_state(reg)
    rounds = []
    for rnd in range(1, n + 1):
        text, salt = prompt_for(runid, rnd, reg)
        dead_now = dead and rnd >= 4
        restarted = case == "guard" and rnd >= 3
        # a round's serve unit record is the process that answered: identical to the serve record until the
        # guard restarts it, different from then on — V7's whole job is to notice those two disagreeing
        unit = ({"main_pid": "4002", "exec_main_start": "2026-12-08T00:%02d:00Z" % (rnd * 3),
                 "n_restarts": "1"} if restarted else state["serve_unit"])
        sessions = []
        for i in range(int(t["SESSIONS_PER_ROUND"])):
            if dead_now:
                sessions.append({"label": "r%ds%d" % (rnd, i + 1), "ok": False, "http_status": 503,
                                 "error": "HTTP 503 Service Unavailable",
                                 "content": "model residency is waiting for capacity",
                                 "prompt_tokens": None, "completion_tokens": 0, "seconds": 0.4})
            else:
                sessions.append({"label": "r%ds%d" % (rnd, i + 1), "ok": True, "http_status": 200,
                                 "error": None,
                                 "content": "choices[0].message.content",
                                 "prompt_tokens": int(t["TOKENS_PER_SESSION"]),
                                 "completion_tokens": int(t["max_tokens"]), "seconds": 150.9})
        rounds.append({
            "round": rnd, "salt": salt,
            "prompt_sha256": hashlib.sha256(text.encode()).hexdigest(),
            "prompt_bytes": len(text.encode()),
            "started_utc": "2026-12-08T00:%02d:00Z" % (rnd * 3),
            "finished_utc": "2026-12-08T00:%02d:30Z" % (rnd * 3),
            "wall_s": 150.9 if not dead_now else 1.8,
            "wall_limit_s": int(t["per_session_timeout_s"]),
            "sessions": sessions,
            "peers_during_raw": "State Recv-Q Send-Q 127.0.0.1:8402 127.0.0.1:5200\n",
            "peers_during": ["127.0.0.1:5200"],
            "serve_unit": dict(unit, raw="MainPID=%s\n" % unit["main_pid"]),
            "snapshot": mk_snapshot(reg, ts="2026-12-08T00:%02d:30Z" % (rnd * 3),
                                    cached_gib=series[rnd - 1], committed_gib=committed[rnd - 1],
                                    registration="failed" if dead_now else "ready",
                                    error_code=8 if dead_now else None,
                                    models_non_empty=not dead_now),
            "guard": {"window_start": "2026-12-08T00:%02d:00Z" % (rnd * 3),
                      "window_end": "2026-12-08T00:%02d:30Z" % (rnd * 3),
                      "action_restart": 1 if (case == "guard" and rnd == 3) else 0,
                      "action_trim": 0, "action_pin": 1, "state_bad": 0, "error_lines": 0,
                      "ready_samples": 3,
                      "restart_detail": (["Dec 08 00:%02d:00 strix-play loom-pool-guard-apu[900]: "
                                          "action=restart unit=loom-serve-apu" % (rnd * 3)]
                                         if (case == "guard" and rnd == 3) else []),
                      "inline": {"ok": True, "unit": "loom-pool-guard-apu", "head": "ActiveState=active",
                                 "raw": "ActiveState=active\nMainPID=900\n"}},
        })
    served_pool = mk_snapshot(reg, ts="2026-12-08T00:00:20Z", cached_gib=series[0],
                              committed_gib=committed[0], registration="failed" if dead else "ready",
                              error_code=8 if dead else None, models_non_empty=not dead)
    decision, checks = build_gate(state, reg)
    return {
        "schema": SCHEMA, "window": reg["window"], "runid": runid,
        "started_utc": "2026-12-08T00:00:00Z", "ended_utc": "2026-12-08T01:30:00Z",
        "wall_s": 5400.0, "deadline_s": int(reg["thresholds"]["DEADLINE_MIN"]) * 60,
        "mode": "simulated", "url": reg["host"]["url"], "prereg_sha256": sha,
        "gate": {"decision": decision, "checks": checks, "state": state},
        "serve": {"deck": reg["subject"]["d3_deck"], "deck_sha256": reg["subject"]["d3_deck_sha256"],
                  "draft_depth": int(reg["subject"]["draft_depth"]),
                  "command": "sudo -n %s %s %s %s %s"
                             % (reg["subject"]["serve_tool"], reg["subject"]["d3_deck"],
                                reg["subject"]["d3_model_id"], reg["subject"]["memory_bytes"],
                                reg["window"]),
                  "rc": 0, "attempted_utc": "2026-12-08T00:00:20Z",
                  "models": [reg["subject"]["d3_model_id"]], "models_non_empty": not dead,
                  "registration": "failed" if dead else "ready", "compile_errors": 0,
                  "error_code": 8 if dead else None, "completion": "the answer is 391",
                  "probe_ran": True, "probe_ok": not dead, "pool": served_pool,
                  "pool_raw": "{\"server\":{\"resources\":{\"pools\":[{\"retained_bytes\":...}]}}}",
                  "unit": dict(state["serve_unit"], raw=state["serve_unit_raw"]),
                  "log": "logs/serve-d3.log", "unreachable": None,
                  "unreachable_reason": None,
                  "serve_tool_sha_at_record": reg["subject"]["serve_tool_sha256"]},
        "baseline": dict(state["pool"], ts="2026-12-08T00:00:00Z"),
        "rounds": rounds,
        "peers": {"before": ["127.0.0.1:5200"], "after": ["127.0.0.1:5200"],
                  "before_raw": state["ss_established_raw"], "after_raw": state["ss_established_raw"]},
        "post_restore": {"ok": True, "rc": 0, "deck": reg["subject"]["d0_deck"],
                         "deck_sha256": reg["subject"]["d0_deck_sha256"],
                         "program_sha256": reg["subject"]["program_sha256"], "program_sha_ok": True,
                         "models": [reg["subject"]["d0_model_id"]], "models_non_empty": True,
                         "registration": "failed" if dead else "ready", "compile_errors": 0,
                         "error_code": 8 if dead else None, "completion": "the answer is 391",
                         "completion_contains_391": True, "probe_ran": True, "probe_ok": True,
                         "units": {"loom-serve-apu": "active", "loom-pool-guard-apu": "active"},
                         "units_active": True, "dmesg_gpu_events": 0,
                         "pool": mk_snapshot(reg, ts="2026-12-08T01:29:00Z", cached_gib=0.013943,
                                             committed_gib=16.9,
                                             registration="failed" if dead else "ready",
                                             error_code=8 if dead else None, models_non_empty=True),
                         "pool_raw": "{\"server\":{\"resources\":{\"pools\":[{\"retained_bytes\":...}]}}}",
                         "unit": {"main_pid": "4100", "exec_main_start": "2026-12-08T01:29:00Z",
                                  "n_restarts": "0", "raw": "MainPID=4100\n"},
                         "vram_used_gib": 0.5094, "vram_total_gib": 1.0,
                         "peers_after": ["127.0.0.1:5200"], "peers_after_raw": state["ss_established_raw"],
                         "rollback_file": "/home/austinsr/deploy/loom-serve-apu.drop-in.d3x",
                         "rollback_sha256": "0" * 64, "rollback_note": "synthetic case",
                         "log": "logs/restore.log"},
    }


def write_synthetics(reg, sha):
    """Write every synthetic case through the same atomic path a live run uses, and read each back."""
    out = {}
    for case, _desc, _want in SYNTHETICS:
        summ = synth_summary(case, reg, sha)
        write_summary(SYNTH_DIR, "%s.summary.json" % case, summ)
        out[case] = json.load(open(os.path.join(SYNTH_DIR, "%s.summary.json" % case)))
    return out


# ----------------------------------------------------------------------------------- selftest and CLI

def selftest():
    """Prove the registration is internally complete, then write and read back every case the real way.

    No threshold can be defaulted, no gate check can be implemented without being registered (or registered
    without being implemented), and no case can be judged from a summary that was never written.
    """
    failures = []
    try:
        reg, sha = load_registration()
    except Exception as exc:                         # noqa: BLE001 — a broken registration IS the failure
        print("FAIL registration: %s" % exc)
        return 1
    for key in reg["thresholds"]:
        if not reg["threshold_derivations"].get(key):
            failures.append("threshold %s has no derivation" % key)
    code = open(os.path.join(HERE, "analyze.py")).read().split('"""', 2)[2]
    if set(base_state(reg)) != set(reg["gate"]["state_fields"]):
        failures.append("base_state fields != registered gate.state_fields: %s"
                        % sorted(set(base_state(reg)) ^ set(reg["gate"]["state_fields"])))
    if re.search(r"\bmean\(|\baverage\(|\bmedian\(|statistics\.", code):
        failures.append("the analyzer computes a mean/average/median; the registered aggregation is max() "
                        "plus a classification")
    if set(reg["gate"]) != {"purpose", "state_fields", "state_source", "checks"}:
        failures.append("gate schema drift: %s" % sorted(reg["gate"]))
    ids = [c["id"] for c in reg["gate"]["checks"]]
    if len(ids) != len(set(ids)):
        failures.append("duplicate gate check ids")
    missing = [i for i in ids if i not in GATE_IMPL]
    orphan = [i for i in GATE_IMPL if i not in ids]
    if missing:
        failures.append("registered checks with no implementation: %s" % ",".join(missing))
    if orphan:
        failures.append("implementations with no registered check: %s" % ",".join(orphan))
    # every field a check claims to read must exist in the state the driver fills, or the check is a
    # placeholder that will read None forever (the ancestor's Amend-1 class of hole)
    unread = sorted({fld for c in reg["gate"]["checks"] for fld in c.get("reads", [])
                     if fld not in reg["gate"]["state_fields"]})
    if unread:
        failures.append("checks read fields that are not registered state_fields: %s" % ",".join(unread))
    want_sigs = {"E1_terminal_deck_state", "E2_committed_over_ceiling", "E3_cached_over_content_bound",
                 "E4_guard_intervention", "V4_gpu_health", "V7_unexplained_serve_restart"}
    if set(reg["failure_signatures"]) != want_sigs:
        failures.append("failure_signatures keys drift: %s" % sorted(reg["failure_signatures"]))
    # every row id the verdict consults must be produced by a rule function that exists
    produced = set(VOID_ROWS) | set(REFUSE_ROWS)
    if "V0 schema" not in produced or "E4 guard" not in produced:
        failures.append("verdict row lists are inconsistent")
    # the prompt builder: pure, distinct per round and per runid, and byte-exact against the shape
    text, salt = prompt_for("RUNX", 1, reg)
    if (text, salt) != prompt_for("RUNX", 1, reg):
        failures.append("prompt_for is not deterministic")
    filler = reg["measurement"]["shape"]["base_filler"]
    reps = int(reg["measurement"]["shape"]["filler_reps"])
    if not text.startswith(filler * reps):
        failures.append("the round prompt does not start with base_filler x filler_reps (%d bytes)"
                        % len(filler) * reps)
    rounds = int(reg["thresholds"]["ROUNDS"])
    if len({prompt_for("RUNX", r, reg)[1] for r in range(1, rounds + 1)}) != rounds:
        failures.append("round salts are not distinct")
    if len({prompt_for("RUNX", r, reg)[0] for r in range(1, rounds + 1)}) != rounds:
        failures.append("round prompts are not distinct")
    if len({prompt_for("RUNY", r, reg)[1] for r in (1, 2)}) != 2:
        failures.append("salts do not differ between runids (two runs of the same shape would share "
                        "prompts and be served from cache)")
    # the gate builder: a complete state passes, an unreadable field fails closed, a wrong sha refuses
    state = synth_state(reg)
    decision, checks = build_gate(state, reg)
    if decision != "PASS":
        failures.append("a complete gate state refused: %s"
                        % [c["detail"] for c in checks if c["status"] != "PASS"][:3])
    for field in ("guard_unit", "serve_unit", "pool", "models", "status", "ss_established",
                  "vram_raw", "dmesg_gpu_events", "hostname", "units", "serve_processes",
                  "controller_peer", "serve_tool_sha", "live_deck", "ss_established_raw"):
        hollow = dict(state, **{field: None})
        if field == "live_deck":
            hollow[field] = "unregistered-deck"
        if build_gate(hollow, reg)[0] != "REFUSE":
            failures.append("an unreadable %s passed the gate instead of failing closed" % field)
    wrong = dict(state)
    wrong["serve_tool_sha"] = "0" * 64
    if build_gate(wrong, reg)[0] != "REFUSE":
        failures.append("a wrong serve-tool sha passed the gate")
    foreign = dict(state)
    foreign["ss_established"] = ["127.0.0.1:5200", "10.0.0.9:44012"]
    if build_gate(foreign, reg)[0] != "REFUSE":
        failures.append("a foreign established peer passed the QUIET check")
    written = write_synthetics(reg, sha)
    for case, _desc, _want in SYNTHETICS:
        if written[case].get("runid") != SYNTH_RUNID[case]:
            failures.append("%s: read back a different runid than was written" % case)
        if written[case].get("prereg_sha256") != sha:
            failures.append("%s: read back a different prereg_sha256 than was written" % case)
    attempts = sorted(d for d in os.listdir(RESULTS)
                      if os.path.isdir(os.path.join(RESULTS, d)) and RUN_DIR.match(d))
    if attempts and (not os.path.islink(os.path.join(RESULTS, "LATEST")) or
                     os.path.realpath(os.path.join(RESULTS, "LATEST")) !=
                     os.path.realpath(os.path.join(RESULTS, attempts[-1]))):
        failures.append("results/LATEST does not point at the newest attempt %s (trap 36: an analysis must "
                        "never be able to attach itself to the wrong run)" % attempts[-1])
    if failures:
        for i in failures:
            print("FAIL", i)
        return 1
    print("selftest OK")
    return 0


def dry_run():
    """The full table for every case, rendered exactly as a live run renders it, plus the expected verdict."""
    rc = selftest()
    if rc:
        return rc
    reg, sha = load_registration()
    bad = 0
    for case, desc, want in SYNTHETICS:
        summ = json.load(open(os.path.join(SYNTH_DIR, "%s.summary.json" % case)))
        rows, verdict = evaluate(summ, reg, sha)
        text = render(rows, verdict, summ, reg, sha)
        write_summary(SYNTH_DIR, "%s.analysis.txt" % case, text)
        ok = verdict == want
        bad += 0 if ok else 1
        print("=== %-11s want %-6s got %-6s %s" % (case, want, verdict, "" if ok else "  <-- MISMATCH"))
        print(text)
    return 1 if bad else 0


def main(argv):
    if argv and argv[0] == "--print-rule":
        reg, _sha = load_registration()
        print(json.dumps(reg, indent=1, sort_keys=True))
        return 0
    if argv and argv[0] == "--selftest":
        return selftest()
    if argv and argv[0] == "--dry-run":
        return dry_run()
    if not argv:
        print("usage: analyze.py [--print-rule|--selftest|--dry-run] [results/<runid>/summary.json]",
              file=sys.stderr)
        return 2
    path = os.path.abspath(argv[0])
    result_dir = os.path.dirname(path)
    # Which registration this summary belongs to: PG_DOC wins (the same precedence load_registration uses
    # everywhere else), otherwise walk up from the summary until a PREREGISTRATION.md is found. Guessing a
    # fixed depth broke on the results/<runid>/summary.json layout, which is three levels below the window.
    reg_path = os.environ.get("PG_DOC")
    if reg_path and not os.path.exists(reg_path):
        print("ERROR: PG_DOC=%s does not exist" % reg_path, file=sys.stderr)
        return 2
    if not reg_path:
        walk = result_dir
        for _ in range(8):
            cand = os.path.join(walk, "PREREGISTRATION.md")
            if os.path.exists(cand):
                reg_path = cand
                break
            walk = os.path.dirname(walk)
    if not reg_path:
        print("ERROR: no PREREGISTRATION.md above %s (and PG_DOC unset)" % result_dir, file=sys.stderr)
        return 2
    reg, sha = load_registration(reg_path)
    summary = json.load(open(path))
    rows, verdict = evaluate(summary, reg, sha)
    text = render(rows, verdict, summary, reg, sha)
    print(text)
    write_summary(result_dir, "analysis.txt", text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
