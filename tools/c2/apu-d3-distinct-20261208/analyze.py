#!/usr/bin/env python3
"""The registered decision rule for apu-d3-distinct-20261208 — the THIRD `draft_depth 3` gate.

WHAT THIS WINDOW IS. The third registration against the same deck, and the only one of the three that
actually measures the hypothesis the second one registered. `## 1` of PREREGISTRATION.md states the question
(does `cached` grow per genuinely distinct round, plateau, or jump, and does the deck survive it?) and
`lineage` states what it does not do: it does not amend, relax, reinterpret or re-open
`tools/c2/apu-d3pool-residency-20261208` (prereg sha `980f414e8d61d6eb`, REFUSE) or
`tools/c2/apu-d3-exhaustion-20261208` (prereg sha `de96af247ee8f081`, ADMIT). The second one's record is
defective in a specific, documented way — the salt sat at the END of a 225,076-byte filler, so rounds 2-6
were prefix-cache hits (151.7 s then 13.8 s in all five attempt directories) and its 3.327492 GiB plateau is
the cache holding ONE round's KV — and `V8` below is the rule that makes that shape of run impossible to
score as a pass.

WHAT THIS FILE IS. The single executable statement of *this* window's rule. It reads
  1. PREREGISTRATION.md here — every threshold, every gate check id, the prompt rule, the snapshot moments,
     the failure signatures and the verdict precedence; and
  2. results/<runid>/summary.json — everything the driver measured, and nothing else;
then prints the full rule table and the verdict and writes results/<runid>/analysis.txt atomically.

Nothing is configurable except the summary path (`PG_DOC` may name another registration file, which is how a
simulated run is judged against a captured one): a threshold passed in on the command line is an
unregistered rule. driver.py imports `load_registration`, `shape`, `derived`, `salt_for`, `prompt_for`,
`serve_command`, `build_gate`, `base_state`, `peer_peers`, `loom_records`, `vram_from` and `write_summary`
from here instead of keeping second copies — that duplication is the ancestor's "a gate table whose
thresholds differed from the registered ones" defect class, and hand-computing a registered statistic is
trap 20.

  --print-rule                    echo the registration as JSON
  --selftest                      the registration is internally complete; write every synthetic case
                                  through the real write path and read it back
  --dry-run                       selftest + the rendered table for every synthetic case
  analyze.py results/<runid>/summary.json     the real thing

THE ONE DERIVATION CHAIN (AGENTS §9b: derive, do not type). Every number the rules compare against is
computed in `derived()` from the registered raw inputs in `thresholds` and printed in the report header, so
no constant can be retuned without changing the registration:
    max_cached_bytes_per_token      = max(MEASURED_CACHE_GIB_PER_DOCUMENT_SET x 2^30 / MEASURED_DOC_TOKENS,
                                          PHYSICAL_CONTENT_BYTES_PER_TOKEN)
    e3_bound_gib                    = ROUNDS x MEASURED_CACHE_GIB_PER_DOCUMENT_SET
    per_round_committed_gib         = OBSERVED_D3_ROUND_COMMITTED_GIB - AT_REST_D3_COMMITTED_GIB
    projection_full_accumulation    = AT_REST_D3_COMMITTED_GIB + ROUNDS x per_round_committed_gib
Every multi-round quantity the rules use is `max()` plus a classification; --selftest greps this file's own
source to prove no mean/average/median exists (trap 20).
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
    ("clean", "four cold distinct-content rounds, every session reporting cached_tokens 0, committed "
              "flat at the registered 28.847 GiB, cached growing exactly one document set per round to "
              "the registered bound", "ADMIT"),
    ("warm", "the shape registration 2 actually recorded: round 1 cold, rounds 2-4 served from the "
             "prefix cache (cached_tokens 60,043, wall 13.8 s) — V8 voids it", "VOID"),
    ("exhaustion", "rounds 3-4 answer HTTP 503 'waiting for capacity' and report "
                   "registration=failed / error.code 8 (trap 45's terminal state)", "REFUSE"),
    ("guard", "every session answered, but loom-pool-guard-apu logged action=restart in round 2", "REFUSE"),
    ("overcommit", "everything answered, but committed accumulated to 52.0 GiB over the registered 48.0",
     "REFUSE"),
    ("unbounded", "`cached` at 18.0 GiB: the pool kept more than the distinct content it served could "
                  "occupy", "REFUSE"),
    ("gpu", "everything answered, but a new dmesg GPU event appeared (trap 46: a fault is a different "
            "failure mode and voids rather than answers)", "VOID"),
]


# --------------------------------------------------------------------------- registration and plumbing

def f(x):
    """Strict float: a missing or malformed value is None, never silently 0.0 — a silent 0.0 turns an
    unreadable pool number into a passing one."""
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
    _SHA_CACHE[id(reg)] = sha
    return reg, sha


_SHA_CACHE = {}


def sha_of(reg):
    """The sha a summary records in `prereg_sha256` for the registration object it was produced against.

    Looked up rather than re-read so a summary generated against a `PG_DOC` registration records THAT sha —
    the d3pool ancestor carried `sha_of(reg)` for exactly this reason, and V6 is the rule that uses it."""
    return _SHA_CACHE[id(reg)]


def row(rows, rid, status, detail):
    """Append one rule row and return its status, so a rule records and reports in one call."""
    rows.append({"id": rid, "status": status, "detail": detail})
    return status


def write_summary(result_dir, name, doc):
    """The ONE write path for every artefact under results/ — used by the driver, the analyzer and the
    selftest alike. `.tmp` + fsync + rename, so no reader ever sees a half-written file and no synthetic
    case is judged through a route the live run does not use (trap 36: a gate must never judge a file it
    did not write in this invocation). Returns the path written."""
    if not os.path.isdir(result_dir):
        os.makedirs(result_dir, exist_ok=True)
    tmp = os.path.join(result_dir, name + ".tmp")
    payload = doc if isinstance(doc, str) else json.dumps(doc, indent=1, sort_keys=True) + "\n"
    with open(tmp, "w") as fh:
        fh.write(payload)
        fh.flush()
        os.fsync(fh.fileno())
    dest = os.path.join(result_dir, name)
    os.rename(tmp, dest)
    _point_latest(result_dir)
    return dest


RUN_DIR = re.compile(r"^\d{8}T\d{6}Z$")


def _point_latest(result_dir):
    """Keep `results/LATEST` pointing at the run directory whose file was just written, so an analysis can
    never attach itself to the wrong attempt (trap 36). Only timestamped attempt dirs qualify:
    `results/synth` is a fixture directory, not a run, and must not steal the pointer."""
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

    Every registered number and its derivation lives in `thresholds`; the prompt construction (base_filler,
    filler_reps, instruction, max_tokens, temperature, stream, endpoint, per_session_timeout_s) lives in
    `measurement.shape`. Merging the two is how the driver and the analyzer agree on ONE value instead of
    each keeping a copy (trap 20).
    """
    out = dict(reg["thresholds"])
    out.update({k: v for k, v in reg["measurement"].items() if k != "shape"})
    out.update(reg["measurement"].get("shape", {}))
    return out


def derived(reg):
    """Every number the rules compare against, computed from the registered raw inputs (AGENTS §9b).

    The registration stores the *measurements* (3.327492 GiB for one 4x60,043-token document set, the
    at-rest and per-round committed readings, the physical 3,072 B/token layout) and this function is the
    only place the *bounds* are produced. The earlier finding in this lane divided one burst's cached bytes
    by two bursts' tokens and printed 7,338 B/token — a bound whose denominator came from a different
    measurement — so the arithmetic lives here, is printed in the report header, and is asserted by
    --selftest.
    """
    t, s = reg["thresholds"], reg["subject"]
    rounds, sess, toks = int(t["ROUNDS"]), int(t["SESSIONS_PER_ROUND"]), int(t["TOKENS_PER_SESSION"])
    measured = float(t["MEASURED_CACHE_GIB_PER_DOCUMENT_SET"])
    doc_tokens = int(t["MEASURED_DOC_TOKENS"])
    physical = int(t["PHYSICAL_CONTENT_BYTES_PER_TOKEN"])
    measured_rate = int(measured * (2 ** 30) // doc_tokens)
    rate = max(measured_rate, physical)
    per_round_committed = float(t["OBSERVED_D3_ROUND_COMMITTED_GIB"]) - float(t["AT_REST_D3_COMMITTED_GIB"])
    return {
        "max_cached_bytes_per_token": rate,
        "measured_cache_bytes_per_token": measured_rate,
        "physical_bytes_per_token": physical,
        # the operative E3 bound: exactly ROUNDS document sets, no rounding loss...
        "e3_bound_gib": rounds * measured,
        # ...and the same bound expressed through the byte rate, cross-checked in --selftest.
        "e3_bound_via_rate_gib": rounds * sess * toks * rate / float(2 ** 30),
        "physical_bound_gib": rounds * sess * toks * physical / float(2 ** 30),
        "per_round_committed_gib": per_round_committed,
        "projection_full_accumulation_gib": float(t["AT_REST_D3_COMMITTED_GIB"]) + rounds * per_round_committed,
        "e2_ceiling_gib": float(t["MAX_COMMITTED_GIB"]),
        "headroom_above_observed_gib": float(t["MAX_COMMITTED_GIB"])
                                       - float(t["OBSERVED_D3_ROUND_COMMITTED_GIB"]),
        "pool_limit_gib": float(s["pool_limit_gib"]),
        "session_tokens": sess * toks,
        "deadline_s": int(t["DEADLINE_MIN"]) * 60,
        "cold_round_min_wall_s": float(t["MIN_COLD_ROUND_WALL_S"]),
        "max_cached_tokens_per_session": int(t["MAX_CACHED_TOKENS_PER_SESSION"]),
        "plateau_tol_gib": float(t["PLATEAU_TOL_GIB"]),
        "max_post_restart_cached_gib": float(t["MAX_POST_RESTART_CACHED_GIB"]),
        "max_new_dmesg_gpu_events": int(t["MAX_NEW_DMESG_GPU_EVENTS"]),
        "max_guard_restarts": int(t["MAX_GUARD_RESTARTS"]),
        "rounds": rounds,
        "sessions_per_round": sess,
        "token_tolerance": float(t["SESSION_PROMPT_TOKEN_TOLERANCE"]),
    }


def salt_for(runid, rnd, reg):
    """sha256('<scope>:<runid>:<round>')[:<len>] — a pure function of the registration and the runid.

    `docs/50-OPEN-ITEMS.md` row 16 is the defect class this exists for: a deterministic harness sends
    byte-identical prompts, so every prompt after the first is served from the prefix cache. A *derived*
    salt lets the analyzer rebuild every round's exact bytes from the summary alone and refuse a round whose
    hash does not match, or whose salt repeats an earlier round's.
    """
    s = reg["measurement"]["salt"]
    src = "%s:%s:%d" % (s["scope"], runid, int(rnd))
    return hashlib.sha256(src.encode()).hexdigest()[: int(s["len"])]


def marker_for(runid, rnd, reg):
    """The salt line, and the reason the window exists: it sits at offset 0, ahead of the filler.

    Registration 2 assembled `filler + "\\n\\n" + tag + " " + instruction` — the salt at the END of 225,076
    bytes, so rounds 2-6 shared a prefix with round 1 and never measured a cold repeat.
    """
    m = reg["measurement"]["salt"]
    return m["template"].format(runid=runid, round=int(rnd),
                                rounds=int(reg["thresholds"]["ROUNDS"]), salt=salt_for(runid, rnd, reg))


def filler_for(runid, rnd, reg):
    """base_filler rotated by a salt-derived WORD offset, repeated `filler_reps` times.

    Rotating instead of inserting makes the whole 225,000-byte body differ between rounds, not just the
    header. Only word-boundary offsets are used (`filler_word_offsets`), so no word is ever split and the
    tokenisation per repeat is unchanged — the prompt stays the same *shape* as registrations 1 and 2 while
    becoming a different string.
    """
    sh = reg["measurement"]["shape"]
    base = sh["base_filler"]
    offs = sh["filler_word_offsets"]
    k = int(salt_for(runid, rnd, reg)[0:2], 16) % len(offs)
    unit = base[int(offs[k]):] + base[:int(offs[k])]
    return unit * int(sh["filler_reps"])


def prompt_for(runid, rnd, reg):
    """The exact prompt string the driver must send for round `rnd`, and the salt it embeds.

    Registered in `measurement.prompt_rule`; the driver sends this string and records its sha256 and byte
    length, so a driver that sent something else — or sent one round's prompt twice — is caught rather than
    trusted (trap 44: a label is not evidence of its shape).
    """
    text = "%s\n%s\n%s" % (marker_for(runid, rnd, reg), filler_for(runid, rnd, reg),
                           reg["measurement"]["shape"]["instruction"])
    return text, salt_for(runid, rnd, reg)


def prompt_sha256(runid, rnd, reg):
    return hashlib.sha256(prompt_for(runid, rnd, reg)[0].encode()).hexdigest()


def classify(series, tol):
    """`flat` (nothing moved) | `jump` (exactly one round moved) | `plateau` (moved, then stopped) |
    `monotonic` (every round still moving) | `mixed`, using PLATEAU_TOL_GIB as the definition of 'moved'.

    Classification only — no rule consumes it as an aggregate (the registered aggregation is max()). It
    exists because the window's question is literally 'plateaus or keeps climbing', so the word has to be
    defined in code rather than eyeballed in a report.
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


def serve_command(arm, reg):
    """The pinned serve command for an arm — built here so the driver and r_serve cannot disagree (the
    ancestor's 'a gate table whose thresholds differed from the registered ones' defect class)."""
    s = reg["subject"]
    tmo = reg["serve_and_end_state"]["serve_timeouts"][arm]
    deck, model = (s["d3_deck"], s["d3_model_id"]) if arm == "d3" else (s["d0_deck"], s["d0_model_id"])
    return "cd %s && PROBE_TIMEOUT=%d %s %s %s %s %s" % (
        os.path.dirname(s["serve_tool"]), int(tmo["probe_timeout_s"]), s["serve_tool"], deck, model,
        s["memory_bytes"], reg["window"])


# ------------------------------------------------------- the gate state (shared with the driver)

def peer_peers(ss_text):
    """Parse `ss -tn state established '( sport = :<port> )'` output into peer endpoint strings.

    Rows look like `ESTAB 0 0 192.168.6.143:8402 192.168.6.115:52000`; the header line and any row without
    five fields are skipped, and IPv6 peers keep their brackets until `peer_ips` strips them. Requiring the
    5th field to *look* like an endpoint is what keeps a header out of the peer set — the first live run in
    this lane parsed the header word `Peer` as a peer and refused its own gate. Both the raw text and the
    parsed peers are recorded per capture moment, so a peer that appeared mid-run is attributable to the
    moment it was seen instead of being averaged away.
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


def vram_from(raw):
    """(used_bytes, total_bytes) from the registered sysfs probe text, or (None, None).

    `rocm-smi` is absent on this box (trap 43) and `mem_info_vram_*` reports the 1.0 GiB BAR aperture, not
    the pool — read and reported at every moment, never used as a pool proxy (docs/50 row 18)."""
    nums = re.findall(r"\d+", str(raw or ""))
    if len(nums) < 2:
        return None, None
    return int(nums[0]), int(nums[1])


def base_state(reg):
    """The state dict the gate reads: exactly the registered `gate.state_fields`, every slot empty.

    The driver fills each slot from a live probe and the selftest asserts this set equals the registered
    list, so a driver that probes something else — or forgets one — fails a test instead of shipping a gate
    with a hole in it. A slot left empty makes the check that reads it FAIL: the fail-closed rule the
    ancestor's Amend 1 patched for two fields, generalised to all of them, which is why no check here can
    default a missing measurement into a pass.
    """
    st = {
        "hostname": None, "units": {}, "serve_processes": None,
        "serve_unit": None, "serve_unit_raw": None,
        "guard_unit": None, "guard_unit_raw": None, "guard_trim_cached_gib": None,
        "ss_established_raw": None, "ss_established": None, "controller_peer": None,
        "dmesg_gpu_events": None, "vram_raw": None, "vram_used_gib": None, "vram_total_gib": None,
        "serve_tool_sha": None, "live_deck": None, "d0_deck_sha": None, "d3_deck_sha": None,
        "program_sha": None, "models_http": None, "models": None, "status": None, "pool": None,
        "moments": {},
    }
    for key in reg["gate"]["state_fields"]:
        st.setdefault(key, None)
    return st


def _subject(reg):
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
    """Exactly one `loom-serve` process: a second server on a held device exits 1 silently (AGENTS §1c)."""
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


def _guard_watches_live(st, reg):
    """The guard must supervise the process that is actually serving.

    Without this check the guard's silence is false: a guard configured for the d0 model while a d3 serve
    answers keeps reporting the d0 unit and never notices the d3 one, so its log looks quiet for a reason
    unrelated to the deck under test. (The live guard was read at registration time and watches
    inkling-apu-pool64-d3-rebased, which is the point of `subject.live_at_registration`.)
    """
    gu = st.get("guard_unit")
    if not isinstance(gu, dict) or gu.get("model") in (None, ""):
        return (False, "guard_unit.model unreadable")
    want = _model_for_deck(reg, st.get("live_deck"))
    if want is None:
        return (False, "live deck %r is not registered" % st.get("live_deck"))
    return (gu.get("model") == want,
            "guard --model=%s; the live deck publishes %s" % (gu.get("model"), want))


def _guard_threshold(st, reg):
    """The guard's EFFECTIVE --trim-cached-gib, recorded as a number.

    A plateau that coincides with trims is a pool emptied by the supervisor, not by eviction, so the
    threshold that decides trimming has to be evidenced rather than assumed. The live ExecStart omits the
    flag, so loom-pool-guard.py's argparse default (registered as 1.0) applies — which is exactly the
    reading a reader would otherwise have to guess at."""
    return _want(st.get("guard_trim_cached_gib"), _registered_guard_threshold(reg),
                 "guard --trim-cached-gib")


def _registered_guard_threshold(reg):
    """The registered effective threshold, read back from the gate check that registers it."""
    for c in reg["gate"]["checks"]:
        if c["id"] == "GUARD_THRESHOLD":
            return str(c["registered"])
    raise ValueError("GUARD_THRESHOLD is not a registered gate check")


def _quiet(st, reg):
    """The peer set the run was licensed by: the registered allow-list plus this controller's own address.

    The parsed list must also be exactly what the recorded raw ss output parses to, so a record cannot keep
    a friendly subset of a capture it also stores.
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

    `/v1/status` answers `{"loom": {...}}` in one build and `{"data": [{..., "loom": {...}}, ...]}` in
    another; reading only one shape made a plainly-ready service read as unreadable in this lane. The shared
    reader is `loom_records` and the driver uses the same function, so the gate and the record can never
    disagree about what the endpoint said.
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

    Accepts the decoded object or its JSON text (a captured host state stores whichever the probe got), so a
    reader that worked on a captured file cannot fail on a live endpoint purely over the envelope.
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
    """VRAM is read and reported, never used as a pool proxy: on this deck `mem_info_vram_*` reports the
    1.0 GiB BAR aperture (docs/50 row 18, trap 43). The check is that the registered probe actually
    produced both numbers; the 64 GiB pool is read separately in `pool`."""
    note = _readable_fields(st, ("vram_raw", "vram_used_gib", "vram_total_gib"))
    if not note[0]:
        return note
    return (True, "vram %.4f/%s GiB via the registered probe (%s); the pool is read separately "
                  "(docs/50 row 18)" % (st["vram_used_gib"], st["vram_total_gib"], reg["host"]["vram_probe"]))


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
    if str(p.get("pool_backing")) != str(_subject(reg)["pool_backing"]):
        return (False, "pool backing %s != registered %s"
                % (p.get("pool_backing"), _subject(reg)["pool_backing"]))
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
    "GUARD_THRESHOLD": _guard_threshold,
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

    Used by driver.py for the live probe, by the synthetics, and by the analyzer to re-judge a recorded gate
    (r_gate), so the gate a live run records and the gate the analyzer judges come from one function. Any
    FAIL — including one caused by a missing input field — makes the decision REFUSE.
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


# --------------------------------------------------------------------------- the summary schema (V0)

REQUIRED_SECTIONS = ("schema", "window", "runid", "started_utc", "ended_utc", "wall_s", "deadline_s",
                     "mode", "url", "prereg_sha256", "gate", "serve", "rounds", "post_restore")
# The field lists below are the registered answer to "what must a run record": every field named in the
# registration appears here too, so no rule can be judged on a summary that quietly left its input out.
# `gate.state_fields` (asserted against `base_state()` by --selftest) and
# `measurement.snapshot_fields` (asserted against every snapshot record here) cover the same ground from the
# other end.
REQUIRED_SERVE_FIELDS = ("arm", "deck", "deck_sha256", "program_sha256", "serve_tool_sha_at_record",
                         "command", "ssh_timeout_s", "rc", "log", "started_utc", "finished_utc", "wall_s",
                         "http", "models", "models_non_empty", "registration", "compile_errors",
                         "error_code", "completion_probe", "pool", "vram_raw", "vram_used_gib",
                         "vram_total_gib", "dmesg_gpu_events", "units", "unit", "unreachable")
REQUIRED_ROUND_FIELDS = ("round", "salt", "prompt_sha256", "prompt_bytes", "started_utc", "finished_utc",
                         "wall_s", "wall_limit_s", "spec", "sessions", "peers_during", "peers_during_raw",
                         "serve_unit", "guard", "snapshot_before", "snapshot_during", "snapshot_after")
REQUIRED_SESSION_FIELDS = ("label", "ok", "http_status", "error", "prompt_sha256", "prompt_bytes",
                           "prompt_tokens", "completion_tokens", "cached_tokens", "usage", "started_utc",
                           "finished_utc", "wall_s", "response")
REQUIRED_SPEC_FIELDS = ("endpoint", "model", "max_tokens", "temperature", "stream", "concurrency")
REQUIRED_UNIT_FIELDS = ("main_pid", "exec_main_start", "n_restarts")
REQUIRED_GUARD_FIELDS = ("window_start", "window_end", "action_restart", "action_trim", "action_pin",
                         "state_bad", "error_lines", "ready_samples", "restart_detail", "inline")
REQUIRED_INLINE_FIELDS = ("ok", "unit", "raw", "head")
REQUIRED_RESTORE_FIELDS = ("action", "deck", "deck_sha256", "program_sha256", "program_sha_ok", "models",
                           "models_http", "models_non_empty", "registration", "compile_errors",
                           "error_code", "completion_probe", "units", "units_active", "unit",
                           "dmesg_gpu_events", "vram_raw", "vram_used_gib", "vram_total_gib", "pool",
                           "peers", "peers_raw", "finished_utc", "log", "rollback_file", "rollback_sha256",
                           "rollback_note")
PENDING_RESTORE = {"pending": True}


def v0_rows(summ, reg):
    """V0 — the summary is well-formed and every field a later rule reads exists. Returns (rows, usable).

    Why a field list and not `.get()` at each use site: a `.get()` default turns a missing measurement into
    a passing one. `post_restore` has exactly two legal shapes — a full end-state record or the
    `{"pending": true}` marker the driver writes while the run is in flight — so an aborted run is judged
    VOID instead of unreadable, and `S d3 serve` reports `na` rather than pretending a serve happened that
    the run never recorded. A run that ended at a refused pre-flight legitimately has no serve at all.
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
        row(rows, "V0 schema sections", "FAIL", "missing %s" % ",".join(missing))
        return rows, False
    if not isinstance(summ["gate"], dict) or not isinstance(summ["gate"].get("checks"), list):
        row(rows, "V0 schema gate", "FAIL", "gate is %s with no `checks` array" % type(summ["gate"]).__name__)
        return rows, False
    if summ["gate"].get("decision") not in ("PASS", "REFUSE"):
        row(rows, "V0 schema gate.decision", "FAIL", "gate decision %r not in {PASS, REFUSE}"
            % summ["gate"].get("decision"))
        return rows, False
    if not isinstance(summ.get("rounds"), list):
        row(rows, "V0 schema rounds", "FAIL", "rounds is %s, not a list" % type(summ["rounds"]).__name__)
        return rows, False

    pr = summ["post_restore"]
    pending = (isinstance(pr, dict) and pr.get("pending") is True and len(pr) == 1)
    if not pending:
        if not isinstance(pr, dict):
            row(rows, "V0 post_restore", "FAIL", "post_restore is %s — neither a full end-state record nor "
                "the {\"pending\": true} marker" % type(pr).__name__)
            return rows, False
        miss = [k for k in REQUIRED_RESTORE_FIELDS if k not in pr]
        if miss:
            row(rows, "V0 schema post_restore fields", "FAIL", "post_restore missing %s" % ",".join(miss))
            return rows, False
        if pr.get("action") not in ("served", "keep"):
            row(rows, "V0 schema post_restore action", "FAIL", "action %r not in {served, keep, pending}"
                % pr.get("action"))
            return rows, False
        if pr.get("action") == "served":
            miss = [k for k in ("rollback_file", "rollback_sha256", "rollback_note")
                    if pr.get(k) in (None, "")]
            if miss:
                row(rows, "V0 schema post_restore rollback", "FAIL",
                     "a served end state records no rollback evidence (%s)" % ",".join(miss))
                return rows, False

    if summ["gate"]["decision"] == "PASS":
        if not isinstance(summ.get("serve"), dict):
            row(rows, "V0 schema serve", "FAIL", "the gate passed but serve is %s"
                % type(summ.get("serve")).__name__)
            return rows, False
        miss = [k for k in REQUIRED_SERVE_FIELDS if k not in summ["serve"]]
        if miss:
            row(rows, "V0 schema serve fields", "FAIL", "serve missing %s" % ",".join(miss))
            return rows, False
        if not isinstance((summ["gate"].get("state") or {}).get("moments") or {}, dict) or \
                "baseline" not in ((summ["gate"].get("state") or {}).get("moments") or {}):
            row(rows, "V0 schema baseline moment", "FAIL",
                "the gate passed but gate.state.moments has no `baseline` snapshot")
            return rows, False
    if not pending and not isinstance(pr.get("pool"), dict):
        row(rows, "V0 schema post_restore.pool", "FAIL", "the end state records no pool record")
        return rows, False

    for i, r in enumerate(summ["rounds"]):
        if not isinstance(r, dict):
            row(rows, "V0 schema rounds[%d]" % i, "FAIL", "round %d is not an object" % i)
            return rows, False
        miss = [k for k in REQUIRED_ROUND_FIELDS if k not in r]
        if miss:
            row(rows, "V0 schema rounds[%d]" % i, "FAIL", "round %s missing %s"
                % (r.get("round", i + 1), ",".join(miss)))
            return rows, False
        for sub in ("snapshot_before", "snapshot_during", "snapshot_after"):
            miss = [k for k in snap_fields if k not in (r.get(sub) or {})]
            if miss:
                row(rows, "V0 schema rounds[%d].%s" % (i, sub), "FAIL", "round %s %s missing %s"
                    % (r.get("round", i + 1), sub, ",".join(miss)))
                return rows, False
        miss = [k for k in REQUIRED_SPEC_FIELDS if k not in (r.get("spec") or {})]
        if miss:
            row(rows, "V0 schema rounds[%d].spec" % i, "FAIL", "round %s spec missing %s"
                % (r.get("round", i + 1), ",".join(miss)))
            return rows, False
        miss = [k for k in REQUIRED_UNIT_FIELDS if k not in (r.get("serve_unit") or {})]
        if miss:
            row(rows, "V0 schema rounds[%d].serve_unit" % i, "FAIL", "round %s serve_unit missing %s"
                % (r.get("round", i + 1), ",".join(miss)))
            return rows, False
        for sub in ("guard",):
            miss = [k for k in REQUIRED_GUARD_FIELDS if k not in (r.get(sub) or {})]
            if miss:
                row(rows, "V0 schema rounds[%d].guard" % i, "FAIL", "round %s guard missing %s"
                    % (r.get("round", i + 1), ",".join(miss)))
                return rows, False
            miss = [k for k in REQUIRED_INLINE_FIELDS if k not in (r[sub].get("inline") or {})]
            if miss:
                row(rows, "V0 schema rounds[%d].guard.inline" % i, "FAIL", "round %s guard.inline missing %s"
                    % (r.get("round", i + 1), ",".join(miss)))
                return rows, False
        if not r.get("sessions"):
            row(rows, "V0 schema rounds[%d].sessions" % i, "FAIL", "round %s records no sessions"
                % r.get("round", i + 1))
            return rows, False
        for j, s in enumerate(r["sessions"]):
            miss = [k for k in REQUIRED_SESSION_FIELDS if k not in (s or {})]
            if miss:
                row(rows, "V0 schema rounds[%d].sessions[%d]" % (i, j), "FAIL", "round %s session %s missing %s"
                    % (r.get("round", i + 1), (s or {}).get("label", "?"), ",".join(miss)))
                return rows, False
    return rows, row(rows, "V0 schema", "PASS",
                     "schema %d; every registered section and nested field present (%d rounds, "
                     "post_restore %s)" % (SCHEMA, len(summ["rounds"]),
                                           "pending" if pending else str(pr.get("action")))
                     ) == "PASS"


# --------------------------------------------------------------------------- the rules, in order

def all_snapshots(summ, reg):
    """Every registered snapshot moment: [(label, record)] — the single-home rule in the registration.

    `measurement.snapshot_moments` names the two permanent ones (`baseline`, `post_restore`) and
    `measurement.moment_kinds` names the three per-round ones (`before`, `during`, `after`), so the set of
    moments a run MUST have is derived from the registration plus the round list rather than from whatever
    the driver happened to write. A missing record is passed through as None so V0/V2 name it.
    """
    gs = (summ.get("gate") or {}).get("state") or {}
    moments = gs.get("moments") or {}
    out = [("baseline", moments.get("baseline"))]
    for r in summ.get("rounds") or []:
        if not isinstance(r, dict):
            continue
        for kind in reg["measurement"]["moment_kinds"]:
            if "snapshot_%s" % kind in r:
                out.append(("round_%s_%s" % (r.get("round"), kind), r.get("snapshot_%s" % kind)))
    pr = summ.get("post_restore") or {}
    if not is_pending(summ) or isinstance(pr.get("pool"), dict):
        out.append(("post_restore", pr.get("pool")))
    return out


def d3_round_snapshots(summ):
    """[(label, snapshot)] for the d3 process itself — every per-round moment, all three kinds."""
    out = []
    for r in summ.get("rounds") or []:
        if not isinstance(r, dict):
            continue
        for kind in ("before", "during", "after"):
            if isinstance(r.get("snapshot_%s" % kind), dict):
                out.append(("round_%s_%s" % (r.get("round"), kind), r["snapshot_%s" % kind]))
    return out


def is_pending(summ):
    pr = summ.get("post_restore")
    return isinstance(pr, dict) and pr.get("pending") is True and len(pr) == 1


def r_v6(summ, reg, sha):
    """V6 — the summary names the registration the analyzer loaded, and names this window."""
    if summ["prereg_sha256"] != sha:
        return row([], "V6 registration pairing", "FAIL", "summary prereg_sha256 %s != loaded registration %s"
                   % (summ["prereg_sha256"], sha))
    if summ["window"] != reg["window"]:
        return row([], "V6 registration pairing", "FAIL", "summary window %r != registered %r"
                   % (summ["window"], reg["window"]))
    if summ["mode"] not in ("live", "simulated"):
        return row([], "V6 registration pairing mode", "FAIL", "mode %r not in {live, simulated}" % summ["mode"])
    if summ["mode"] == "live" and not str(summ["url"]).startswith("http"):
        return row([], "V6 registration pairing live url", "FAIL", "a live run records no url to have probed")
    return row([], "V6 registration pairing", "PASS",
               "produced by the registration this analyzer loaded (%s...); mode %s"
               % (str(sha)[:12], summ["mode"]))


def r_gate(rows, summ, reg):
    """G — the recorded pre-flight table, re-judged from the state the run recorded.

    Not a lookup: the rows are rebuilt with `build_gate(gate.state, reg)` and compared against the recorded
    ones, so a summary cannot carry a friendlier gate than its own evidence supports (the ancestor's "a gate
    table whose thresholds differed from the registered ones" defect). A recorded gate that refused ends the
    run there, and `na` rows keep the unattempted rules visible instead of silently omitting them.
    """
    gate = summ["gate"]
    checks = gate["checks"]
    bad = [c for c in checks if not isinstance(c, dict) or "status" not in c or "id" not in c]
    if bad:
        return row(rows, "G pre-flight gate", "FAIL", "%d malformed gate rows" % len(bad))
    n_fail = len([c for c in checks if c["status"] != "PASS"])
    if gate["decision"] == "PASS" and n_fail:
        return row(rows, "G pre-flight gate", "FAIL", "decision PASS with %d non-PASS rows" % n_fail)
    if gate["decision"] == "REFUSE" and not n_fail:
        return row(rows, "G pre-flight gate", "FAIL", "decision REFUSE with 0 failing rows")
    if isinstance(gate.get("state"), dict):
        want_decision, want_rows = build_gate(gate["state"], reg)
        recorded = {c["id"]: c["status"] for c in checks}
        recomputed = {c["id"]: c["status"] for c in want_rows}
        drift = sorted(k for k in recomputed if recorded.get(k) != recomputed[k])
        if drift:
            return row(rows, "G pre-flight gate", "FAIL",
                       "the recorded gate table is not what build_gate(gate.state) produces: %s"
                       % ",".join(drift[:4]))
        if want_decision != gate["decision"]:
            return row(rows, "G pre-flight gate", "FAIL", "recorded decision %s != recomputed %s"
                       % (gate["decision"], want_decision))
    return row(rows, "G pre-flight gate", "PASS",
               "recorded pre-flight decision %s from %d checks (%d PASS / %d not), reproduced from the "
               "recorded state" % (gate["decision"], len(checks), len(checks) - n_fail, n_fail))


def r_serve(rows, summ, reg):
    """S — the d3 serve the driver recorded: the pinned tool's own result, not a guess about it.

    An in-flight run (post_restore pending) records `na` rather than a pass: the serve cannot be judged
    complete until the run settles, and `na` never changes a verdict.
    """
    if summ["gate"]["decision"] == "REFUSE":
        return row(rows, "S d3 serve", "na", "the gate refused, so no serve was attempted")
    if is_pending(summ):
        return row(rows, "S d3 serve", "na", "the run is in flight (post_restore pending)")
    s = summ["serve"]
    if s["arm"] != "d3":
        return row(rows, "S d3 serve", "FAIL", "serve arm %r != the registered subject arm d3" % s["arm"])
    if int(s["rc"]) != 0 or s["deck_sha256"] != reg["subject"]["d3_deck_sha256"]:
        return row(rows, "S d3 serve", "FAIL", "serve rc %s and deck sha %s != the registered d3 deck %s"
                   % (s["rc"], s["deck_sha256"], reg["subject"]["d3_deck_sha256"]))
    if s["deck"] != reg["subject"]["d3_deck"]:
        return row(rows, "S d3 serve", "FAIL", "served deck %s != registered %s"
                   % (s["deck"], reg["subject"]["d3_deck"]))
    if s["program_sha256"] != reg["subject"]["program_sha256"]:
        return row(rows, "S d3 serve", "FAIL", "program sha %s != the registered arm B program %s"
                   % (str(s["program_sha256"])[:16], reg["subject"]["program_sha256"][:16]))
    if s["serve_tool_sha_at_record"] != reg["subject"]["serve_tool_sha256"]:
        return row(rows, "S d3 serve", "FAIL", "served with tool sha %s != registered %s"
                   % (str(s["serve_tool_sha_at_record"])[:16], reg["subject"]["serve_tool_sha256"][:16]))
    if str(s["command"]) != serve_command("d3", reg):
        return row(rows, "S d3 serve", "FAIL", "serve command %s != the registered pinned command %s"
                   % (str(s["command"])[:90], serve_command("d3", reg)[:90]))
    if int(s["ssh_timeout_s"]) != int(reg["serve_and_end_state"]["serve_timeouts"]["d3"]["ssh_serve_s"]):
        return row(rows, "S d3 serve", "FAIL", "ssh timeout %ss != the registered d3 serve timeout %ss "
                   "(a serve killed early looks exactly like a serve that failed)"
                   % (s["ssh_timeout_s"],
                      reg["serve_and_end_state"]["serve_timeouts"]["d3"]["ssh_serve_s"]))
    if s["unreachable"]:
        return row(rows, "S d3 serve", "FAIL", "d3 serve unreachable: %s" % str(s["unreachable"])[:160])
    if s["registration"] != "ready":
        return row(rows, "S d3 serve", "FAIL", "registration %s after the serve: the tool's own "
                   "verification failed, which is a refusal of the lever" % s["registration"])
    if f(s["compile_errors"]) != 0.0:
        return row(rows, "S d3 serve", "FAIL", "compile_errors %s after the serve" % s["compile_errors"])
    if not s["models_non_empty"]:
        return row(rows, "S d3 serve", "FAIL", "/v1/models empty after the serve (trap 25b)")
    if reg["subject"]["d3_model_id"] not in (s["models"] or []):
        return row(rows, "S d3 serve", "FAIL", "/v1/models %s does not contain the served model %s"
                   % (",".join(s["models"] or []) or "nothing", reg["subject"]["d3_model_id"]))
    cp = s["completion_probe"]
    if not isinstance(cp, dict) or not cp.get("ran"):
        return row(rows, "S d3 serve", "FAIL", "no completion probe recorded for the d3 serve")
    if not cp.get("ok"):
        return row(rows, "S d3 serve", "FAIL", "the d3 serve answered but its completion probe failed: %s"
                   % str(cp.get("output"))[:90])
    return row(rows, "S d3 serve", "PASS",
               "d3 deck %s... served via the pinned route (rc %s, %ss budget): registration ready, "
               "compile_errors 0, /v1/models lists %s, completion probe ok"
               % (str(s["deck_sha256"])[:8], s["rc"], s["ssh_timeout_s"], reg["subject"]["d3_model_id"]))


def all_sessions(summ):
    return [(r["round"], s) for r in (summ.get("rounds") or []) for s in (r.get("sessions") or [])]


def signature_of(session):
    """Classify one session result against the registered failure_signatures.E1_terminal_deck_state.

    A 503 / 'waiting for capacity' answer is a *result* — the deck refused, which is E1 — while a timeout or
    a connection reset is a broken measurement (V1). Folding the first into the second is how a gate reports
    an exhaustion as a harness problem and then wonders why nobody believed it (the first registration's
    response-content rule, kept).
    """
    if session.get("ok"):
        return None
    text = ("%s %s" % (session.get("error") or "", session.get("response") or "")).lower()
    if str(session.get("http_status")) == "503" or "waiting for capacity" in text:
        return "answered HTTP %s (waiting for capacity)" % session.get("http_status")
    if "capacity" in text:
        return "answered HTTP %s (capacity)" % session.get("http_status")
    if "registration" in text:
        return "answered with a registration failure (http %s)" % session.get("http_status")
    return None


def r_rounds(rows, summ, reg):
    """V1 — round count, the distinctness proof, the session spec and prompt-token fidelity."""
    t = shape(reg)
    want = int(t["ROUNDS"])
    rounds = summ["rounds"]
    if not rounds and summ["gate"]["decision"] == "REFUSE":
        return row(rows, "V1 rounds and sessions", "na", "the gate refused before any round ran")
    if not rounds and is_pending(summ):
        return row(rows, "V1 rounds and sessions", "na", "the run is in flight (post_restore pending)")
    if len(rounds) != want:
        return row(rows, "V1 rounds and sessions", "FAIL", "%d rounds recorded; the registration requires %d"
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
        sp = r["spec"]
        for field, want_value in (("endpoint", t["endpoint"]), ("max_tokens", int(t["max_tokens"])),
                                  ("temperature", float(t["temperature"])), ("stream", bool(t["stream"])),
                                  ("concurrency", int(t["concurrency"]))):
            got = f(sp[field]) if field == "temperature" else sp[field]
            if got != want_value:
                bad.append("round %s spec %s=%s != registered %s" % (r["round"], field, sp[field],
                                                                      want_value))
        if sp.get("model") != reg["subject"]["d3_model_id"]:
            bad.append("round %s spec model %s != the subject model %s"
                       % (r["round"], sp.get("model"), reg["subject"]["d3_model_id"]))
        if len(r["sessions"]) != int(t["SESSIONS_PER_ROUND"]):
            bad.append("round %s has %d sessions; registered sessions_per_round is %s"
                       % (r["round"], len(r["sessions"]), t["SESSIONS_PER_ROUND"]))
            continue
        if peer_peers(r.get("peers_during_raw")) != (r.get("peers_during") or []):
            bad.append("round %s peers_during is not what its recorded peers_during_raw parses to"
                       % r["round"])
            continue
        if not r["sessions"]:
            bad.append("round %s records no sessions" % r["round"])
            continue
        for s in r["sessions"]:
            if s.get("prompt_sha256") != r["prompt_sha256"]:
                bad.append("round %s session %s prompt_sha256 != the round's prompt" % (r["round"],
                                                                                         s.get("label")))
        for st in ("started_utc", "finished_utc"):
            if any(s.get(st) in (None, "") for s in r["sessions"]):
                bad.append("round %s has a session with no %s" % (r["round"], st))
        salts.add(r["salt"])
    if bad:
        return row(rows, "V1 rounds and sessions", "FAIL", "; ".join(bad[:4]))
    if len(salts) != want:
        return row(rows, "V1 rounds and sessions distinctness", "FAIL", "%d distinct salts for %d rounds (docs/50 row 16)"
                   % (len(salts), want))
    tol = float(t["SESSION_PROMPT_TOKEN_TOLERANCE"])
    cap, broken = [], []
    for rnd, s in all_sessions(summ):
        sig = signature_of(s)
        if s["ok"]:
            pt = f(s["prompt_tokens"])
            if pt is None or abs(pt - t["TOKENS_PER_SESSION"]) > t["TOKENS_PER_SESSION"] * tol:
                broken.append("round %s session %s prompt_tokens %s (want %s +/-%.0f%%)"
                              % (rnd, s["label"], s["prompt_tokens"], t["TOKENS_PER_SESSION"], tol * 100))
        elif sig:
            cap.append("round %s session %s %s" % (rnd, s["label"], sig))
        else:
            broken.append("round %s session %s failed without a capacity signature: %s"
                          % (rnd, s["label"], str(s["error"])[:70]))
    for note in cap[:3]:
        row(rows, "V1 rounds and sessions capacity answer", "NOTE", note)
    if broken:
        return row(rows, "V1 rounds and sessions session set", "FAIL", "; ".join(broken[:4]))
    return row(rows, "V1 rounds and sessions session set", "PASS",
               "%d rounds x %s sessions; every prompt hash and byte count matches the registered rule, all "
               "%d salts distinct, the spec matches shape.max_tokens=%s/temperature=%s/stream=%s/"
               "concurrency=%s, every prompt_tokens within %.0f%% of %s%s"
               % (want, t["SESSIONS_PER_ROUND"], want, t["max_tokens"], t["temperature"], t["stream"],
                  t["concurrency"], tol * 100, t["TOKENS_PER_SESSION"],
                  (" (%d capacity answers routed to E1)" % len(cap)) if cap else ""))


def r_cold(rows, summ, reg):
    """V8 — the rule this window exists to add: a round counts only if its first tokens were cold.

    Registration 2 recorded six rounds, five of them prefix-cache hits, and its summary could not tell a
    13.8 s warm round from a 151.7 s cold one because it stored only prompt_tokens/completion_tokens. Here
    every session stores its whole `usage` object, so `prompt_tokens_details.cached_tokens` is a measured
    number and a missing key is a measured absence — in which case the registered fallback is the round's
    wall time against MIN_COLD_ROUND_WALL_S. A warm round is not dropped and not averaged in: it voids the
    run, and a warm round 1 voids it outright (see measurement.cold_admissibility).
    """
    dv = derived(reg)
    rounds = summ["rounds"]
    if not rounds and summ["gate"]["decision"] == "REFUSE":
        return row(rows, "V8 cold admissibility", "na", "the gate refused before any round ran")
    if not rounds and is_pending(summ):
        return row(rows, "V8 cold admissibility", "na", "the run is in flight (post_restore pending)")
    bad, lines = [], []
    for r in rounds:
        vals = [s.get("cached_tokens") for s in r["sessions"]]
        have = [v for v in vals if v is not None]
        wall = f(r.get("wall_s"))
        if len(have) == len(vals):
            used, value = "usage.prompt_tokens_details.cached_tokens", max(have) if have else 0
            cold = value <= dv["max_cached_tokens_per_session"]
        else:
            used, value = "wall_s fallback (no cached_tokens key)", wall
            cold = wall is not None and wall >= dv["cold_round_min_wall_s"]
        if not cold:
            bad.append("round %s was warm (%s=%s)" % (r["round"], used, value))
            if int(r["round"]) == 1:
                bad.append("and it was ROUND 1 — an unsalted or replayed harness reuses exactly this "
                           "content, so the whole run measures a warm repeat")
        lines.append("%s:%s=%s%s" % (r["round"], "ct" if "cached" in used else "wall", value,
                                     "" if cold else " WARM"))
    if bad:
        return row(rows, "V8 cold admissibility", "FAIL", "; ".join(bad[:3]) + " | per round "
                   + " ".join(lines[:5]))
    return row(rows, "V8 cold admissibility", "PASS",
               "all %d rounds cold; per round %s (budget: cached_tokens <= %d per session, fallback "
               "wall >= %.0fs)" % (len(rounds), " ".join(lines[:5]), dv["max_cached_tokens_per_session"],
                                   dv["cold_round_min_wall_s"]))


def r_readiness(rows, summ, reg):
    """V2 — every moment carries a legible pool and vram reading at the registered pool size."""
    bad, vram_bad = [], []
    snaps = all_snapshots(summ, reg)
    for label, s in snaps:
        if not isinstance(s, dict):
            bad.append("%s: no snapshot record" % label)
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
            vram_bad.append(label)
    if bad:
        return row(rows, "V2 readiness", "FAIL", "; ".join(bad[:3]))
    if vram_bad:
        return row(rows, "V2 readiness vram", "FAIL", "vram unreadable at %s" % ",".join(vram_bad[:3]))
    b = dict((l, s) for l, s in snaps).get("baseline") or {}
    row(rows, "V2 readiness vram", "PASS",
        "baseline vram %s / %s GiB — the 1.0 GiB BAR aperture, not the pool (trap 43 / docs/50 row 18)"
        % (b.get("vram_used_gib"), b.get("vram_total_gib")))
    return row(rows, "V2 readiness", "PASS",
               "all %d registered snapshot moments carry a readable pool and a legible registration "
               "against the registered %s GiB pool" % (len(snaps), reg["subject"]["pool_limit_gib"]))


def r_peers(rows, summ, reg):
    """V3 — contamination, judged against the peer set the run was licensed by at pre-flight."""
    gs = (summ.get("gate") or {}).get("state") or {}
    base = set(gs.get("ss_established") or [])
    ctl = str(gs.get("controller_peer") or "").split(":")[0]
    allow = set(reg["host"]["allowed_peers"]) | {ctl} | base
    seen, bad = set(), []
    for label, s in all_snapshots(summ, reg):
        if isinstance(s, dict):
            peers = set(s.get("peers") or [])
            seen |= peers
            bad += ["%s: %s" % (label, p) for p in sorted(peers - allow)]
    for r in summ["rounds"]:
        seen |= set(r.get("peers_during") or [])
    if bad:
        return row(rows, "V3 contamination", "FAIL",
                   "peers at a capture moment that the pre-flight baseline did not have: %s "
                   "(labelled contaminated, never averaged over)" % ", ".join(bad[:4]))
    return row(rows, "V3 contamination", "PASS",
               "no peer beyond the pre-flight baseline at any of the %d capture moments; baseline %s"
               % (len(all_snapshots(summ, reg)), ",".join(sorted(base)) or "none"))


def r_gpu(rows, summ, reg):
    """V4 — a new GPU event voids the run: a fault is a different failure mode (trap 46)."""
    dv = derived(reg)
    base = None
    final = None
    for label, s in all_snapshots(summ, reg):
        if not isinstance(s, dict):
            continue
        n = f(s.get("dmesg_gpu_events"))
        if label == "baseline":
            base = n
        elif n is not None:
            final = max(final, n) if final is not None else n
    if base is None or final is None:
        return row(rows, "V4 gpu health", "FAIL", "dmesg baseline %r / final %r not both numeric"
                   % (base, final))
    if final > base + dv["max_new_dmesg_gpu_events"]:
        return row(rows, "V4 gpu health", "FAIL",
                   "%.0f -> %.0f dmesg GPU events (+%d over a +%d allowance): a GPU fault is a different "
                   "failure mode (trap 46), so H3 stays open rather than being answered by a crash"
                   % (base, final, final - base, dv["max_new_dmesg_gpu_events"]))
    return row(rows, "V4 gpu health", "PASS", "%.0f -> %.0f dmesg GPU events (allowance +%d)"
               % (base, final, dv["max_new_dmesg_gpu_events"]))


def r_deadline(rows, summ, reg):
    """V5 — the hang detector (trap 29/40: a run that can hang is not a measurement)."""
    dv = derived(reg)
    limit = dv["deadline_s"]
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


def r_serve_restart(rows, summ, reg):
    """V7 — the serve moved during the run with no guard `action=restart` behind it: a crash.

    Compares the serve record taken at serve time against EVERY round's own unit record. The end-state unit
    is deliberately not compared: a `served` end state replaces the process by design and a `keep` one does
    not, and comparing pre-serve against post-restore is the ancestor's V7 defect (it called the restore's
    own restart a crash; the fix — keep a per-round unit record — is kept here).
    """
    if summ["gate"]["decision"] == "REFUSE" or is_pending(summ):
        return row(rows, "V7 unexplained serve restart", "na", "no complete serve to compare the rounds against")
    base = summ["serve"]["unit"]
    rounds = [r for r in summ["rounds"] if isinstance(r.get("serve_unit"), dict)]
    if not rounds:
        return row(rows, "V7 unexplained serve restart", "FAIL", "no round carries a serve_unit record to compare")
    moved = [r["round"] for r in rounds
             if (r["serve_unit"]["main_pid"], r["serve_unit"]["exec_main_start"]) !=
                (base["main_pid"], base["exec_main_start"])]
    restarts = sum(int(r["guard"]["action_restart"] or 0) for r in summ["rounds"])
    if not moved:
        return row(rows, "V7 unexplained serve restart", "PASS",
                   "loom-serve-apu unchanged through every round (MainPID %s, started %s, NRestarts %s)"
                   % (base["main_pid"], base["exec_main_start"], base["n_restarts"]))
    if restarts:
        return row(rows, "V7 unexplained serve restart", "PASS",
                   "the unit moved in round(s) %s and %d logged guard action=restart entr%s account for "
                   "it (E4 judges that; a guard restart is never scored as a clean hold)"
                   % (",".join(str(x) for x in moved), restarts, "y" if restarts == 1 else "ies"))
    return row(rows, "V7 unexplained serve restart", "FAIL",
               "the unit moved in round(s) %s (%s -> %s) with no guard action=restart anywhere: an "
               "unexplained restart is a crash, and a crash is not a pool measurement"
               % (",".join(str(x) for x in moved), base["main_pid"], rounds[0]["serve_unit"]["main_pid"]))


def r_E1(rows, summ, reg):
    """E1 — the terminal deck state. The hypothesis under test, not an incidental health check."""
    serve = summ["serve"]
    sigs = []
    if not is_pending(summ) and str(serve.get("registration")) == "failed":
        sigs.append("the d3 serve itself reported registration=failed")
    for label, s in all_snapshots(summ, reg):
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
        return row(rows, "E1 terminal deck state", "PASS",
                   "no terminal signature anywhere: registration ready and /v1/models non-empty at every "
                   "d3 moment and the end state, no non-null error.code, no 503/waiting-for-capacity")
    return row(rows, "E1 terminal deck state", "FAIL",
               "; ".join(sigs[:6]) + ("" if len(sigs) <= 6 else " (+%d more)" % (len(sigs) - 6)))


def r_E2(rows, summ, reg):
    """E2 — committed headroom against the single derivation chain in `derived()`.

    The registered model: one cold 4x60K round costs `OBSERVED_D3_ROUND_COMMITTED_GIB -
    AT_REST_D3_COMMITTED_GIB` of committed on this exact deck, so ROUNDS rounds with no eviction project to
    `AT_REST + ROUNDS x cost` — which exceeds the 48.0 GiB ceiling, so this rule can actually refuse. The
    projection is printed next to the measurement so the ceiling and the model cannot be tuned apart.
    """
    dv = derived(reg)
    vals = []
    if not is_pending(summ) and isinstance(summ["serve"].get("pool"), dict):
        vals.append(f(summ["serve"]["pool"].get("committed_gib")))
    vals += [f(s.get("committed_gib")) for _, s in d3_round_snapshots(summ)]
    pr = summ.get("post_restore") or {}
    if not is_pending(summ) and pr.get("action") == "keep" and isinstance(pr.get("pool"), dict):
        vals.append(f(pr["pool"].get("committed_gib")))
    vals = [v for v in vals if v is not None]
    if not vals:
        return row(rows, "E2 committed margin", "FAIL", "no committed readings on the d3 process")
    mx = max(vals)
    detail = ("max committed %.6f GiB vs the %.6f ceiling (%.6f x %.6f + %.d x %.6f projection: %s); "
              "%.6f GiB headroom above the %.6f registered observation, %.6f%% of the %.1f GiB pool"
              % (mx, dv["e2_ceiling_gib"], dv["pool_limit_gib"], 0.75, dv["rounds"],
                 dv["per_round_committed_gib"],
                 "%.6f %s the ceiling" % (dv["projection_full_accumulation_gib"],
                                          "BEATS" if dv["projection_full_accumulation_gib"]
                                          > dv["e2_ceiling_gib"] else "sits under"),
                 dv["headroom_above_observed_gib"], float(reg["thresholds"]["OBSERVED_D3_ROUND_COMMITTED_GIB"]),
                 mx / dv["pool_limit_gib"] * 100.0, dv["pool_limit_gib"]))
    if mx > dv["e2_ceiling_gib"]:
        return row(rows, "E2 committed margin", "FAIL", detail)
    return row(rows, "E2 committed margin", "PASS", detail)


def r_E3(rows, summ, reg):
    """E3 — the eviction question, in the form the hypothesis needs: does the pool hold more than the
    distinct content it was given, and is the series still climbing?

    Three things are printed before the verdict is taken, because the window's question is the series and
    not the maximum: the registered prediction (one document set per round, and the flat plateau the two
    prior windows recorded), the measured before/during/after series per round with its classification, and
    whether a plateau is attributable to the guard's trims or to the pool's own eviction.
    """
    dv = derived(reg)
    rounds = summ["rounds"]
    if not rounds and summ["gate"]["decision"] == "REFUSE":
        return row(rows, "E3 cache over content", "na", "the gate refused before any round ran")
    if not rounds and is_pending(summ):
        return row(rows, "E3 cache over content", "na", "the run is in flight (post_restore pending)")
    doc = float(reg["thresholds"]["MEASURED_CACHE_GIB_PER_DOCUMENT_SET"])
    after = [f((r.get("snapshot_after") or {}).get("cached_gib")) for r in rounds]
    if any(v is None for v in after) or len(after) != dv["rounds"]:
        return row(rows, "E3 cache over content", "FAIL", "%d round snapshot_after cached readings, expected %d"
                   % (len([v for v in after if v is not None]), dv["rounds"]))
    mx = max(after)

    # 1. the registered prediction, printed next to the measurement
    series = []
    base = dict(all_snapshots(summ, reg)).get("baseline") or {}
    if isinstance(base, dict) and f(base.get("cached_gib")) is not None:
        series.append(f(base["cached_gib"]))
    if int(rounds[0]["round"]) == 1 and f((rounds[0].get("snapshot_before") or {}).get("cached_gib")) is not None:
        series.append(f(rounds[0]["snapshot_before"]["cached_gib"]))
    for r in rounds:
        series.append(f(r["snapshot_after"]["cached_gib"]))
    klass, deltas = classify(series, dv["plateau_tol_gib"])

    # 2. the guard's own contribution between rounds (a trim emptying the pool is not eviction)
    trims = sum(int(r["guard"]["action_trim"] or 0) for r in rounds)
    restarts = sum(int(r["guard"]["action_restart"] or 0) for r in rounds)
    grew = any(d > dv["plateau_tol_gib"] for d in deltas)
    attribution = ("n/a (the series is still growing)" if grew else
                   ("guard-trim: %d trim(s) logged by loom-pool-guard-apu in these rounds — a plateau here "
                    "is the supervisor emptying the pool, not the pool evicting" % trims if trims else
                    "pool-eviction: no guard trim in any round window, so the flat series is the pool's own "
                    "doing"))
    row(rows, "E3 cache over content series", "NOTE",
        "series %s -> %s; classified `%s` at tol %.2f GiB (deltas %s); registered prediction %.6f GiB per "
        "distinct document set x %d rounds = %.6f GiB; registration 1 and 2's measured plateau was "
        "%.6f GiB; attribution: %s"
        % (" -> ".join("%.6f" % v for v in series), klass, ",".join("%+.6f" % d for d in deltas),
           dv["plateau_tol_gib"], ", ".join("%+.6f" % d for d in deltas), doc, dv["rounds"],
           dv["e3_bound_gib"], doc, attribution))
    row(rows, "E3 cache over content prediction", "NOTE",
        "predicted per round %.6f; observed per round %s"
        % (doc, ", ".join("r%s=%.6f" % (r["round"], f(r["snapshot_after"]["cached_gib"]))
                          for r in rounds[:dv["rounds"]])))

    # 3. the verdict half: the pool may not hold more than the content it was given
    bad = []
    if mx > dv["e3_bound_gib"]:
        bad.append("max cached %.6f GiB > the registered bound %.6f GiB (%d rounds x %.6f GiB per "
                   "document set; %.6f GiB at the physical %d B/token): the pool holds more than the "
                   "distinct content that produced it can occupy, which is what not evicting looks like"
                   % (mx, dv["e3_bound_gib"], dv["rounds"], doc, dv["physical_bound_gib"],
                      dv["physical_bytes_per_token"]))
    pr = summ.get("post_restore") or {}
    if not is_pending(summ) and pr.get("action") == "served":
        post = f((pr.get("pool") or {}).get("cached_gib"))
        if post is None:
            bad.append("the served end state records no cached reading")
        elif post > dv["max_post_restart_cached_gib"]:
            bad.append("post-restart cached %.6f GiB > %.2f: the d3 state survived the restart"
                       % (post, dv["max_post_restart_cached_gib"]))
    elif not is_pending(summ) and pr.get("action") == "keep":
        row(rows, "E3 cache over content end state", "NOTE",
            "the subject deck is kept served, so there is no fresh process to clear and the %.6f GiB it "
            "holds is the last round's state; MAX_POST_RESTART_CACHED_GIB is not applied (registered)"
            % f(pr["pool"]["cached_gib"]))
    if bad:
        return row(rows, "E3 cache over content", "FAIL", "; ".join(bad))
    return row(rows, "E3 cache over content", "PASS",
               "max cached %.6f GiB <= the registered bound %.6f GiB; the d3 series is `%s`, so the pool "
               "%s" % (mx, dv["e3_bound_gib"], klass,
                       "stopped adding before it ran out" if klass != "monotonic"
                       else "is still adding at round %d but within the content it was given"
                       % dv["rounds"]))


def r_guard(rows, summ, reg):
    """E4 + attribution — a guard restart is an observation the verdict must name, never a pass.

    The guard is left enabled (production's supervisor, and its `--trim-cached-gib 1.0` is the mechanism by
    which this deck returns `cached` to its floor when a server idles — disabling it would measure a
    configuration no deployment runs). Actions are classified from its own log vocabulary so "what the guard
    did" and "what the deck did" are two readings of one log instead of one number that could be either. A
    **restart** refuses; a **trim** or **pin** is normal idle behaviour, counted and printed but never
    itself a refusal.
    """
    rounds = summ["rounds"]
    if not rounds and summ["gate"]["decision"] == "REFUSE":
        return row(rows, "E4 guard intervention", "na", "the gate refused before any round ran")
    if not rounds and is_pending(summ):
        return row(rows, "E4 guard intervention", "na", "the run is in flight (post_restore pending)")
    guards = [r["guard"] for r in rounds]
    restarts = sum(int(g["action_restart"] or 0) for g in guards)
    logged = sum(1 for g in guards for line in (g.get("restart_detail") or []) if "action=restart" in line)
    trims = sum(int(g["action_trim"] or 0) for g in guards)
    pins = sum(int(g["action_pin"] or 0) for g in guards)
    bad_state = sum(int(g["state_bad"] or 0) for g in guards)
    errors = sum(int(g["error_lines"] or 0) for g in guards)
    samples = sum(int(g["ready_samples"] or 0) for g in guards)
    inline_bad = [r["round"] for r in rounds if r["guard"]["inline"].get("ok") is False]
    detail = ("restarts %d (logged %d), trims %d, pins %d, bad-state samples %d, error lines %d, "
              "heartbeat samples %d" % (restarts, logged, trims, pins, bad_state, errors, samples))
    att = "PASS" if logged >= restarts else "FAIL"
    row(rows, "E4 guard intervention attribution", att,
        "every counted action is backed by the guard journal window recorded for that round: %s" % detail)
    if restarts and att == "FAIL":
        return row(rows, "E4 guard intervention", "FAIL",
                   "%d restart(s) counted but only %d logged `action=restart` line(s) back them: the count "
                   "came from a source other than the guard's own log (%s)"
                   % (restarts, logged, _restart_detail(summ)))
    if inline_bad:
        return row(rows, "E4 guard intervention", "FAIL",
                   "loom-pool-guard-apu could not be read from round(s) %s while its journal shows no "
                   "restart: the supervisor this window depends on was unreachable (%s)"
                   % (",".join(str(x) for x in inline_bad), detail))
    if restarts > derived(reg)["max_guard_restarts"]:
        return row(rows, "E4 guard intervention", "FAIL",
                   "%d guard action=restart in the run window (%s): the deck did not hold %s rounds "
                   "unaided — the guard cleared a state this window was measuring. Trims and pins are "
                   "normal idle behaviour and never refuse on their own; a restart is."
                   % (restarts, _restart_detail(summ), reg["thresholds"]["ROUNDS"]))
    return row(rows, "E4 guard intervention", "PASS", "no guard restart in the window; %s" % detail)


def _restart_detail(summ):
    out = []
    for r in summ.get("rounds") or []:
        for line in ((r.get("guard") or {}).get("restart_detail") or []):
            if "action=restart" in line:
                out.append("round %s: %s" % (r.get("round"), line[:110]))
    return ", ".join(out[:3]) or "no detail recorded"


# --------------------------------------------------------------------------------------- the verdict

def registered_rule_rows(reg):
    """`(void_rows, refuse_rows)` — the canonical rule ids, read straight out of the registered
    `decision_rule.precedence` instead of being restated here.

    This is the single home for the rule vocabulary: a rule row whose id is not derivable from the
    registration fails `--selftest`, and so does a rule added to the registration with no implementation.
    The earlier windows kept a second list in code and it drifted from the document within one revision.
    """
    void, refuse = [], []
    for entry in reg["decision_rule"]["precedence"]:
        if entry.startswith("otherwise"):
            continue
        verdict = re.search(r"->\s*(VOID|REFUSE|ADMIT)\b", entry)
        if not verdict or verdict.group(1) == "ADMIT":
            continue
        (void if verdict.group(1) == "VOID" else refuse).append(entry.split(":")[0].strip())
    return tuple(void), tuple(refuse)




def evaluate(summ, reg, sha):
    """The whole table, then the verdict — the order is the registered `decision_rule.precedence`.

    V0/V6 short-circuit because nothing downstream is meaningful without them, and a refused gate has no
    serve or rounds to judge (those rows are recorded `na` rather than missing). Once the run is admissible,
    every V-rule and every E-rule is evaluated and printed before the verdict is taken — an early-return
    analyzer hides the rules it never reached, which is how a gate reports one failure while four went
    unjudged.
    """
    rows, usable = v0_rows(summ, reg)
    if not usable:
        return rows, "VOID"
    if r_v6(summ, reg, sha) != "PASS":
        return rows, "VOID"
    if r_gate(rows, summ, reg) == "FAIL":
        return rows, "REFUSE"
    if r_serve(rows, summ, reg) == "FAIL":
        return rows, "REFUSE"
    for rule in (lambda: r_rounds(rows, summ, reg), lambda: r_cold(rows, summ, reg),
                 lambda: r_readiness(rows, summ, reg), lambda: r_peers(rows, summ, reg),
                 lambda: r_gpu(rows, summ, reg), lambda: r_deadline(rows, summ, reg),
                 lambda: r_serve_restart(rows, summ, reg),
                 lambda: r_E1(rows, summ, reg), lambda: r_E2(rows, summ, reg),
                 lambda: r_E3(rows, summ, reg), lambda: r_guard(rows, summ, reg)):
        rule()
    statuses = {}
    for x in rows:
        statuses.setdefault(x["id"], x["status"])
    void_rows, refuse_rows = registered_rule_rows(reg)
    for rid in void_rows:
        if statuses.get(rid) == "FAIL":
            return rows, "VOID"
    for rid in refuse_rows:
        if statuses.get(rid) == "FAIL":
            return rows, "REFUSE"
    return rows, "ADMIT"


def _num(value):
    """%.6f or the literal 'n/a' — a missing number in a rendered table must read as missing, never as 0."""
    v = f(value)
    return "n/a" if v is None else "%.6f" % v


def render(rows, verdict, summ, reg, sha):
    """The report. Every number in its header comes from `derived()` or from the summary — nothing here is
    typed (AGENTS §9b), which is why the header is generated rather than hand-written per attempt."""
    t, dv = shape(reg), derived(reg)
    labels = [e.split(":")[0] for e in reg["decision_rule"]["precedence"]]
    out = ["# analysis — %s (third draft_depth 3 registration)" % reg["window"],
           "registration sha   %s" % sha,
           "summary runid      %s   mode %s   schema %s"
           % (summ.get("runid"), summ.get("mode"), summ.get("schema")),
           "window             %s -> %s (%.0fs against a %ds ceiling)"
           % (summ.get("started_utc"), summ.get("ended_utc"), f(summ.get("wall_s")) or 0.0,
              summ.get("deadline_s")),
           "subject            arm B program %s, deck %s (%s...), draft_depth %s"
           % (str(reg["subject"]["program_sha256"])[:12], reg["subject"]["d3_deck"],
              str(reg["subject"]["d3_deck_sha256"])[:8], reg["subject"]["draft_depth"]),
           "registered shape   %s rounds x %s sessions x %s tokens x %s completions, salt at the FRONT"
           % (dv["rounds"], dv["sessions_per_round"], t["TOKENS_PER_SESSION"], t["max_tokens"]),
           "derived bounds   " + json.dumps({k: (round(v, 6) if isinstance(v, float) else v)
                                             for k, v in sorted(dv.items())}, sort_keys=True, indent=1)
           .replace("\n", "\n                 "),
           "precedence         %s" % " -> ".join(labels),
           "", "## rules"]
    for r in rows:
        out.append("%-24s %-5s %s" % (r["id"], r["status"], r["detail"]))
    if summ.get("rounds"):
        out.extend(["", "## rounds",
                    "rd  salt          bytes    wall_s  cached_tok  before      during      after       "
                    "peers reg   r/t/p"])
        for r in summ["rounds"]:
            g = r["guard"]
            ct = [s.get("cached_tokens") for s in r["sessions"]]
            cts = "n/a" if any(v is None for v in ct) else str(max(v for v in ct if v is not None))
            out.append("%-3s %-13s %-8s %-7s %-11s %-11s %-11s %-11s %-5s %-5s %s/%s/%s"
                       % (r["round"], str(r["salt"])[:12], r["prompt_bytes"], r["wall_s"], cts,
                          _num(r["snapshot_before"]["committed_gib"]),
                          _num(r["snapshot_during"]["committed_gib"]),
                          _num(r["snapshot_after"]["committed_gib"]),
                          len(r.get("peers_during") or []),
                          r["snapshot_after"].get("registration"),
                          g["action_restart"], g["action_trim"], g["action_pin"]))
        pr = summ.get("post_restore") or {}
        if is_pending(summ):
            out.extend(["", "post_restore: PENDING (the run is in flight; the arm is chosen by the verdict "
                            "computed from the rounds so far)"])
        else:
            out.extend(["", "post_restore: action=%s deck=%s sha=%s... program_ok=%s registration=%s "
                        "models=%s probe_ok=%s units_active=%s dmesg=%s pool=%s vram=%s/%s rollback=%s"
                        % (pr.get("action"), pr.get("deck"), str(pr.get("deck_sha256"))[:8],
                           pr.get("program_sha_ok"), pr.get("registration"),
                           ",".join(pr.get("models") or []) or "nothing",
                           (pr.get("completion_probe") or {}).get("ok"), pr.get("units_active"),
                           pr.get("dmesg_gpu_events"),
                           json.dumps(pr.get("pool"), sort_keys=True)[:120], pr.get("vram_used_gib"),
                           pr.get("vram_total_gib"), str(pr.get("rollback_file"))[-44:])])
    out.extend(["", "VERDICT: %s" % verdict,
                "consequence    %s" % {"ADMIT": reg["consequence"]["admit"].split(".")[0],
                                       "REFUSE": reg["consequence"]["refuse"].split(".")[0],
                                       "VOID": reg["consequence"]["void"].split(".")[0]}[verdict]])
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------------ synthetic cases (fixture-as-evidence)

_SYNTH_TS = "2026-12-08T15:00:00Z"          # the fixture timestamp; a live run stamps its own start
_VRAM_RAW = "1073741824 1073741824"          # the registered sysfs probe answer on this deck (trap 43)
_SS_ROW = ("State Recv-Q Send-Q Local Address:Port Peer Address:Port Process\n"
           "ESTAB 0 0 127.0.0.1:8402 %s\n")
_EXEC_MAIN_START = "Sun 2026-12-06 19:33:07 UTC"
_EXEC_MAIN_PID = "728808"                     # the serve MainPID the registration records as live
# Measured serve durations, copied from the registration's own `serve_and_end_state.serve_timeouts[*
# ].derived_from` prose ("measured 12 s at the row-18 d3 deploy", "measured 14.9 s (registration 1)").
# The fixture needs a duration for the serve record and a timeout is not a duration — quoting the number the
# registration already states keeps the fixture from inventing one (AGENTS §9b: derive, do not type).
MEASURED_SERVE_S = {"d3": 12.0, "d0": 14.9}


def synth_state(reg, dmesg_baseline=0, live_deck="d3", model=None, pid=None):
    """The gate state a run would have recorded, built from the registration itself.

    `base_state()` + the registered `state_fields`, then every slot filled from the registration's own
    values — so a fixture can never drift from the schema the gate reads (the ancestor's hand-written
    fixtures drifted; building fixtures with the same constructor the driver uses is the fix).
    """
    s, t = _subject(reg), reg["thresholds"]
    st = base_state(reg)
    st["hostname"] = reg["host"]["name"]
    st["units"] = dict((u, "active") for u in reg["host"]["units"])
    st["serve_processes"] = ["loom-serve --device=amdgpu://GPU-df296ae94fa9916a --model=%s"
                             % (s["d3_deck"] if live_deck == "d3" else s["d0_deck"])]
    st["serve_unit"] = {"main_pid": pid or _EXEC_MAIN_PID, "exec_main_start": _EXEC_MAIN_START,
                        "n_restarts": "0", "model": model or s["d3_model_id"],
                        "invocation": "x"}
    st["serve_unit_raw"] = (
        "MainPID=728808\nExecMainStartTimestamp=Sun 2026-12-06 19:33:07 UTC\nNRestarts=0\n"
        "ExecStart=/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh "
        "/home/austinsr/loom-decks/%s.json %s 64gib -c /home/austinsr/loom-decks \\\n"
        % ("inkling-apu-pool64-d3-rebased" if live_deck == "d3" else "inkling-apu-pool64",
           model or s["d3_model_id"]))
    st["guard_unit"] = {"main_pid": "728611", "exec_main_start": "Sun 2026-12-06 19:33:07 UTC",
                        "n_restarts": "0", "model": model or s["d3_model_id"],
                        "base": reg["host"]["url"], "interval": "20",
                        "invocation": "x", "min_mem_available_gib": "10"}
    st["guard_unit_raw"] = (
        "MainPID=728611\nExecMainStartTimestamp=Sun 2026-12-06 19:33:07 UTC\nNRestarts=0\n"
        "ExecStart=/usr/bin/python3 /home/austinsr/loom03/tools/loom-pool-guard.py --base %s --unit "
        "loom-serve-apu --model %s --interval 20 --min-mem-available-gib 10\n"
        % (reg["host"]["url"], model or s["d3_model_id"]))
    st["guard_trim_cached_gib"] = _registered_guard_threshold(reg)
    st["controller_peer"] = "127.0.0.1:52000"
    raw = _SS_ROW % "127.0.0.1:52000"
    st["ss_established_raw"] = raw
    st["ss_established"] = peer_peers(raw)
    st["dmesg_gpu_events"] = dmesg_baseline
    st["vram_raw"] = _VRAM_RAW
    st["vram_used_gib"], st["vram_total_gib"] = vram_from(_VRAM_RAW)
    st["serve_tool_sha"] = s["serve_tool_sha256"]
    st["d3_deck_sha"] = s["d3_deck_sha256"]
    st["d0_deck_sha"] = s["d0_deck_sha256"]
    st["program_sha"] = s["program_sha256"]
    st["live_deck"] = live_deck
    st["models_http"] = 200
    st["models"] = [model or s["d3_model_id"]]
    st["status"] = {"id": st["models"][0],
                    "loom": {"registration": "ready", "error_code": None,
                             "compilation": {"status": "complete", "errors": 0, "warnings": 0,
                                             "failed": 0, "pending": 0}}}
    st["moments"] = {"baseline": synth_snapshot(reg, _SYNTH_TS, 0.0,
                                                float(t["AT_REST_D3_COMMITTED_GIB"]),
                                                list(st["ss_established"]), dmesg=dmesg_baseline)}
    st["pool"] = st["moments"]["baseline"]
    return st


def synth_snapshot(reg, ts, cached, committed, peers, registration="ready", error_code=None,
                   vram_raw=None, dmesg=0, models=None):
    """One moment record, materialised from exactly the registered `measurement.snapshot_fields`.

    The fixture asks the registration what a snapshot IS instead of restating the field list, so a field
    added to the registration shows up in every fixture and in every live run — or `--selftest` fails
    naming it. `reserved_gib`/`peak_gib` come from the same pool reading as `committed_gib`
    (`measurement.pool_number_source`), `pending_gib` is the no-work-queued value, and `peers_raw` is the
    `ss` output the `peers` list was parsed from (V3 re-parses it).
    """
    s = _subject(reg)
    vram_raw = vram_raw or _VRAM_RAW
    used, total = vram_from(vram_raw)
    models = list(models) if models is not None else [s["d3_model_id"]]
    peers = list(peers)
    values = {"ts": ts, "cached_gib": cached, "committed_gib": committed,
              "limit_gib": float(s["pool_limit_gib"]), "reserved_gib": committed, "peak_gib": committed,
              "pending_gib": 0.0, "pool_backing": s["pool_backing"], "registration": registration,
              "compile_errors": 0 if registration == "ready" else None, "error_code": error_code,
              "models": models, "models_non_empty": bool(models), "vram_raw": vram_raw,
              "vram_used_gib": used, "vram_total_gib": total, "dmesg_gpu_events": dmesg,
              "peers": peers, "peers_raw": _SS_ROW % peers[0] if peers else _SS_ROW % ""}
    missing = [k for k in reg["measurement"]["snapshot_fields"] if k not in values]
    if missing:
        raise ValueError("snapshot_fields names fields the snapshot constructor cannot fill: %s"
                         % ",".join(missing))
    return {k: values[k] for k in reg["measurement"]["snapshot_fields"]}




def _serve_wall(reg, arm, ts=None, wall=None):
    """The duration the fixture records for a serve of `arm`.

    `serve_timeouts[arm]` holds the registered *budgets* (`ssh_serve_s`, `probe_timeout_s`), never a
    duration, so the fixture quotes the measured value the registration itself states for that arm
    (`MEASURED_SERVE_S`, lifted from the `derived_from` prose). A live run passes the wall clock it timed,
    which is why this is a function and not a constant."""
    if wall is not None:
        return float(wall)
    return float(MEASURED_SERVE_S[arm])


def synth_serve(reg, arm, ts=None, model=None, pool=None, pid=None, started=None, n_restarts=None,
                rc=None, unreachable=None, registration=None, error_code=None, probe=None,
                dmesg=None, wall=None, extra=None):
    """The ONE constructor for a serve record — driver, fixtures and end states all call this.

    It emits exactly the fields `v0_rows` requires (`REQUIRED_SERVE_FIELDS`, which is itself copied from
    the registration), so a field added to the schema appears in every record or the selftest names it; the
    earlier windows hand-assembled serve dicts in three places and they drifted within one revision. The
    d3 arm's `command`/`ssh_timeout_s` are the registered `serve_command()` pair — V1/V3 refuse a run that
    served through anything else.
    """
    s, t = _subject(reg), reg["serve_and_end_state"]["serve_timeouts"][arm]
    ts = ts or _SYNTH_TS
    d = ({"deck": s["d3_deck"], "deck_sha256": s["d3_deck_sha256"], "model": s["d3_model_id"],
          "command": serve_command("d3", reg), "ssh_timeout_s": int(t["ssh_serve_s"]),
          "tool_sha": s["serve_tool_sha256"]}
         if arm == "d3" else
         {"deck": s["d0_deck"], "deck_sha256": s["d0_deck_sha256"], "model": s["d0_model_id"],
          "command": serve_command("d0", reg), "ssh_timeout_s": int(t["ssh_serve_s"]),
          "tool_sha": s["serve_tool_sha256"]})
    model = model or d["model"]
    reachable = not unreachable
    values = {
        "arm": arm, "deck": d["deck"], "deck_sha256": d["deck_sha256"],
        "program_sha256": s["program_sha256"], "serve_tool_sha_at_record": d["tool_sha"],
        "command": d["command"], "ssh_timeout_s": d["ssh_timeout_s"],
        "rc": 0 if rc is None else int(rc),
        "log": os.path.join((reg.get("artifact_paths") or {}).get("host_dir",
                                                                  "/home/austinsr/apu-d3-distinct-20261208"),
                            "serve-%s.log" % arm),
        "started_utc": ts, "finished_utc": ts,
        "wall_s": _serve_wall(reg, arm, ts, wall), "http": 200 if reachable else None,
        "models": [model] if reachable else [], "models_non_empty": reachable,
        "registration": registration or ("ready" if reachable else "failed"),
        "compile_errors": 0 if reachable else None,
        "error_code": error_code if reachable else 8 if error_code is None else error_code,
        "completion_probe": {"ran": True, "ok": reachable,
                             "output": "391" if reachable else str(unreachable)[:120]}
                            if probe is None else dict(probe),
        "pool": dict(pool) if isinstance(pool, dict) else pool,
        "vram_raw": _VRAM_RAW, "vram_used_gib": vram_from(_VRAM_RAW)[0],
        "vram_total_gib": vram_from(_VRAM_RAW)[1],
        "dmesg_gpu_events": 0 if dmesg is None else int(dmesg),
        "units": dict((u, "active") for u in reg["host"]["units"]),
        "unit": {"main_pid": pid or _EXEC_MAIN_PID, "exec_main_start": started or _EXEC_MAIN_START,
                 "n_restarts": "0" if n_restarts is None else str(n_restarts), "model": model,
                 "invocation": "x"},
        "unreachable": unreachable,
    }
    missing = [k for k in REQUIRED_SERVE_FIELDS if k not in values]
    if missing:
        raise ValueError("the serve constructor cannot fill %s" % ",".join(missing))
    out = {k: values[k] for k in REQUIRED_SERVE_FIELDS}
    out.update(extra or {})
    return out


def synth_guard(reg, ts=None, model=None, restart=0, trim=0, pid="728611", ready=None, inline_ok=True):
    """The guard's own words for one round window, from a fixture and the registration (no re-typing)."""
    ts = ts or _SYNTH_TS
    model = model if model is not None else _subject(reg)["d3_model_id"]
    inv = ("ExecStart=/usr/bin/python3 /home/austinsr/loom03/tools/loom-pool-guard.py --base %s --unit "
           "loom-serve-apu --model %s --interval 20 --min-mem-available-gib 10"
           % (reg["host"]["url"], model))
    detail = ["Dec 08 15:%02d:01 loom-pool-guard-apu[728611]: action=restart reason=unit-not-ready" % r
              for r in range(1, int(restart) + 1)]
    return {"window_start": ts, "window_end": ts,
            "action_restart": int(restart), "action_trim": int(trim), "action_pin": 0,
            "state_bad": 0, "error_lines": 0,
            "ready_samples": int(ready if ready is not None
                                 else float(reg["thresholds"]["DEADLINE_MIN"]) * 3),
            "restart_detail": detail,
            "inline": {"ok": bool(inline_ok), "unit": "loom-pool-guard-apu",
                       "raw": "MainPID=%s ExecMainStartTimestamp=%s NRestarts=%s %s"
                              % (pid, _EXEC_MAIN_START, "0", inv),
                       "head": {"substate": "active" if inline_ok else "failed",
                                "mainpid": pid, "nrestarts": "0"}}}


# (case -> the per-round pool series plus the deviation that makes the case what it simulates). `d` is the
# registered cached GiB for one 4x60,043-token document set, `O`/`R` the observed-with-d3 / at-rest
# committed readings, all read back out of the registration rather than typed here.
def case_data(reg):
    t = reg["thresholds"]
    d, O, R = (float(t["MEASURED_CACHE_GIB_PER_DOCUMENT_SET"]),
               float(t["OBSERVED_D3_ROUND_COMMITTED_GIB"]), float(t["AT_REST_D3_COMMITTED_GIB"]))
    n = int(t["ROUNDS"])
    proj = [R + i * (O - R) for i in range(1, n + 1)]           # the registered no-eviction projection
    return {
        "clean": {"after_cached": [d * i for i in range(1, n + 1)], "after_committed": [O] * n},
        "warm": {"after_cached": [d] * n, "after_committed": [O] * n, "warm_from": 2, "trim": [0, 1, 1, 1]},
        "exhaustion": {"after_cached": [d, 2 * d, 2 * d, 2 * d],
                       "after_committed": [O, O, O, O],
                       "after_registration": ["ready", "ready", "failed", "failed"],
                       "after_error_code": [None, None, 8, 8], "dead_from": 3},
        "guard": {"after_cached": [d, 0.0, d, 2 * d], "after_committed": [O, R, O, O],
                  "guard_restart_round": 2, "pid_from": 3},
        "overcommit": {"after_cached": [d * i for i in range(1, n + 1)], "after_committed": proj},
        "unbounded": {"after_cached": [9.0, 13.5, 18.0, 24.0], "after_committed": [O] * n},
        "gpu": {"after_cached": [d * i for i in range(1, n + 1)], "after_committed": [O] * n,
                "dmesg_final": 1},
    }


def synth_summary(reg, case, mode="simulated", ts=None):
    """The whole summary for a simulated case, assembled through the same constructors the driver uses.

    `results/synth/<case>/summary.json` is written by `write_synthetics()` and judged by the SAME
    `evaluate()` a live run goes through, then compared against the `SYNTHETICS` expectation table. An
    in-flight state (`{"post_restore": {"pending": true}}`) is also built and judged, which is what catches
    a required field the moment the driver stops writing it (V0).
    """
    ts = ts or _SYNTH_TS
    t, dv = shape(reg), derived(reg)
    p = case_data(reg)[case]
    runid = SYNTH_RUNID[case]
    n = int(t["ROUNDS"])
    dmesg_final = int(p.get("dmesg_final", 0))
    served_alive = p.get("after_registration", ["ready"] * n)[0] == "ready"
    st = synth_state(reg, dmesg_baseline=0, live_deck="d3",
                     model=_subject(reg)["d3_model_id"])
    decision, checks = build_gate(st, reg)
    serve = synth_serve(reg, "d3", ts=ts, pool=st["pool"], registration="ready",
                        dmesg=0 if case != "gpu" else dmesg_final)
    rounds = []
    for rnd in range(1, n + 1):
        prompt, salt = prompt_for(runid, rnd, reg)
        dead = p.get("dead_from", n + 1) <= rnd
        warm = p.get("warm_from", n + 1) <= rnd
        pid = ("728999" if p.get("pid_from", n + 1) <= rnd else "728808")
        rounds.append({
            "round": rnd, "salt": salt,
            "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
            "prompt_bytes": len(prompt.encode()),
            "started_utc": ts, "finished_utc": ts,
            "wall_s": float(t["MIN_COLD_ROUND_WALL_S"]) if not warm else 13.8,
            "wall_limit_s": int(t["per_session_timeout_s"]),
            "spec": {"endpoint": t["endpoint"], "model": _subject(reg)["d3_model_id"],
                     "max_tokens": int(t["max_tokens"]), "temperature": float(t["temperature"]),
                     "stream": bool(t["stream"]), "concurrency": int(t["concurrency"])},
            "sessions": synth_sessions(reg, runid, rnd, p, ts),
            "peers_during": ["127.0.0.1:52000"], "peers_during_raw": _SS_ROW % "127.0.0.1:52000",
            "serve_unit": {"main_pid": pid, "exec_main_start": _EXEC_MAIN_START,
                           "n_restarts": "0" if pid == "728808" else "1",
                           "model": _subject(reg)["d3_model_id"], "invocation": "x"},
            "guard": synth_guard(reg, ts, _subject(reg)["d3_model_id"],
                                 restart=1 if p.get("guard_restart_round") == rnd else 0,
                                 trim=(p.get("trim") or [0] * n)[rnd - 1]),
            "snapshot_before": synth_snapshot(reg, ts, (p["after_cached"][rnd - 2] if rnd > 1 else 0.0),
                                              (p["after_committed"][rnd - 2] if rnd > 1
                                               else float(t["AT_REST_D3_COMMITTED_GIB"])),
                                              ["127.0.0.1:52000"], dmesg=dmesg_final),
            "snapshot_during": synth_snapshot(reg, ts, p["after_cached"][rnd - 1],
                                              p["after_committed"][rnd - 1], ["127.0.0.1:52000"],
                                              dmesg=dmesg_final),
            "snapshot_after": synth_snapshot(
                reg, ts, p["after_cached"][rnd - 1], p["after_committed"][rnd - 1],
                ["127.0.0.1:52000"],
                registration=p.get("after_registration", ["ready"] * n)[rnd - 1],
                error_code=p.get("after_error_code", [None] * n)[rnd - 1],
                dmesg=dmesg_final,
                models=[] if dead else [_subject(reg)["d3_model_id"]]),
        })
    if not served_alive:
        serve["unreachable"] = None
    verdict_hint = dict((c, v) for c, _d, v in SYNTHETICS)[case]
    keep = verdict_hint in ("ADMIT", "VOID")
    if keep:
        last_round = rounds[-1]
        pr = restore_record(reg, "keep", ts,
                            synth_serve(reg, "d3", ts=ts, pool=dict(last_round["snapshot_after"]),
                                        registration=last_round["snapshot_after"]["registration"]),
                            last_round=last_round,
                            rollback_file=os.path.join(
                                reg["artifact_paths"].get("host_dir",
                                                          "/home/austinsr/apu-d3-distinct-20261208"),
                                "keep-d3.json"),
                            rollback_sha256=_subject(reg)["d3_deck_sha256"],
                            rollback_note="subject deck kept served, as the registered consequence "
                                          "prescribes for an ADMIT or a VOID")
    else:
        pr = _d0_end_state(reg, ts)
    summ = {"schema": SCHEMA, "window": reg["window"], "runid": runid,
            "started_utc": ts, "ended_utc": ts, "wall_s": _summary_wall(reg, serve, rounds, ts),
            "deadline_s": dv["deadline_s"],
            "mode": mode, "url": reg["host"]["url"], "prereg_sha256": sha_of(reg),
            "gate": {"decision": decision, "checks": checks, "state": st},
            "serve": serve, "rounds": rounds, "post_restore": pr}
    return summ


def synth_sessions(reg, runid, rnd, p, ts):
    """The four session records for one round, from the registered prompt rule (so V1 can rebuild them)."""
    t = shape(reg)
    prompt, _salt = prompt_for(runid, rnd, reg)
    sha = hashlib.sha256(prompt.encode()).hexdigest()
    dead = p.get("dead_from", int(t["ROUNDS"]) + 1) <= rnd
    warm = p.get("warm_from", int(t["ROUNDS"]) + 1) <= rnd
    out = []
    for k in range(1, int(t["SESSIONS_PER_ROUND"]) + 1):
        usage = {"prompt_tokens": int(t["TOKENS_PER_SESSION"]), "completion_tokens": int(t["max_tokens"]),
                 "completion_tokens_details": {"reasoning_tokens": 0},
                 "prompt_tokens_details": {"audio_tokens": 0,
                                           "cached_tokens": (int(t["TOKENS_PER_SESSION"]) - 8) if warm
                                           else 0}}
        out.append({
            "label": "s%d" % k, "ok": not dead,
            "http_status": 200 if not dead else 503,
            "error": None if not dead else "HTTP 503: model residency is waiting for capacity",
            "prompt_sha256": sha, "prompt_bytes": len(prompt.encode()),
            "prompt_tokens": int(t["TOKENS_PER_SESSION"]) if not dead else None,
            "completion_tokens": int(t["max_tokens"]) if not dead else None,
            "cached_tokens": (None if dead else
                              int(usage["prompt_tokens_details"]["cached_tokens"])),
            "usage": usage if not dead else {},
            "started_utc": ts, "finished_utc": ts,
            "wall_s": float(t["MIN_COLD_ROUND_WALL_S"]) if not warm and not dead else
                      (0.4 if dead else 13.8),
            "response": None if not dead else
            '{"error":{"code":8,"message":"model residency is waiting for capacity","type":'
            '"server_error"},"loom":{"registration":"failed","error_code":8}}'})
    return out


def in_flight(reg, case, ts=None):
    """The one legal in-flight shape: the same summary with `post_restore` replaced by the pending marker.

    The driver writes this at run start and replaces it at settle, so V0 has to judge it — and the only way
    to test V0 against a run that has served and started rounds is to build it here (the ancestor's
    `create_summary`/`in_flight` pair, kept)."""
    ts = ts or _SYNTH_TS
    summ = synth_summary(reg, case, ts=ts)
    return dict(summ, post_restore={"pending": True})


def _summary_wall(reg, serve, rounds, ts=None):
    """The summary's `wall_s`, derived from the records the run actually holds.

    The earlier window shipped a summary whose top-level `wall_s` was 3.0 while its own serve record said
    12.0 s and its six rounds summed to 705.9 s — a number typed in rather than read, which V5 then
    "measured" and passed. Deriving it here means the headline can never disagree with the evidence under
    it: everything the run recorded plus the gaps between rounds. The fixture has no gaps, so its value is
    exactly the sum of its records; a live run passes the real start/end stamps and gets the true elapsed
    time (and a run that hangs trips V5 instead of hiding behind a typed 3.0)."""
    seconds = _serve_wall(reg, serve["arm"], ts, serve.get("wall_s"))
    return seconds + sum(f(r.get("wall_s")) or 0.0 for r in rounds)


def restore_record(reg, action, ts, serve, last_round=None, rollback_file=None, rollback_sha256=None,
                   rollback_note=None):
    """The ONE builder for `post_restore` — the end state a run leaves behind (keep, served, or pending).

    Its body is the serve record that produced the end state, so a live run's end state and a fixture's end
    state are assembled identically (the earlier windows hand-wrote this dict in two places and they
    disagreed). `last_round` lets a `keep` record carry the last measured snapshot instead of re-reading the
    pool at some later moment, which is what the registered arm rule asks for: the state the window measured
    IS the thing being certified, not a fresh sample taken after the fact.
    """
    if action not in ("keep", "served"):
        raise ValueError("action must be keep|served, got %r" % action)
    s = _subject(reg)
    snap = (last_round or {}).get("snapshot_after") or {}
    workdir = (reg.get("artifact_paths") or {}).get("host_dir", "/home/austinsr/apu-d3-distinct-20261208")
    vram_used, vram_total = (snap.get("vram_used_gib"), snap.get("vram_total_gib"))
    if vram_used is None:
        vram_used, vram_total = serve.get("vram_used_gib"), serve.get("vram_total_gib")
    return {
        "action": action, "deck": serve["deck"], "deck_sha256": serve["deck_sha256"],
        "program_sha256": serve["program_sha256"],
        "program_sha_ok": serve["program_sha256"] == s["program_sha256"],
        "models": serve["models"], "models_http": serve["http"],
        "models_non_empty": serve["models_non_empty"],
        "registration": snap.get("registration") or serve["registration"],
        "compile_errors": snap.get("compile_errors", serve["compile_errors"]),
        "error_code": snap.get("error_code", serve["error_code"]),
        "completion_probe": serve["completion_probe"],
        "units": serve["units"], "units_active": all(v == "active" for v in serve["units"].values()),
        "unit": serve["unit"],
        "dmesg_gpu_events": snap.get("dmesg_gpu_events", serve["dmesg_gpu_events"]),
        "vram_raw": snap.get("vram_raw", serve["vram_raw"]),
        "vram_used_gib": vram_used, "vram_total_gib": vram_total,
        "pool": snap or serve.get("pool"),
        "peers": (snap.get("peers") if snap else serve.get("peers")) or [],
        "peers_raw": snap.get("peers_raw") if snap else serve.get("peers_raw") or _SS_ROW % "127.0.0.1:52000",
        "finished_utc": ts,
        "log": serve["log"],
        "rollback_file": rollback_file or os.path.join(workdir, "%s-%s.json" % (ts.replace(":", ""), action)),
        "rollback_sha256": rollback_sha256 or serve["deck_sha256"],
        "rollback_note": rollback_note or "no rollback note recorded",
    }


def _d0_end_state(reg, ts=None, serve=None):
    """The registered d0 end state — `restore_record` with the d0 serve record and row-18's rollback pair."""
    ts = ts or _SYNTH_TS
    if serve is None:
        pool = synth_snapshot(reg, ts, 0.0, float(reg["thresholds"]["AT_REST_D3_COMMITTED_GIB"]),
                              ["127.0.0.1:52000"], registration="ready",
                              models=[_subject(reg)["d0_model_id"]])
        serve = synth_serve(reg, "d0", ts=ts, pool=pool)
    return restore_record(reg, "served", ts, serve,
                          rollback_file=os.path.join(
                              reg["serve_and_end_state"].get("restore_workdir",
                                                             "/home/austinsr/deploy/pool64"),
                              "inkling-apu-pool64.json"),
                          rollback_sha256=_subject(reg)["d0_deck_sha256"],
                          rollback_note="the registered d0 deck, served through the pinned route (the "
                                        "REFUSE consequence this window declares in advance)")


SYNTH_RUNID = dict((c, "20261208T150000Z-%s" % c) for c, _d, _v in SYNTHETICS)
SYNTH_RUNID["live"] = "20261208T125631Z"


def write_synthetics(path=None):
    """Write every synthetic summary through the real write path and return the written paths.

    Shared by `--selftest` and `--dry-run`: the dry run must render the exact files selftest asserts on, not
    a second in-memory copy (trap 36: never judge a file you did not write in this invocation)."""
    path = path or doc_path()
    reg, _sha = load_registration(path)
    out = []
    for case, _desc, _verdict in SYNTHETICS:
        d = os.path.join(SYNTH_DIR, case)
        write_summary(d, "summary.json", synth_summary(reg, case))
        out.append(os.path.join(d, "summary.json"))
    return out
def selftest(want=7, render_tables=False, path=None):
    """Every registered rule proven to fail and to pass, using the real evaluator and the real writer.

    Seven parts, each one a defect this lane has already been billed for:
      1. the registration is internally complete — every gate check has an implementation, every field list
         is non-empty, every threshold has a stated derivation (`thresholds`/`rule` vs the
         `threshold_derivations` block);
      2. `base_state()` and the registered `gate.state_fields` are the same set, and `shape()`/`derived()`
         reproduce the registered bounds (the "gate table that disagreed with the registered one" class);
      3. hollow fields: nulling any single gate state field REFUSES the gate — a missing measurement may
         never read as a pass;
      4. every synthetic case's summary is written through `write_summary`, read back, and judged by the real
         `evaluate()` — the on-disk artifact must itself be complete and must give the registered verdict;
      5. V6 pairing: a summary carrying someone else's `prereg_sha256` is VOID (the ancestor's cross-window
         match);
      6. the source contains no mean/average/median (`measurement.aggregation` registers max + classification);
      7. `results/LATEST` resolves to the run directory just written, and `results/synth` never steals it.
    """
    path = path or doc_path()
    reg, sha = load_registration(path)
    src = open(os.path.abspath(__file__)).read()
    checks = []

    def Check(name, ok, detail=""):
        checks.append((name, ok, detail))

    # 1. registration completeness
    Check("gate checks all implemented", set(GATE_IMPL) == set(c["id"] for c in reg["gate"]["checks"]),
          "%d registered, %d implemented" % (len(reg["gate"]["checks"]), len(GATE_IMPL)))
    Check("every check states a rule and a registered value",
          all(c.get("rule") and c.get("registered") not in (None, "") for c in reg["gate"]["checks"]))
    Check("threshold derivations registered", set(reg["thresholds"]) == set(reg["threshold_derivations"]),
          "%d thresholds, %d derivations" % (len(reg["thresholds"]), len(reg["threshold_derivations"])))
    Check("failure signatures cover every rule that classifies a result",
          set(reg["failure_signatures"])
          == {"E1_terminal_deck_state", "E2_committed_over_ceiling", "E3_cached_over_content",
              "E4_guard_intervention", "V4_gpu_health", "V7_unexplained_serve_restart",
              "V8_warm_round"},
          ",".join(sorted(reg["failure_signatures"])))
    Check("every verdict has a consequence",
          all(reg["consequence"].get(k) for k in ("admit", "refuse", "void", "ledger_placement")))
    void_rows, refuse_rows = registered_rule_rows(reg)
    Check("the registered precedence yields the rule ids", len(void_rows) + len(refuse_rows)
          == len([e for e in reg["decision_rule"]["precedence"] if not e.startswith("otherwise")]),
          "%d void + %d refuse rules" % (len(void_rows), len(refuse_rows)))

    # 2. the shape and the derivation chain
    d = shape(reg)
    Check("shape() carries the registered prompt shape",
          d.get("endpoint") == reg["measurement"]["shape"]["endpoint"]
          and int(d["max_tokens"]) == int(reg["measurement"]["shape"]["max_tokens"])
          and int(d["ROUNDS"]) == int(reg["thresholds"]["ROUNDS"]), json.dumps(d)[:120])
    dv = derived(reg)
    Check("derived() rate == max(measured, physical)",
          dv["max_cached_bytes_per_token"] == max(dv["measured_cache_bytes_per_token"],
                                                  dv["physical_bytes_per_token"]))
    Check("the two E3 bounds agree", abs(dv["e3_bound_gib"] - dv["e3_bound_via_rate_gib"]) < 0.01,
          "%.6f vs %.6f" % (dv["e3_bound_gib"], dv["e3_bound_via_rate_gib"]))
    Check("the committed projection matches the registered number",
          abs(dv["projection_full_accumulation_gib"]
              - (float(reg["thresholds"]["AT_REST_D3_COMMITTED_GIB"])
                 + int(reg["thresholds"]["ROUNDS"]) * dv["per_round_committed_gib"])) < 1e-9,
          "%.6f" % dv["projection_full_accumulation_gib"])
    Check("base_state matches the registered state_fields",
          set(base_state(reg)) == set(reg["gate"]["state_fields"]) | {"moments"})

    # 3. hollow fields
    st = synth_state(reg)
    decision, _rows = build_gate(st, reg)
    Check("the reference gate state passes", decision == "PASS")
    for field in ("hostname", "units", "serve_processes", "serve_unit", "serve_unit_raw", "guard_unit",
                  "guard_unit_raw", "guard_trim_cached_gib", "ss_established_raw", "ss_established",
                  "controller_peer", "vram_raw", "dmesg_gpu_events", "models", "pool"):
        broke = dict(st)
        broke[field] = None
        d2, _ = build_gate(broke, reg)
        Check("hollow %s refuses the gate" % field, d2 == "REFUSE", str(d2))
    moved = dict(st)
    moved["guard_unit"] = dict(st["guard_unit"], model=_subject(reg)["d0_model_id"])
    Check("a guard watching the other deck refuses the gate",
          build_gate(moved, reg)[0] == "REFUSE")

    # 4. the synthetic cases, written and read back through the real paths
    expect = dict((c, v) for c, _d, v in SYNTHETICS)
    Check("every documented case has data and an expectation",
          set(expect) == set(SYNTH_RUNID) - {"live"} == set(case_data(reg)), ",".join(sorted(expect)))
    for case, _desc, want_verdict in SYNTHETICS:
        summ = synth_summary(reg, case)
        d = os.path.join(SYNTH_DIR, case)
        write_summary(d, "summary.json", summ)
        back = json.load(open(os.path.join(d, "summary.json")))
        Check("round-trip %s" % case, back == json.loads(json.dumps(summ)))
        rows, verdict = evaluate(back, reg, sha)
        Check("evaluate(%s) == %s" % (case, want_verdict), verdict == want_verdict,
              "got %s (%s)" % (verdict, _first_fail(rows)))
        if render_tables:
            _render_to(d, back, reg, sha)
    # in flight
    Check("in-flight clean is ADMIT",
          evaluate(in_flight(reg, "clean"), reg, sha)[1] == "ADMIT")
    Check("in-flight gpu is VOID",
          evaluate(in_flight(reg, "gpu"), reg, sha)[1] == "VOID")

    # 5. the cross-window match
    aliased = json.loads(json.dumps(synth_summary(reg, "clean")))
    aliased["prereg_sha256"] = "de96af247ee8f081c19390e03e96334e312e9151e5a1594b18ca89cc7e7d8558"
    rows, verdict = evaluate(aliased, reg, sha)
    Check("a summary from another registration is VOID", verdict == "VOID", _first_fail(rows))
    Check("the d3pool ancestor's registered sha is NOT ours",
          aliased["prereg_sha256"] != sha, sha[:16])

    # 6. the aggregation is the registered one
    Check("no mean/average/median/statistics in the analyzer's code",
          not re.search(r"\b(mean|average|median|statistics)\b", _code_only(src), re.I),
          "measurement.aggregation registers max() + classification (trap 20); the grep runs on code "
          "tokens so the sentence that asserts it cannot fail it")

    # 7. the pointer
    probe = os.path.join(RESULTS, "20261208T150000Z")
    probe_summary = synth_summary(reg, "clean")
    written = write_summary(probe, "summary.json", probe_summary)
    _render_to(probe, probe_summary, reg, sha)
    link = os.path.join(RESULTS, "LATEST")
    Check("results/LATEST follows a timestamped run dir",
          os.path.islink(link) and os.path.realpath(link) == os.path.realpath(probe),
          os.readlink(link) if os.path.islink(link) else "missing")
    Check("a run directory holds the summary.json + analysis.txt pair",
          written == os.path.join(probe, "summary.json") and
          os.path.isfile(written) and os.path.isfile(os.path.join(probe, "analysis.txt")),
          sorted(os.listdir(probe)))
    write_summary(os.path.join(SYNTH_DIR, "clean"), "summary.json", synth_summary(reg, "clean"))
    Check("a fixture directory does not steal the pointer",
          os.path.islink(link) and os.path.realpath(link) == os.path.realpath(probe),
          "results/synth is a fixture directory, not a run (trap 36)")

    bad = [c for c in checks if not c[1]]
    print("selftest: %d checks, %d failed" % (len(checks), len(bad)))
    for name, _ok, detail in bad:
        print("  FAIL %s %s" % (name, detail))
    return 1 if bad else 0


def _code_only(src):
    """`src` with comments and string literals removed — the vocabulary checks must test the code an
    evaluator runs, not the prose around it (otherwise the assertion that says "no mean" is itself a
    match for "mean", and every other docstring word counts as a rule)."""
    import tokenize, io
    keep = []
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type in (tokenize.COMMENT, tokenize.STRING, tokenize.NL, tokenize.NEWLINE,
                        tokenize.INDENT, tokenize.DEDENT):
            continue
        keep.append(tok.string)
    return " ".join(keep)


def _first_fail(rows):
    return ", ".join("%s=%s" % (r["id"], r["status"]) for r in rows if r["status"] == "FAIL") or "no FAIL"


def _render_to(result_dir, summ, reg, sha):
    """Evaluate, render and write `analysis.txt` next to a summary; returns the rendered text."""
    rows, verdict = evaluate(summ, reg, sha)
    text = render(rows, verdict, summ, reg, sha)
    write_summary(result_dir, "analysis.txt", text)
    return text


def render_dry_run(path=None):
    """Render every synthetic case to its own results/synth/<case>/analysis.txt and print them.

    Shares the write path and the renderer with `--selftest` (and therefore with a live run), so a dry run
    shows the real file rather than an in-memory draft — the ancestor's `--dry-run` built summaries in
    memory and rendered them without writing them, so a real attempt never exercised the write path that
    produced the file being reviewed.
    """
    path = path or doc_path()
    reg, sha = load_registration(path)
    out = []
    for case, _desc, _verdict in SYNTHETICS:
        summ = synth_summary(reg, case)
        d = os.path.join(SYNTH_DIR, case)
        write_summary(d, "summary.json", summ)
        out.append(_render_to(d, summ, reg, sha))
    return out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    path = None
    if "--prereg" in argv:
        i = argv.index("--prereg")
        path = argv[i + 1]
        del argv[i:i + 2]
    if "--print-rule" in argv:
        reg, sha = load_registration(path)
        print(json.dumps(reg, indent=1))
        return 0
    if "--selftest" in argv:
        return selftest(path=path, render_tables=True)
    if "--dry-run" in argv:
        for text in render_dry_run(path):
            print(text)
        return 0
    if not argv:
        print(__doc__.rstrip())
        return 2
    reg, sha = load_registration(path)
    rc = 0
    for target in argv:
        rows, verdict, summ = judge(target, reg, sha)
        text = render(rows, verdict, summ, reg, sha)
        out = target if os.path.isdir(target) else os.path.dirname(os.path.abspath(target))
        write_summary(out, "analysis.txt", text)
        print(text)
        rc = rc or (0 if verdict in ("ADMIT", "REFUSE") else 1)
    return rc


def judge(target, reg, sha):
    """Read one summary and judge it — the only route from a summary file to a verdict."""
    doc = open(target).read() if os.path.isfile(target) else (target or "")
    summ = json.loads(doc)
    return evaluate(summ, reg, sha) + (summ,)


if __name__ == "__main__":
    sys.exit(main())
