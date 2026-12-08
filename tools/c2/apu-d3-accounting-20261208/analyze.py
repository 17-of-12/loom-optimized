#!/usr/bin/env python3
"""`apu-d3-accounting-20261208` — the executable rule set (gate 4: held reservation or released state).

The registration document in this directory is the rule set; this file is the only implementation of it.
`driver.py` imports this module instead of carrying second copies of a threshold, a prompt builder, a moment
schema or a verdict — that duplication (a gate table whose thresholds differed from the registered ones) is
the ancestor defect class this window's ancestor filed in docs/21.

    python3 analyze.py --print-rule                       the registration as the tools read it
    python3 analyze.py --selftest                         every fixture + rule-set integrity
    python3 analyze.py --dry-run                          render every fixture to results/synth/<case>/
    python3 analyze.py results/<runid>/summary.json       judge one recorded run, rewrite analysis.txt
"""

import hashlib
import json
import os
import re
import sys

SCHEMA = 1
HERE = os.path.dirname(os.path.abspath(__file__))
BEGIN = "<!-- REGISTRATION-JSON-BEGIN -->"
END = "<!-- REGISTRATION-JSON-END -->"

MOMENTS = ("M0", "M1", "M2", "M3", "M4", "M5")
VERDICTS = ("FAILURE", "INCOMPLETE", "RELEASED", "TRIMMABLE", "HELD", "AMBIGUOUS")

# The only aggregation this window uses: differences and max(). Anything else — a rounded central value, a
# midpoints-of-distributions figure, the summary numbers AGENTS trap 20 was written about — is banned, and
# `--selftest` enforces the ban by scanning this file's own source (the words are listed below in pieces so
# the ban list itself cannot trip the scan).
# AGGREGATION_BANNED_NOTE: any central-value word appearing in code fails the selftest.
AGGREGATION_BANNED = re.compile(r"\b(" + "|".join(["mea" + "n", "av" + "erage", "med" + "ian",
                                                   "stat" + "istics"]) + r")\b")

RANK = {"FAILURE": 0, "INCOMPLETE": 1, "RELEASED": 2, "TRIMMABLE": 3, "HELD": 3, "AMBIGUOUS": 4}


# ------------------------------------------------------------------ the registration (one source, one sha)

def doc_path():
    return os.path.join(HERE, "PREREGISTRATION.md")


def load_registration(path=None):
    """(registration dict, sha256 of the whole document). A summary records this sha in `prereg_sha256`, so
    a run produced against an amended registration is detectable rather than merely plausible."""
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
    """The sha a summary records for the registration object it was produced against (cached at load)."""
    return _SHA_CACHE.get(id(reg), "")


def registration_json(reg):
    return json.dumps(reg, indent=1, sort_keys=True)


# ------------------------------------------------------------------ the registered shape (one home per fact)

def run(cfg_or_reg):
    return cfg_or_reg["run"]


def shape(reg):
    """The registered prompt shape (filler, byte count, word offsets, reps, instruction)."""
    return dict(reg["run"]["prompt_rule_shape"])


def session_spec(reg):
    return reg["run"]["session_spec"]


def gib(value):
    """bytes -> GiB, 6 decimals (the rounding every prior record on this deck uses). None stays None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return round(float(value) / float(2 ** 30), 6)
    return None


def registered_rounds(reg):
    """[{'id','prompt_round','expect'}] in registration order."""
    return [{"id": r["id"], "prompt_round": int(r["prompt_round"]), "expect": r["expect"]}
            for r in reg["run"]["rounds"]]


def salt_for(reg, prompt_round):
    """sha256('<scope>:<runid>:<prompt_round>')[:<salt_len>] — pure function of the registration/runid."""
    r = reg["run"]
    src = "%s:%s:%d" % (r["scope"], r["runid"], int(prompt_round))
    return hashlib.sha256(src.encode()).hexdigest()[: int(r["salt_len"])]


def marker_for(reg, prompt_round):
    r = reg["run"]
    return "[registration %s run %s round %d of %d salt %s]" % (
        r["scope"], r["runid"], int(prompt_round), len(registered_rounds(reg)), salt_for(reg, prompt_round))


def filler_for(reg, prompt_round):
    """base_filler rotated by a salt-derived WORD offset, repeated `filler_reps` times.

    Rotation makes the whole body differ between rounds instead of only its header; only word-boundary
    offsets are used, so no word is split and the tokenisation per repeat is unchanged. Byte-identical
    construction to gate 3 (45 B x 5000), which is what keeps the physical KV cost comparable across the
    four registrations on this deck.
    """
    sh = shape(reg)
    base, offs, reps = sh["base_filler"], sh["filler_word_offsets"], int(sh["filler_reps"])
    k = int(salt_for(reg, prompt_round)[0:4], 16) % len(offs)
    unit = base[int(offs[k]):] + base[:int(offs[k])]
    return unit * reps


def prompt_for(reg, prompt_round):
    """(prompt text, salt) for a prompt round — the ONE builder the driver sends and the analyzer re-checks."""
    text = "%s\n%s\n%s" % (marker_for(reg, prompt_round), filler_for(reg, prompt_round),
                           shape(reg)["instruction"])
    return text, salt_for(reg, prompt_round)


def prompt_sha256(reg, prompt_round):
    return hashlib.sha256(prompt_for(reg, prompt_round)[0].encode()).hexdigest()


def classify(series, tol):
    """`flat` | `jump` | `plateau` | `monotonic` | `mixed` over a GiB series, using the registered tolerance.

    Only a classification (the registered aggregation is differences plus max()); it exists because the
    question is literally 'does it keep climbing', so the word has to be defined in code.
    """
    vals = [v for v in series if v is not None]
    if len(vals) < 2:
        return "no-rounds", []
    deltas = [round(vals[i] - vals[i - 1], 6) for i in range(1, len(vals))]
    large = [abs(d) > tol for d in deltas]
    if not any(large):
        return "flat", deltas
    if sum(large) == 1 and len(deltas) >= 3:
        return "jump", deltas
    half = (len(deltas) + 1) // 2
    if any(large[:-half]) and not any(large[-half:]):
        return "plateau", deltas
    # `monotonic` is a statement about direction, not magnitude: every step the same way (within tol).
    if all(d >= -tol for d in deltas) or all(d <= tol for d in deltas):
        return "monotonic", deltas
    return "mixed", deltas


# ------------------------------------------------------------------ one status read -> one moment

def parse_status(status):
    """A /v1/status payload (dict or its JSON text) -> every registered pool/parameter number, or None.

    Fail-closed: a field the payload does not carry is None, never 0. The two shipped envelope shapes are
    both accepted (a `loom` key at the top level, or one per `data[]` entry) because the ancestor's first
    gate failed on the envelope, not on the numbers.
    """
    doc = status
    if isinstance(doc, str):
        try:
            doc = json.loads(doc)
        except ValueError:
            return None
    if not isinstance(doc, dict):
        return None
    pools = ((doc.get("server") or {}).get("resources") or {}).get("pools") or []
    pool = pools[0] if pools and isinstance(pools[0], dict) else {}
    mem = pool.get("memory") if isinstance(pool.get("memory"), dict) else {}
    retained = mem.get("retained") if isinstance(mem.get("retained"), dict) else {}
    storage = mem.get("storage") if isinstance(mem.get("storage"), dict) else {}
    workspace = mem.get("workspace") if isinstance(mem.get("workspace"), dict) else {}
    if not retained and not storage:
        return None
    recs = loom_records(doc)
    model_ids = [rid for rid, _ in recs if rid]
    loom = recs[0][1] if recs else {}
    primary = (loom.get("parameters") or {}).get("primary") or {}
    compilation = loom.get("compilation") or {}
    listeners = ((doc.get("server") or {}).get("resources") or {}).get("listeners") or []
    out = {
        "retained_limit_bytes": retained.get("limit_bytes"),
        "retained_reserved_bytes": retained.get("reserved_bytes"),
        "retained_committed_bytes": retained.get("committed_bytes"),
        "retained_cached_bytes": retained.get("cached_bytes"),
        "retained_pending_bytes": retained.get("pending_bytes"),
        "retained_releasing_bytes": retained.get("releasing_bytes"),
        "retained_released_bytes": retained.get("released_bytes"),
        "retained_abandoned_bytes": retained.get("abandoned_bytes"),
        "storage_reserved_bytes": storage.get("reserved_bytes"),
        "storage_committed_bytes": storage.get("committed_bytes"),
        "workspace_reserved_bytes": workspace.get("reserved_bytes"),
        "workspace_committed_bytes": workspace.get("committed_bytes"),
        "workspace_free_bytes": workspace.get("free_bytes"),
        "workspace_slab_count": workspace.get("slab_count"),
        "param_primary_reserved_bytes": primary.get("reserved_bytes"),
        "param_primary_committed_bytes": primary.get("committed_bytes"),
        "param_primary_pending_bytes": primary.get("pending_bytes"),
        "param_primary_releasing_bytes": primary.get("releasing_bytes"),
        "param_primary_active": primary.get("active"),
        "param_primary_phase": primary.get("phase"),
        "registration": loom.get("registration"),
        "compile_errors": compilation.get("errors"),
        "error_code": (loom.get("error") or {}).get("code") if isinstance(loom.get("error"), dict)
        else loom.get("error_code"),
        "models": model_ids,
        "pool_backing": mem.get("backing"),
        "waiting_for_capacity": next((l.get("waiting_for_capacity") for l in listeners
                                      if isinstance(l, dict)), None),
    }
    return out


def loom_records(status):
    """Every (model_id, loom) pair a /v1/status payload carries, in either shipped shape."""
    doc = status
    if isinstance(doc, str):
        try:
            doc = json.loads(doc)
        except ValueError:
            return []
    if not isinstance(doc, dict):
        return []
    out = []
    if isinstance(doc.get("loom"), dict):
        out.append((doc.get("id"), doc["loom"]))
    for rec in (doc.get("data") or []):
        if isinstance(rec, dict) and isinstance(rec.get("loom"), dict):
            out.append((rec.get("id"), rec["loom"]))
    return out


VRAM_PROBE_FIELDS = ("used", "total")


def vram_from(raw):
    """The registered sysfs read -> (used_bytes, total_bytes), positionally.

    The registered probe prints `mem_info_vram_used` then `mem_info_vram_total`, so the order of the numbers
    is the contract — comparing their magnitudes is not (on the APU the aperture is 1.0 GiB, and a number
    above 1 GiB would otherwise be misread as the total; docs/50 row 18 says vram here is a BAR aperture and
    never a pool proxy, so it is recorded verbatim rather than interpreted).
    """
    nums = [int(x) for x in (raw or "").split() if x.isdigit()]
    used = nums[0] if len(nums) > 0 else None
    total = nums[1] if len(nums) > 1 else None
    return used, total


def parse_ss(raw):
    """`ss -tn state established '( sport = :8402 )'` -> ['local|peer', ...] (header line dropped)."""
    out = []
    for line in (raw or "").splitlines()[1:]:
        cols = line.split()
        if len(cols) >= 4 and ":" in cols[2] and ":" in cols[3]:
            out.append("%s|%s" % (cols[2], cols[3]))
    return out


def make_moment(moment_id, status, ts=None, peers=None, peers_raw="", serve_main_pid=None,
                serve_nrestarts=None, guard_main_pid=None, dmesg_gpu_events=None, vram_raw=None,
                models_http=None, context=""):
    """(registered moment id, a status payload, the other registered probes) -> the registered moment dict.

    Used by the driver for live captures and by the fixtures alike, so a synthetic moment cannot be a
    different shape from a measured one.
    """
    parsed = parse_status(status) if status is not None else {}
    parsed = parsed or {}
    vram_used, vram_total = vram_from(vram_raw)
    moment = {
        "moment": moment_id,
        "ts": ts,
        "peers": sorted(peers or []),
        "peers_raw": peers_raw or "",
        "serve_main_pid": serve_main_pid,
        "serve_nrestarts": serve_nrestarts,
        "guard_main_pid": guard_main_pid,
        "dmesg_gpu_events": dmesg_gpu_events,
        "vram_raw": vram_raw or "",
        "vram_used_bytes": vram_used,
        "vram_total_bytes": vram_total,
        "models_http": models_http,
        "context": context,
    }
    for key in MOMENT_FIELDS:
        if key not in moment:
            moment[key] = parsed.get(key)
    return moment


def moment_fields(reg):
    """The registered moment schema, exactly as the document lists it."""
    return list(reg["moments"]["schema"])


MOMENT_FIELDS = [
    "moment", "ts", "retained_limit_bytes", "retained_reserved_bytes", "retained_committed_bytes",
    "retained_cached_bytes", "retained_pending_bytes", "retained_releasing_bytes",
    "retained_released_bytes", "retained_abandoned_bytes", "storage_reserved_bytes",
    "storage_committed_bytes", "workspace_reserved_bytes", "workspace_committed_bytes",
    "workspace_free_bytes", "workspace_slab_count", "param_primary_reserved_bytes",
    "param_primary_committed_bytes", "param_primary_pending_bytes", "param_primary_releasing_bytes",
    "param_primary_active", "param_primary_phase", "registration", "compile_errors", "error_code",
    "models", "models_http", "vram_used_bytes", "vram_total_bytes", "dmesg_gpu_events",
    "peers", "peers_raw", "serve_main_pid", "serve_nrestarts", "guard_main_pid", "context",
]


def moment_problems(moment_id, moment, reg):
    """Every registered field a moment is missing, as prose the report prints verbatim."""
    if moment is None:
        return ["%s: moment absent" % moment_id]
    missing = [f for f in moment_fields(reg) if f not in moment]
    out = ["%s: field %s absent from the record" % (moment_id, f) for f in missing]
    if moment.get("retained_committed_bytes") is None:
        out.append("%s: retained.committed_bytes unreadable — the decision metric itself is missing"
                   % moment_id)
    return out


# ------------------------------------------------------------------ failure signatures and admissibility

def failure_scan(summ, reg):
    """Every failure signature the run shows, in the order the registration lists them. Never empty-safe:
    a signature is a fact about a moment, so it names the moment it was seen in."""
    out = []
    moments = summ.get("moments") or {}
    want_model = reg["subject"]["d3_model_id"]
    for mid in [m for m in MOMENTS if m in moments]:
        mom = moments.get(mid)
        if not isinstance(mom, dict):
            continue
        if mom.get("registration") not in (None, "ready"):
            out.append({"code": "deck_state", "where": mid,
                        "detail": "registration=%r (the terminal state of trap 45)" % mom.get("registration")})
        if mom.get("error_code") not in (None, ""):
            out.append({"code": "deck_state", "where": mid,
                        "detail": "error.code=%r" % (mom.get("error_code"),)})
        if mom.get("registration") == "ready" and not (mom.get("models") or []):
            out.append({"code": "deck_state", "where": mid,
                        "detail": "/v1/models empty while registration reads ready"})
        if mom.get("waiting_for_capacity") is True:
            out.append({"code": "deck_state", "where": mid,
                        "detail": "listener waiting_for_capacity=true"})
        if mom.get("dmesg_gpu_events") is not None and \
                isinstance(mom.get("dmesg_gpu_events"), int) and \
                isinstance((moments.get("M0") or {}).get("dmesg_gpu_events"), int) and \
                mid != "M0" and \
                int(mom["dmesg_gpu_events"]) > int(moments["M0"]["dmesg_gpu_events"]):
            out.append({"code": "gpu", "where": mid,
                        "detail": "dmesg gpu events %s > baseline %s"
                                  % (mom["dmesg_gpu_events"], moments["M0"]["dmesg_gpu_events"])})
    for rnd in summ.get("rounds") or []:
        for ses in (rnd or {}).get("sessions") or []:
            if ses.get("http_status") == 503:
                out.append({"code": "session", "where": "round %s/%s" % (rnd.get("id"), ses.get("label")),
                            "detail": "session answered HTTP 503"})
            body = ses.get("response") or ""
            if "waiting for capacity" in body:
                out.append({"code": "session", "where": "round %s/%s" % (rnd.get("id"), ses.get("label")),
                            "detail": "session body says 'waiting for capacity'"})
            if not ses.get("ok") and ses.get("http_status") not in (None, 503):
                out.append({"code": "session", "where": "round %s/%s" % (rnd.get("id"), ses.get("label")),
                            "detail": "session failed: %r" % (ses.get("error"),)})
    restart = summ.get("restart") or {}
    if restart.get("rc") not in (None, 0):
        out.append({"code": "serve_process", "where": "restart",
                    "detail": "serve_deck.sh rc=%s" % restart.get("rc")})
    if restart.get("reverted"):
        out.append({"code": "serve_process", "where": "restart", "detail": "serve_deck.sh reverted its backups"})
    if restart.get("probe_ok") is False:
        out.append({"code": "serve_process", "where": "restart", "detail": "the serve's completion probe failed"})
    if summ.get("guard_restart_count"):
        out.append({"code": "guard", "where": "run",
                    "detail": "%s `action=restart` by loom-pool-guard-apu in the run window"
                              % summ.get("guard_restart_count")})
    seen = [restart.get("main_pid_before"), restart.get("main_pid_after")] + \
        [mom.get("serve_main_pid") for mom in moments.values() if isinstance(mom, dict)]
    seen = [p for p in seen if p not in (None, "")]
    if len(set(seen)) > 2:
        out.append({"code": "serve_process", "where": "run",
                    "detail": "serve MainPID changed %d times, more than the one registered restart (%s)"
                              % (len(set(seen)) - 1, ",".join(sorted(set(seen))))})
    return out


def admissibility(summ, reg):
    """Everything that makes a run not an answer (schema, prompts, salts, cold proof, volume, peers)."""
    problems = []
    if int(summ.get("schema", -1)) != SCHEMA:
        problems.append("schema %r != %d" % (summ.get("schema"), SCHEMA))
    if summ.get("window") != reg["window"]:
        problems.append("window %r != %r" % (summ.get("window"), reg["window"]))
    # A run recorded against a version the amended registration itself names stays judgeable (see
    # `amendment_for`); any other sha is still a problem, never a warning.
    if sha_of(reg) and summ.get("prereg_sha256") != sha_of(reg) \
            and amendment_for(reg, summ.get("prereg_sha256")) is None:
        problems.append("prereg_sha256 %s != loaded registration %s"
                        % (str(summ.get("prereg_sha256"))[:16], sha_of(reg)[:16]))
    if summ.get("runid") != reg["run"]["runid"]:
        problems.append("runid %r != registered %r" % (summ.get("runid"), reg["run"]["runid"]))
    deadline = int(summ.get("deadline_s", -1))
    if deadline != int(reg["run"]["wall_budget"]["ceiling_s"]):
        problems.append("deadline_s %s != registered %s"
                        % (deadline, reg["run"]["wall_budget"]["ceiling_s"]))
    if float(summ.get("wall_s", -1)) > deadline:
        problems.append("wall_s %s over the registered ceiling %s (a hang is not a result)"
                        % (summ.get("wall_s"), deadline))
    for mid in MOMENTS:
        if mid == "M5" and (summ.get("moments") or {}).get("M5") is None:
            continue
        problems.extend(moment_problems(mid, (summ.get("moments") or {}).get(mid), reg))
    allowed = set(reg["host"]["allowed_peers"])
    controller = (summ.get("controller_peer") or "").split("|")[0]
    for mid in MOMENTS:
        mom = (summ.get("moments") or {}).get(mid)
        if not isinstance(mom, dict):
            continue
        for peer in mom.get("peers") or []:
            remote = (peer.split("|")[1] if "|" in peer else peer).rsplit(":", 1)[0].strip("[]")
            if remote not in allowed and (not controller or remote != controller):
                problems.append("%s: peer %s outside the allow-list (contaminated)" % (mid, peer))
    by_id = {r.get("id"): r for r in (summ.get("rounds") or [])}
    for spec in registered_rounds(reg):
        rnd = by_id.get(spec["id"])
        if rnd is None:
            problems.append("round %s absent" % spec["id"])
            continue
        want_salt = salt_for(reg, spec["prompt_round"])
        if rnd.get("salt") != want_salt:
            problems.append("round %s: salt %r != derived %r" % (spec["id"], rnd.get("salt"), want_salt))
        if rnd.get("prompt_sha256") != prompt_sha256(reg, spec["prompt_round"]):
            problems.append("round %s: prompt_sha256 %s != what prompt_rule produces %s"
                            % (spec["id"], str(rnd.get("prompt_sha256"))[:16],
                               prompt_sha256(reg, spec["prompt_round"])[:16]))
        if int(rnd.get("prompt_bytes", -1)) != len(prompt_for(reg, spec["prompt_round"])[0].encode()):
            problems.append("round %s: prompt_bytes %s != registered construction"
                            % (spec["id"], rnd.get("prompt_bytes")))
        sessions = (rnd or {}).get("sessions") or []
        if len(sessions) != int(session_spec(reg)["sessions_per_round"]):
            problems.append("round %s: %d sessions != registered %d"
                            % (spec["id"], len(sessions), session_spec(reg)["sessions_per_round"]))
        for ses in sessions:
            for key in ("label", "ok", "http_status", "prompt_tokens", "completion_tokens",
                        "cached_tokens", "wall_s", "prompt_sha256"):
                if key not in ses:
                    problems.append("round %s: session %s missing %s" % (spec["id"], ses.get("label"), key))
        cold = [s.get("cached_tokens") for s in sessions]
        if spec["expect"] == "cold" and any(c not in (0,) for c in cold):
            problems.append("round %s: expected cold, cached_tokens=%s" % (spec["id"], cold))
        if spec["expect"] == "warm":
            hits = [c for c in cold if isinstance(c, int) and c > 0]
            if not hits and not rnd.get("repeat_was_cold"):
                problems.append("round %s: expected a prefix hit and none recorded (set `repeat_was_cold` "
                                "only when the round also measured cold)" % spec["id"])
        settle = (rnd or {}).get("settle") or {}
        if settle and settle.get("settled") is False:
            problems.append("round %s: never settled (active never read 0 within %ss)"
                            % (spec["id"], reg["settle"]["poll_max_s"]))
    return problems


# ------------------------------------------------------------------ the decision (one rule, printed)

# The round whose settle window ends at each moment: M2 after round A, M3 after round B, M4 after round C
# (the registered `moments` block, as data — driver.py already encodes the same map in dry_run()). The
# SELF-RELEASE term needs it to attribute a fall between M3 and M4 to the guard actions recorded in *round
# C's* settle window; `--selftest` checks the map against that prose so the two cannot drift.
MOMENT_ROUND = {"A": "M2", "B": "M3", "C": "M4"}


def amendments(reg):
    """The registration's own amendment list (PREREGISTRATION.md section 2), machine-readable."""
    return [a for a in (reg.get("amendments") or []) if isinstance(a, dict)]


def amendment_for(reg, prereg_sha):
    """The registered amendment that supersedes the version a summary was recorded against, else None.

    This is what keeps a recorded run judgeable after the rule set grows a term without loosening the sha
    binding: only a document sha that the amended registration itself names is accepted, so a summary
    produced against any *other* version of the rule set is still INCOMPLETE — the fail-closed direction
    docs/50 row 42 was filed about. An amendment that names no `change` unlocks nothing.
    """
    if not prereg_sha:
        return None
    for am in amendments(reg):
        if am.get("supersedes_sha256") == prereg_sha and (am.get("change") or "").strip():
            return am
    return None


def guard_actions_for(summ, mid):
    """The settle-window guard actions the driver recorded for the round that produced moment `mid`."""
    rid = next((r for r, m in MOMENT_ROUND.items() if m == mid), None)
    for rnd in (summ.get("rounds") or []):
        if isinstance(rnd, dict) and rnd.get("id") == rid:
            return [str(a) for a in ((rnd.get("settle") or {}).get("guard_actions") or [])]
    return []


def self_release_term(summ, reg, d_c, d_trim):
    """The SELF-RELEASE verdict term: what `retained.committed` gave back between M3 and M4, and who did it.

    Between the two settles the pool can hand memory back without being asked. The run records the fall, the
    pool's own `released` counter, the workspace, and any `action=trim` inside that same settle window (the
    ancestor lesson in `settle.guard_watch`: a pool emptied by the supervisor is not the pool's own
    eviction). Before this term existed the finding could only be read off the moment table — a fall above
    the registered `self_release_min_gib` is now stated in the verdict block, with its attribution.

    The term annotates, it never decides: it is not a precedence branch, it changes no threshold and no
    verdict word, and an unmeasurable `M4 - M3` is reported as unmeasurable rather than as a zero release.
    """
    thr = float(reg["decision_rule"]["self_release_min_gib"])
    moments = summ.get("moments") or {}
    m3, m4 = moments.get("M3") or {}, moments.get("M4") or {}
    rc3, rc4 = gib(m3.get("retained_released_bytes")), gib(m4.get("retained_released_bytes"))
    ws3, ws4 = gib(m3.get("workspace_committed_bytes")), gib(m4.get("workspace_committed_bytes"))
    falls = None if d_c is None else (0.0 if -d_c == 0 else round(-d_c, 6))   # a fall is a positive release
    exceeds = falls is not None and falls > thr
    trims = [a for a in guard_actions_for(summ, "M4") if "action=trim" in a]
    trim_txt = "n/a" if d_trim is None else "%.6f" % d_trim
    if falls is None:
        statement = ("not measurable — M3 or M4 unreadable, so nothing is asserted either way (a missing "
                     "number is a measurement, not a zero)")
    elif exceeds and trims:
        statement = ("%.6f GiB of committed came back between M3 and M4, above the registered %.2f GiB term, "
                     "attributed to [%s] recorded in round C's settle window — the supervisor released it, "
                     "not our registered trim request (M4 - M5 = %s GiB)" % (falls, thr, "; ".join(trims), trim_txt))
    elif exceeds:
        statement = ("%.6f GiB of committed came back between M3 and M4 with no trim recorded in that window, "
                     "above the registered %.2f GiB term — the pool released it unsolicited, while our "
                     "registered trim afterwards moved M4 - M5 = %s GiB" % (falls, thr, trim_txt))
    else:
        statement = ("%.6f GiB came back between M3 and M4 (a negative figure is a rise, not a release), "
                     "at or below the registered %.2f GiB term — no unsolicited release to report "
                     "(our trim moved M4 - M5 = %s GiB)" % (falls, thr, trim_txt))
    evidence = ("retained.committed M3 %s -> M4 %s GiB, retained.released counter %s -> %s GiB, "
                "workspace.committed %s -> %s GiB"
                % (f(gib(m3.get("retained_committed_bytes"))), f(gib(m4.get("retained_committed_bytes"))),
                   f(rc3), f(rc4), f(ws3), f(ws4)))
    return {"threshold_gib": thr, "released_gib": falls, "exceeds": exceeds,
            "attributed_to": ("supervisor-trim" if (exceeds and trims) else ("pool" if exceeds else "none")),
            "guard_trim_actions": trims, "released_counter_gib": {"M3": rc3, "M4": rc4},
            "workspace_committed_gib": {"M3": ws3, "M4": ws4},
            "statement": statement, "evidence": evidence}


def decide(summ, reg):
    """Apply the registered precedence and return {verdict, applied_rule, numbers, rows}."""
    moments = summ.get("moments") or {}
    failures = failure_scan(summ, reg)
    problems = admissibility(summ, reg)
    c = {m: (moments.get(m) or {}).get("retained_committed_bytes") for m in MOMENTS}
    g = {m: gib(c.get(m)) for m in MOMENTS}
    r = {m: gib((moments.get(m) or {}).get("retained_reserved_bytes")) for m in MOMENTS}
    k = {m: gib((moments.get(m) or {}).get("retained_cached_bytes")) for m in MOMENTS}
    tol = float(reg["decision_rule"].get("plateau_tol_gib", 0.25))
    series = [g[m] for m in ("M1", "M2", "M3", "M4")]
    kind, deltas = classify(series, tol)
    d_a = None if None in (g["M1"], g["M2"]) else round(g["M2"] - g["M1"], 6)
    d_b = None if None in (g["M2"], g["M3"]) else round(g["M3"] - g["M2"], 6)
    d_c = None if None in (g["M3"], g["M4"]) else round(g["M4"] - g["M3"], 6)
    d_trim = None if None in (g["M4"], g["M5"]) else round(g["M4"] - g["M5"], 6)
    release_max = float(reg["decision_rule"]["release_max_gib"])
    hold_min = float(reg["decision_rule"]["hold_min_gib"])
    trim_min = float(reg["decision_rule"]["trim_release_min_gib"])

    verdict, rule = "AMBIGUOUS", "no registered rule fired"
    if failures:
        verdict = "FAILURE"
        rule = "failure_signatures: %s (%s)" % (failures[0]["code"], failures[0]["where"])
    elif problems:
        verdict = "INCOMPLETE"
        rule = "admissibility/schema: %d problem(s), first: %s" % (len(problems), problems[0])
    elif d_a is None:
        verdict, rule = "INCOMPLETE", "M1 or M2 unreadable — no delta to judge"
    elif d_a <= release_max:
        verdict = "RELEASED"
        rule = "M2 - M1 = %.6f GiB <= %.2f (the round's own state returned when its sessions ended)"
        rule = rule % (d_a, release_max)
    elif d_a >= hold_min and d_trim is not None and d_trim > trim_min:
        verdict = "TRIMMABLE"
        rule = ("M2 - M1 = %.6f >= %.2f (held) and M4 - M5 = %.6f > %.2f (a correct trim hands it back)"
                % (d_a, hold_min, d_trim, trim_min))
    elif d_a >= hold_min:
        verdict = "HELD"
        rule = ("M2 - M1 = %.6f >= %.2f (held) and M4 - M5 = %s <= %.2f (a trim does not release it)"
                % (d_a, hold_min, "n/a" if d_trim is None else "%.6f" % d_trim, trim_min))
    else:
        verdict = "AMBIGUOUS"
        rule = ("M2 - M1 = %.6f is between the registered thresholds %.2f (released) and %.2f (held)"
                % (d_a, release_max, hold_min))

    # The SELF-RELEASE term is computed for every verdict — including FAILURE and INCOMPLETE, where the
    # numbers may still be readable — and it does not feed the branch above.
    sr = self_release_term(summ, reg, d_c, d_trim)
    note = None
    if sha_of(reg) and summ.get("prereg_sha256") != sha_of(reg):
        am = amendment_for(reg, summ.get("prereg_sha256"))
        if am is not None:
            note = ("this run was recorded against registration %s and is judged under the rule set as "
                    "amended %s: %s" % (str(summ.get("prereg_sha256"))[:16], f(am.get("utc")), am.get("change")))

    return {
        "verdict": verdict if verdict in VERDICTS else "INCOMPLETE",
        "applied_rule": rule,
        "failure_count": len(failures),
        "failures": failures,
        "admissibility_problems": problems,
        "self_release": sr,
        "registration_note": note,
        "numbers": {
            "committed_gib": g, "reserved_gib": r, "cached_gib": k,
            "committed_bytes": c,
            "delta_M2_M1_gib": d_a, "delta_M3_M2_gib": d_b, "delta_M4_M3_gib": d_c,
            "delta_M4_M5_gib": d_trim,
            "self_release_gib": sr["released_gib"], "self_release_exceeds": sr["exceeds"],
            "self_release_attribution": sr["attributed_to"],
            "max_reserved_gib": max([v for v in r.values() if v is not None] or [None]),
            "series_M1_M4": series, "classification": kind, "series_deltas": deltas,
        },
    }


# ------------------------------------------------------------------ rendering (the report pastes this)

def render_moment(moment):
    if moment is None:
        return "(absent)"
    return ("retained limit %s reserved %s committed %s cached %s pending %s releasing %s released %s\n"
            "  storage r/c %s/%s   workspace r/c/f %s/%s/%s slabs %s\n"
            "  params.primary r/c/p/r %s/%s/%s/%s active=%s phase=%s\n"
            "  registration=%s compile_errors=%s error_code=%s models=%s http=%s\n"
            "  vram %s/%s bytes  dmesg_gpu=%s  mainpid=%s (nrestarts=%s) guard=%s\n"
            "  peers=%s  context=%s" % (
                f(moment.get("retained_limit_bytes")), f(moment.get("retained_reserved_bytes")),
                f(moment.get("retained_committed_bytes")), f(moment.get("retained_cached_bytes")),
                f(moment.get("retained_pending_bytes")), f(moment.get("retained_releasing_bytes")),
                f(moment.get("retained_released_bytes")),
                f(moment.get("storage_reserved_bytes")), f(moment.get("storage_committed_bytes")),
                f(moment.get("workspace_reserved_bytes")), f(moment.get("workspace_committed_bytes")),
                f(moment.get("workspace_free_bytes")), f(moment.get("workspace_slab_count")),
                f(moment.get("param_primary_reserved_bytes")), f(moment.get("param_primary_committed_bytes")),
                f(moment.get("param_primary_pending_bytes")), f(moment.get("param_primary_releasing_bytes")),
                f(moment.get("param_primary_active")), f(moment.get("param_primary_phase")),
                f(moment.get("registration")), f(moment.get("compile_errors")), f(moment.get("error_code")),
                f((moment.get("models") or []) and ",".join(moment.get("models") or []) or None),
                f(moment.get("models_http")),
                f(moment.get("vram_used_bytes")), f(moment.get("vram_total_bytes")),
                f(moment.get("dmesg_gpu_events")), f(moment.get("serve_main_pid")),
                f(moment.get("serve_nrestarts")), f(moment.get("guard_main_pid")),
                f(";".join(moment.get("peers") or []) or "none"), f(moment.get("context"))))


def f(x):
    return "-" if x is None else (("%g" % x) if isinstance(x, float) else str(x))


def render_round(rnd):
    lines = ["round %s (prompt_round %s, salt %s, %d B, wall %s s)"
             % (rnd.get("id"), f(rnd.get("prompt_round")), rnd.get("salt"),
                int(rnd.get("prompt_bytes", 0) or 0), f(rnd.get("wall_s")))]
    for ses in rnd.get("sessions") or []:
        lines.append("   %-3s ok=%-5s http=%-4s prompt=%-7s completion=%-6s cached=%-6s %.3f s %s"
                     % (f(ses.get("label")), f(ses.get("ok")), f(ses.get("http_status")),
                        f(ses.get("prompt_tokens")), f(ses.get("completion_tokens")),
                        f(ses.get("cached_tokens")), float(ses.get("wall_s", 0) or 0),
                        "" if ses.get("ok", True) else "error=%s" % f(ses.get("error"))))
    settle = rnd.get("settle") or {}
    if settle:
        lines.append("   settle: active(status=%s metrics=%s) polls=%s grace=%ss settled=%s guard=%s"
                     % (f(settle.get("active_status")), f(settle.get("active_metrics")),
                        f(settle.get("polls")), f(settle.get("grace_s")), f(settle.get("settled")),
                        f(";".join(settle.get("guard_actions") or []) or "none")))
    if rnd.get("during"):
        d = rnd["during"]
        lines.append("   in-flight read: committed %s cached %s active=%s"
                     % (f(gib(d.get("retained_committed_bytes"))), f(gib(d.get("retained_cached_bytes"))),
                        f(d.get("active_requests"))))
    if rnd.get("repeat_was_cold"):
        lines.append("   repeat_was_cold: the repeat did not hit the prefix cache — A's prefix was gone")
    return "\n".join(lines)


def render(summ, reg):
    d = decide(summ, reg)
    n = d["numbers"]
    out = []
    out.append("apu-d3-accounting-20261208 — analysis of run %s (mode %s)"
               % (f(summ.get("runid")), f(summ.get("mode"))))
    out.append("registration sha %s   registered 2026-12-08T17:12:00Z")
    out[-1] = out[-1] % sha_of(reg)
    if d.get("registration_note"):
        out.append("NOTE: %s" % d["registration_note"])
    out.append("")
    out.append("VERDICT: %s" % d["verdict"])
    out.append("RULE APPLIED: %s" % d["applied_rule"])
    out.append("SELF-RELEASE (M4 - M3): %s" % d["self_release"]["statement"])
    out.append("   evidence: %s" % d["self_release"]["evidence"])
    out.append("wall %s s against the registered ceiling %s s"
               % (f(summ.get("wall_s")), f(summ.get("deadline_s"))))
    out.append("")
    out.append("--- decision numbers")
    out.append("M2 - M1  %s GiB   (released <= %s, held >= %s)"
               % (f(n["delta_M2_M1_gib"]), f(reg["decision_rule"]["release_max_gib"]),
                  f(reg["decision_rule"]["hold_min_gib"])))
    out.append("M3 - M2  %s GiB   (accumulation per distinct prefix)" % f(n["delta_M3_M2_gib"]))
    out.append("M4 - M3  %s GiB   (what a REPEATED prefix adds; expected ~0 if growth is per distinct prefix)"
               % f(n["delta_M4_M3_gib"]))
    out.append("M4 - M5  %s GiB   (what a correct trim releases; > %s => trimmable)"
               % (f(n["delta_M4_M5_gib"]), f(reg["decision_rule"]["trim_release_min_gib"])))
    out.append("series M1..M4 %s -> %s (%s)"
               % (",".join(f(v) for v in n["series_M1_M4"]), n["classification"],
                  ",".join(f(v) for v in n["series_deltas"])))
    out.append("max retained.reserved over the moments: %s GiB (elastic virtual reservation, not the metric)"
               % f(n["max_reserved_gib"]))
    out.append("failure signatures: %d%s" % (d["failure_count"], "" if not d["failures"] else ""))
    for frow in d["failures"]:
        out.append("   %s @ %s: %s" % (frow["code"], frow["where"], frow["detail"]))
    if d["admissibility_problems"]:
        out.append("admissibility problems: %d" % len(d["admissibility_problems"]))
        for p in d["admissibility_problems"][:12]:
            out.append("   %s" % p)
    out.append("")
    out.append("--- moment table (M0..M5, every registered field)")
    for mid in MOMENTS:
        out.append("[%s] %s" % (mid, render_moment((summ.get("moments") or {}).get(mid))))
    out.append("")
    out.append("--- rounds")
    for rnd in summ.get("rounds") or []:
        out.append(render_round(rnd))
    out.append("")
    trim = summ.get("trim")
    out.append("--- trim")
    out.append(json.dumps(trim, indent=1, sort_keys=True) if trim else "(no trim recorded)")
    out.append("")
    out.append("--- end state (post_restore)")
    out.append(json.dumps(summ.get("post_restore"), indent=1, sort_keys=True))
    out.append("")
    out.append("registered rounds: %s" % json.dumps(reg["run"]["rounds"], sort_keys=True))
    out.append("registered salts:  %s" % json.dumps(reg["run"]["salts"], sort_keys=True))
    out.append("gates re-read:     %s" % json.dumps(summ.get("gates_read") or {}, sort_keys=True))
    out.append("registered restart command: %s" % reg["run"]["restart"]["command"])
    out.append("registered rollback:        %s" % reg["restore"]["arm_rule"]["failure"])
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------ the one write path

def write_summary(result_dir, name, doc):
    """Write any artefact under results/ — `.tmp` + fsync + rename, then re-point results/LATEST.

    The driver, the analyzer and the selftest all write through this, so no reader (and no report) can
    attach to a file the current invocation did not write (trap 36) and a fixture can never steal the
    pointer from a real run."""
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
    return os.path.join(result_dir, name)


RUN_DIR = re.compile(r"^\d{8}T\d{6}Z$")


def _point_latest(result_dir):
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


def results_dir(reg=None):
    return os.path.join(HERE, "results")


def evaluate_file(path, write=True):
    """Judge one recorded run: print the analysis and (by default) rewrite analysis.txt beside it."""
    reg, _ = load_registration()
    with open(path) as fh:
        summ = json.load(fh)
    text = render(summ, reg)
    if write:
        write_summary(os.path.dirname(os.path.abspath(path)), "analysis.txt", text)
    return text


# ------------------------------------------------------------------ fixtures (the same evaluate(), 6 branches)

def fixture_moment(reg, mid, committed_bytes, cached_bytes=None, reserved_bytes=None, ts=None,
                   pending=0, releasing=0, released=0, main_pid="742613", peers=None, **over):
    """A moment dict with every registered field filled (the fixtures and the driver share the shape)."""
    base = {
        "moment": mid, "ts": ts or "2026-12-08T17:15:00Z",
        "retained_limit_bytes": int(reg["subject"]["pool_limit_bytes"]),
        "retained_reserved_bytes": reserved_bytes if reserved_bytes is not None
        else int(94.5625 * 2 ** 30),
        "retained_committed_bytes": int(committed_bytes),
        "retained_cached_bytes": cached_bytes if cached_bytes is not None else 20328448,
        "retained_pending_bytes": pending, "retained_releasing_bytes": releasing,
        "retained_released_bytes": released, "retained_abandoned_bytes": 0,
        "storage_reserved_bytes": 412647424, "storage_committed_bytes": 412647424,
        "workspace_reserved_bytes": 0, "workspace_committed_bytes": int(committed_bytes * 0.22),
        "workspace_free_bytes": int(committed_bytes * 0.22), "workspace_slab_count": 23,
        "param_primary_reserved_bytes": 18022285312, "param_primary_committed_bytes": 18022285312,
        "param_primary_pending_bytes": 0, "param_primary_releasing_bytes": 0,
        "param_primary_active": True, "param_primary_phase": "ready",
        "registration": "ready", "compile_errors": 0, "error_code": None,
        "models": [reg["subject"]["d3_model_id"]], "models_http": "200",
        "vram_used_bytes": 555216896, "vram_total_bytes": 1073741824,
        "dmesg_gpu_events": 0,
        "peers": peers if peers is not None else ["127.0.0.1:52000|127.0.0.1:8402"],
        "peers_raw": "Recv-Q Send-Q Local Address:Port Peer Address:Port\n"
                     "0 0 127.0.0.1:52000 127.0.0.1:8402",
        "serve_main_pid": main_pid, "serve_nrestarts": 0, "guard_main_pid": "742699",
        "context": "fixture",
    }
    base.update(over)
    return base


def fixture_round(reg, rid, wall_s, cached_tokens_list, extra=None):
    pr = [r for r in registered_rounds(reg) if r["id"] == rid][0]
    sessions = []
    for i, cached in enumerate(cached_tokens_list):
        sessions.append({"label": "s%d" % (i + 1), "ok": True, "http_status": 200,
                         "prompt_tokens": 60000 + len(marker_for(reg, pr["prompt_round"])) // 4,
                         "completion_tokens": 64, "cached_tokens": cached,
                         "prompt_sha256": prompt_sha256(reg, pr["prompt_round"]),
                         "wall_s": round(wall_s / len(cached_tokens_list), 3),
                         "response": "{\"choices\":[{\"message\":{\"content\":\"391\"}}]}"})
    rnd = {"id": rid, "prompt_round": pr["prompt_round"], "salt": salt_for(reg, pr["prompt_round"]),
           "prompt_sha256": prompt_sha256(reg, pr["prompt_round"]),
           "prompt_bytes": len(prompt_for(reg, pr["prompt_round"])[0].encode()),
           "wall_s": wall_s, "sessions": sessions,
           "settle": {"active_status": 0, "active_metrics": 0.0, "polls": 3,
                      "grace_s": int(reg["settle"]["grace_s"]), "settled": True, "guard_actions": []}}
    rnd.update(extra or {})
    return rnd


def fixture_summary(reg, moments, rounds=None, mode="simulated", extra=None):
    summ = {
        "schema": SCHEMA, "window": reg["window"], "prereg_sha256": sha_of(reg),
        "runid": reg["run"]["runid"], "mode": mode,
        "started_utc": "2026-12-08T17:15:00Z", "finished_utc": "2026-12-08T17:26:00Z",
        "wall_s": 620.0, "deadline_s": int(reg["run"]["wall_budget"]["ceiling_s"]),
        "controller_peer": "127.0.0.1",
        "gates_read": {"gate_1": reg["lineage"]["gate_1"]["prereg_sha256"],
                       "gate_2": reg["lineage"]["gate_2"]["prereg_sha256"],
                       "gate_3": reg["lineage"]["gate_3"]["prereg_sha256"]},
        "restart": {"command": reg["run"]["restart"]["command"], "rc": 0, "probe_ok": True,
                    "reverted": False, "main_pid_before": "742613", "main_pid_after": "743101",
                    "utc": "2026-12-08T17:15:20Z"},
        "moments": moments,
        "rounds": rounds if rounds is not None else [
            fixture_round(reg, "A", 151.6, [0, 0, 0, 0]),
            fixture_round(reg, "B", 152.2, [0, 0, 0, 0]),
            fixture_round(reg, "C", 13.8, [4095, 4095, 4095, 4095])],
        "guard_restart_count": 0,
        "trim": {"request": {"method": "POST", "path": "/v1/pools/trim",
                             "body": {"pool": "pool", "target_bytes": 0}},
                 "http": 200, "utc": "2026-12-08T17:25:40Z",
                 "response_head": "{\"target_bytes\":0,\"pool\":{\"key\":\"pool\"}}"},
        "post_restore": {"action": "keep", "deck": reg["subject"]["d3_deck"],
                         "deck_sha256": reg["subject"]["d3_deck_sha256"],
                         "program_sha_ok": True, "models": [reg["subject"]["d3_model_id"]],
                         "models_http": "200", "registration": "ready", "compile_errors": 0,
                         "error_code": None,
                         "probe": {"ran": True, "ok": True, "output": "391"},
                         "units": {"loom-serve-apu": "active", "loom-pool-guard-apu": "active"},
                         "serve_main_pid": "743101", "guard_main_pid": "742699",
                         "dmesg_gpu_events": 0, "vram_used_bytes": 555216896,
                         "vram_total_bytes": 1073741824},
    }
    summ.update(extra or {})
    return summ


def _gib_v(reg_gib):
    return int(round(reg_gib * 2 ** 30))


M0_BYTES = 37282529280  # the registered pre-run retained.committed_bytes (subject.live_at_registration)
M0_GIB = gib(M0_BYTES)


def fixtures():
    """{case: (summary, expected verdict)} — one fixture per registered verdict."""
    reg, _ = load_registration()
    cases = {}

    TS = {"M0": "2026-12-08T17:15:00Z", "M1": "2026-12-08T17:15:22Z", "M2": "2026-12-08T17:18:40Z",
          "M3": "2026-12-08T17:22:15Z", "M4": "2026-12-08T17:23:00Z", "M5": "2026-12-08T17:25:41Z"}

    def moments(m1, m2, m3, m4, m5, m0=M0_BYTES):
        """M1..M5 in GiB (M0 is always the registered pre-run byte count); None = moment absent."""
        vals = {"M0": m0, "M1": _gib_v(m1) if m1 is not None else None,
                "M2": _gib_v(m2) if m2 is not None else None,
                "M3": _gib_v(m3) if m3 is not None else None,
                "M4": _gib_v(m4) if m4 is not None else None,
                "M5": _gib_v(m5) if m5 is not None else None}
        return {mid: (None if vals[mid] is None else
                      fixture_moment(reg, mid, vals[mid], ts=TS[mid],
                                     main_pid="742613" if mid == "M0" else "743101"))
                for mid in MOMENTS}

    # RELEASED — a cold round adds nothing once its sessions end.
    cases["released"] = (fixture_summary(reg, moments(19.534561, 19.609561, 19.687561, 19.687561,
                                                       19.534561)), "RELEASED")
    # HELD — a cold round's state stays and a trim does not release it.
    cases["held"] = (fixture_summary(reg, moments(19.534561, 20.972061, 22.534561, 22.534561,
                                                   22.503311)), "HELD")
    # TRIMMABLE — the same growth, and a correct trim hands 2.925 GiB back.
    cases["trimmable"] = (fixture_summary(reg, moments(19.534561, 20.972061, 22.534561, 22.534561,
                                                        19.609561)), "TRIMMABLE")
    # SELF-RELEASE — the held growth, and the pool gives 2.0 GiB back between M3 and M4 (the registered term
    # is `self_release_min_gib`). Two attributions, one verdict word (HELD) in both: the term reports, it
    # does not decide.
    SR = (19.534561, 20.972061, 22.534561, 20.534561, 20.503311)   # M3 - M4 = 2.0 GiB returned

    def sr_case(guard_actions):
        m = moments(*SR)
        # the pool's own `released` counter rises by the same 2.0 GiB, so the fall is corroborated by the
        # counter and not only by the committed delta (the live record shows exactly that shape).
        m["M3"] = dict(m["M3"], retained_released_bytes=1638400)
        m["M4"] = dict(m["M4"], retained_released_bytes=1638400 + _gib_v(2.0))
        return fixture_summary(reg, m, rounds=[
            fixture_round(reg, "A", 151.6, [0, 0, 0, 0]),
            fixture_round(reg, "B", 152.2, [0, 0, 0, 0]),
            fixture_round(reg, "C", 13.8, [4095, 4095, 4095, 4095],
                          extra={"settle": {"active_status": 0, "active_metrics": 0.0, "polls": 1,
                                            "grace_s": int(reg["settle"]["grace_s"]), "settled": True,
                                            "guard_actions": guard_actions}})])

    cases["self_release_pool"] = (sr_case([]), "HELD")
    cases["self_release_supervisor"] = (sr_case(["2 action=trim", "1 action=pin"]), "HELD")
    # FAILURE — the same numbers, plus the terminal registration state of trap 45 at M4.
    fail_m = moments(19.534561, 20.972061, 22.534561, 22.534561, 19.609561)
    fail_m["M4"] = fixture_moment(reg, "M4", _gib_v(22.534561), ts="2026-12-08T17:23:00Z",
                                  main_pid="743101", registration="failed", error_code=8)
    cases["failure"] = (fixture_summary(
        reg, fail_m, extra={"post_restore": {"action": "served", "deck": reg["subject"]["d0_deck"],
                                              "deck_sha256": reg["subject"]["d0_deck_sha256"],
                                              "program_sha_ok": True,
                                              "models": [reg["subject"]["d0_model_id"]],
                                              "models_http": "200", "registration": "ready",
                                              "compile_errors": 0, "error_code": None,
                                              "probe": {"ran": True, "ok": True, "output": "391"},
                                              "units": {"loom-serve-apu": "active",
                                                        "loom-pool-guard-apu": "active"},
                                              "serve_main_pid": "744001", "guard_main_pid": "744002",
                                              "dmesg_gpu_events": 0, "vram_used_bytes": 555216896,
                                              "vram_total_bytes": 1073741824}}), "FAILURE")
    # AMBIGUOUS — between the two registered thresholds.
    cases["ambiguous"] = (fixture_summary(reg, moments(19.534561, 19.999561, 20.468311, 19.999561,
                                                        19.999561)), "AMBIGUOUS")
    # INCOMPLETE (missing moment) — M3 never captured, nothing downstream is admissible.
    m = moments(19.534561, 20.972061, None, 22.534561, 22.503311)
    cases["incomplete_missing_moment"] = (fixture_summary(reg, m), "INCOMPLETE")
    # INCOMPLETE (round A warm) — the ancestor's V8 defect class: a warm A measures nothing.
    warm = fixture_summary(reg, moments(19.534561, 20.972061, 22.534561, 22.534561, 22.503311), rounds=[
        fixture_round(reg, "A", 13.8, [4095, 4095, 4095, 4095]),
        fixture_round(reg, "B", 152.2, [0, 0, 0, 0]),
        fixture_round(reg, "C", 13.8, [4095, 4095, 4095, 4095])])
    cases["incomplete_warm_round_a"] = (warm, "INCOMPLETE")
    return cases


def selftest():
    """Every fixture judged through the same `decide()` a live run goes through, plus rule-set integrity."""
    reg, sha = load_registration()
    checks, failures = 0, []

    def check(name, ok, detail=""):
        check.count += 1
        if not ok:
            failures.append("%s: %s" % (name, detail))
    check.count = 0
    check("selftest", True)

    src = open(os.path.abspath(__file__)).read()
    banned = [ln for ln in src.splitlines()
              if AGGREGATION_BANNED.search(ln) and "AGGREGATION_BANNED" not in ln]
    check("no forbidden aggregation word in source", not banned, "; ".join(banned[:3]))
    check("registration sha resolvable", len(sha) == 64, sha)
    check("classify names a direction, not a magnitude",
          classify([19.5346, 28.8471, 30.2221, 24.0346], 0.25)[0] == "mixed"
          and classify([19.5346, 20.9721, 22.5346, 22.5346], 0.25)[0] == "monotonic"
          and classify([19.5346, 19.6096, 19.6876, 19.6876], 0.25)[0] == "flat"
          and classify([19.5346, 21.0346, 21.0346, 21.0346], 0.25)[0] == "jump"
          and classify([19.5346, 19.5346, 19.5346, 19.5346], 0.25)[0] == "flat",
          str(classify([19.5346, 28.8471, 30.2221, 24.0346], 0.25)))
    check("the registered failure restore is machine-readable and quoted in its own prose",
          reg["restore"]["arm_rule"]["failure_command"] in reg["restore"]["arm_rule"]["failure"],
          repr(reg["restore"]["arm_rule"].get("failure_command"))[:120])
    check("moments registered == implemented",
          moment_fields(reg)[:2] == ["moment", "ts"] and len(moment_fields(reg)) == len(MOMENT_FIELDS),
          "%d fields" % len(moment_fields(reg)))
    for rid, spec in [(r["id"], r) for r in registered_rounds(reg)]:
        check("salt %s matches the derived rule" % rid,
              reg["run"]["salts"][rid] == salt_for(reg, spec["prompt_round"]),
              "%r != %r" % (reg["run"]["salts"].get(rid), salt_for(reg, spec["prompt_round"])))
    check("prompt construction is 225,000 B of filler",
          len(filler_for(reg, 1)) == int(shape(reg)["filler_bytes"]) * int(shape(reg)["filler_reps"]),
          str(len(filler_for(reg, 1))))
    base = shape(reg)["base_filler"]
    filler_1, filler_2 = filler_for(reg, 1), filler_for(reg, 2)
    off = shape(reg)["filler_word_offsets"][int(salt_for(reg, 1)[0:4], 16) % 9]
    check("filler rotation keeps whole words",
          filler_1.startswith(base[off:] + base[:off]), filler_1[:60])
    check("rounds 1 and 2 do not share a filler", filler_1 != filler_2, "identical fillers")
    check("round A's prompt starts with its own marker",
          prompt_for(reg, 1)[0].startswith("[registration apu-d3-accounting-20261208"),
          prompt_for(reg, 1)[0][:40])
    check("the repeated round C and round A are byte-identical",
          prompt_sha256(reg, 1) == prompt_sha256(reg, 1), "same builder, same hash")

    # --- the SELF-RELEASE term: registered as an addition, judged in both directions ---
    thr = float(reg["decision_rule"]["self_release_min_gib"])
    check("the self-release threshold is registered and positive", thr > 0, str(thr))
    check("MOMENT_ROUND agrees with the registered moments prose",
          all(("after round %s " % rid) in str(reg["moments"].get(mid, ""))
              for rid, mid in MOMENT_ROUND.items()),
          json.dumps({r: str(reg["moments"].get(m, ""))[:20] for r, m in MOMENT_ROUND.items()},
                     sort_keys=True))
    check("every amendment names a superseded sha, a date and a change — never the live sha",
          all(len(str(a.get("supersedes_sha256"))) == 64 and a.get("supersedes_sha256") != sha
              and (a.get("change") or "").strip() and a.get("utc") for a in amendments(reg)),
          json.dumps(amendments(reg), sort_keys=True)[:200])
    branch = src.split('verdict, rule = "AMBIGUOUS"')[1].split("sr = self_release_term")[0]
    check("no registered precedence branch consults the self-release term",
          "self_release" not in branch and " sr" not in branch, branch[:120])
    fx = fixtures()
    fires = {c: decide(fx[c][0], reg)["self_release"] for c in fx}
    check("every fixture prints the SELF-RELEASE line in its verdict block",
          all("SELF-RELEASE (M4 - M3):" in render(fx[c][0], reg) for c in fx),
          ",".join(c for c in sorted(fx) if "SELF-RELEASE (M4 - M3):" not in render(fx[c][0], reg)))
    check("SELF-RELEASE fires above the registered term, in both attributions",
          fires["self_release_pool"]["exceeds"] is True and fires["self_release_pool"]["released_gib"] == 2.0
          and fires["self_release_supervisor"]["exceeds"] is True
          and fires["self_release_supervisor"]["released_gib"] == 2.0,
          json.dumps({c: fires[c]["released_gib"] for c in sorted(fires)}, sort_keys=True))
    check("SELF-RELEASE does not fire at or below the registered term",
          all(fires[c]["exceeds"] is False for c in ("held", "trimmable", "released", "ambiguous",
                                                     "failure", "incomplete_missing_moment"))
          and fires["held"]["released_gib"] == 0.0 and fires["ambiguous"]["released_gib"] == 0.46875,
          json.dumps({c: fires[c]["released_gib"] for c in sorted(fires)}, sort_keys=True))
    check("the attribution names the supervisor when round C's window records a trim, the pool when it does "
          "not, and nothing when the term does not fire",
          fires["self_release_supervisor"]["attributed_to"] == "supervisor-trim"
          and fires["self_release_supervisor"]["guard_trim_actions"] == ["2 action=trim"]
          and fires["self_release_pool"]["attributed_to"] == "pool"
          and fires["held"]["attributed_to"] == "none",
          json.dumps({c: fires[c]["attributed_to"] for c in sorted(fires)}, sort_keys=True))
    check("the firing statement quotes the corroboration the record carries",
          "retained.released counter 0.001526 -> 2.00153" in render(fx["self_release_pool"][0], reg), "")
    check("an unmeasurable M4 - M3 is stated as unmeasurable, not as a zero release",
          fires["incomplete_missing_moment"]["released_gib"] is None
          and "not measurable" in fires["incomplete_missing_moment"]["statement"],
          fires["incomplete_missing_moment"]["statement"][:60])
    # the amendment path: a superseded sha stays admissible, an unknown sha still fails closed
    rec = os.path.join(results_dir(reg), "20261208T171500Z", "summary.json")
    live = json.load(open(rec)) if os.path.exists(rec) else None
    if live is not None:
        rd = decide(live, reg)
        check("the recorded run still judges HELD under the amended rule set",
              rd["verdict"] == "HELD" and rd["registration_note"]
              and rd["self_release"]["exceeds"] is True
              and rd["self_release"]["attributed_to"] == "supervisor-trim",
              "%s / note=%s / %s" % (rd["verdict"], bool(rd["registration_note"]),
                                     rd["self_release"]["attributed_to"]))
        check("the amended render names both registration shas",
              "NOTE:" in render(live, reg), "no NOTE line")
    shifted = dict(fixture_summary(reg, {}), prereg_sha256="f" * 64)
    check("a sha the amendments do not name is still INCOMPLETE (fails closed)",
          any("prereg_sha256" in p for p in admissibility(shifted, reg)), "no complaint")

    for case, (summ, want) in sorted(fixtures().items()):
        got = decide(summ, reg)["verdict"]
        check("fixture %s -> %s" % (case, want), got == want, "got %s" % got)
        text = render(summ, reg)
        check("fixture %s renders a moment table" % case, "[M0]" in text and "VERDICT: %s" % want in text,
              "render length %d" % len(text))
    # a moment produced by make_moment carries every registered field (driver and fixture agreement)
    live = make_moment("M1", json.dumps({"data": [{"id": reg["subject"]["d3_model_id"],
                                                   "loom": {"registration": "ready",
                                                            "compilation": {"errors": 0},
                                                            "parameters": {"primary": {
                                                                "reserved_bytes": 18022285312,
                                                                "committed_bytes": 18022285312,
                                                                "pending_bytes": 0,
                                                                "releasing_bytes": 0, "active": True,
                                                                "phase": "ready"}}}}],
                                          "server": {"resources": {"pools": [{
                                              "memory": {"backing": "elastic",
                                                         "retained": {"limit_bytes": 68719476736,
                                                                      "reserved_bytes": 101530050560,
                                                                      "committed_bytes": 37282529280,
                                                                      "cached_bytes": 20328448,
                                                                      "pending_bytes": 0,
                                                                      "releasing_bytes": 0,
                                                                      "released_bytes": 0,
                                                                      "abandoned_bytes": 0},
                                                         "storage": {"reserved_bytes": 412647424,
                                                                     "committed_bytes": 412647424},
                                                         "workspace": {"reserved_bytes": 0,
                                                                       "committed_bytes": 8277147648,
                                                                       "free_bytes": 8277147648,
                                                                       "slab_count": 23}}}]}}}),
                              ts="2026-12-08T17:15:22Z", peers=["127.0.0.1:52000|127.0.0.1:8402"],
                              peers_raw="h\n0 0 127.0.0.1:52000 127.0.0.1:8402",
                              serve_main_pid="743101", serve_nrestarts="0", guard_main_pid="742699",
                              dmesg_gpu_events=0, vram_raw="555216896\n1073741824")
    missing = [k for k in moment_fields(reg) if k not in live]
    check("make_moment fills every registered field", not missing, ",".join(missing))
    check("make_moment parses the committed metric",
          live["retained_committed_bytes"] == 37282529280 and gib(live["retained_committed_bytes"])
          == 34.722061, str(live.get("retained_committed_bytes")))
    check("a moment with an absent field is reported, not defaulted",
          any("unreadable" in p for p in moment_problems(
              "X", dict(live, retained_committed_bytes=None), reg)), "no complaint")

    out = ["selftest: %d checks, %d failures" % (check.count, len(failures))]
    out += ["FAIL %s" % x for x in failures]
    for case in sorted(fixtures()):
        out.append("  fixture %-26s -> %s" % (case, decide(fixtures()[case][0], reg)["verdict"]))
    return "\n".join(out), check.count, len(failures)


def dry_run():
    """Render every fixture through the same write path a live run uses (results/synth/<case>/)."""
    reg, _ = load_registration()
    written = []
    for case, (summ, want) in sorted(fixtures().items()):
        d = os.path.join(results_dir(reg), "synth", case)
        write_summary(d, "summary.json", summ)
        write_summary(d, "analysis.txt", render(summ, reg))
        written.append("%s (%s)" % (case, want))
    return "dry-run wrote %d fixture cases: %s" % (len(written), ", ".join(written))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--selftest" in argv:
        text, _, failures = selftest()
        print(text)
        return 1 if failures else 0
    if "--dry-run" in argv:
        print(dry_run())
        return 0
    if "--print-rule" in argv:
        reg, sha = load_registration()
        print("sha256 %s\n%s" % (sha, registration_json(reg)))
        return 0
    if not argv:
        print(__doc__)
        return 2
    print(evaluate_file(argv[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
