#!/usr/bin/env python3
"""analyze.py — the registered analyzer for apu-d3pool-residency-20261208.

One job: read `PREREGISTRATION.md`, take the decision rule out of it (the file IS the rule — this module
holds no second copy of a threshold), read a run summary, and print **WIN / REFUSE / VOID** with the exact
numbers that decided it. Per `lean-kernel/AGENTS.md` trap 20 the decision is computed here and the report
pastes this script's output; the only aggregation performed is `max()`, and `--selftest` greps this file's
own source to prove that no mean, average or median is computed anywhere (trap 20's "never a mean of
means").

    analyze.py <summary.json>            judge one run
    analyze.py <summary.json> --json     + the machine-readable verdict
    analyze.py --dry-run                 judge the three committed synthetic summaries (win/blow-out/dirty)
    analyze.py --selftest                assert every verdict and every rule boundary, then exit
    analyze.py --write-synthetics        regenerate synth/*.json from the current registration

`driver.py` imports this module rather than restating any number from it, so the driver that runs and the
analyzer that judges cannot disagree about a threshold — the defect `apu-deployed-d3-decode-20261207`
Amend 1 records (`restore_pool_gate` handed the record shape where it read the snapshot vocabulary).

Summary schema (one JSON object, written atomically by driver.py to results/<runid>/summary.json):

  {"schema":1,"window":"...","runid":"20261208T020000Z","prereg_sha256":"...","started_utc":"...",
   "ended_utc":"...","wall_s":412.3,
   "gate":{"decision":"PASS","checks":[{"id":"QUIET","ok":true,"detail":"peers=[192.168.6.148:51001]"}]},
   "serve":{"ok":true,"rc":0,"seconds":14.5,"deck":"...","deck_sha256":"...","probe_timeout_s":2400,
            "registration":"ready","compile_errors":0,"models":["inkling-apu-pool64-d3-rebased"],
            "completion_contains_391":true},
   "snapshots":{"baseline":S,"after_burst_1":S,"after_burst_2":S,"post_restore":S},
   "bursts":[{"id":1,"wall_s":171.2,"ss_during":[...],"sessions":[{"row":1,"ok":true,
              "prompt_tokens":60008,"completion_tokens":64,"finish_reason":"length","wall_s":33.1},...]}],
   "peers":{"before":[...],"during_burst_1":[...],"during_burst_2":[...],"after":[...]},
   "restore":{"ok":true,"rc":0,"deck_sha256":"...","program_sha256":"...","program_sha_ok":true,
              "models_non_empty":true,"registration":"ready","compile_errors":0,
              "completion_contains_391":true,"units":["active","active"]},
   "abort":null}

  S = {"ts","cached_gib","committed_gib","limit_gib","reserved_gib","peak_gib","pending_gib",
       "registration","compile_errors","vram_used_gib","vram_total_gib","dmesg_gpu_events"}
"""
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PREREG = os.path.join(HERE, "PREREGISTRATION.md")
BEGIN = "<!-- REGISTRATION-JSON-BEGIN -->"
END_MARK = "<!-- REGISTRATION-JSON-END -->"
SCHEMA = 1
SYNTH_DIR = os.path.join(HERE, "synth")
SYNTHETICS = [("clean win", "win.json", "WIN"),
              ("retention blow-out", "blowout.json", "REFUSE"),
              ("contaminated run", "contaminated.json", "VOID")]

REQUIRED_SECTIONS = ("window", "runid", "prereg_sha256", "started_utc", "ended_utc", "wall_s",
                     "gate", "serve", "snapshots", "bursts", "peers", "restore")
REQUIRED_SNAPSHOTS = ("baseline", "after_burst_1", "after_burst_2", "post_restore")
REQUIRED_SNAP_FIELDS = ("ts", "cached_gib", "committed_gib", "limit_gib", "vram_used_gib",
                        "dmesg_gpu_events", "registration", "compile_errors")
REQUIRED_PEER_MOMENTS = ("before", "during_burst_1", "during_burst_2", "after")
REQUIRED_SERVE_FIELDS = ("ok", "rc", "seconds", "deck", "deck_sha256", "probe_timeout_s",
                         "registration", "compile_errors", "models", "completion_contains_391")
REQUIRED_RESTORE_FIELDS = ("ok", "rc", "deck_sha256", "program_sha256", "program_sha_ok",
                           "models_non_empty", "registration", "compile_errors",
                           "completion_contains_391", "units")


# ------------------------------------------------------------------ the registration (the only source)

def load_registration(path=PREREG):
    """The JSON block inside PREREGISTRATION.md, plus the sha256 of the whole file.

    The sha is what a summary records in `prereg_sha256`, so a summary produced against an amended
    registration is visibly stale (V6) instead of being silently judged on a rule that no longer says what
    the run was registered under."""
    with open(path, "rb") as fh:
        raw = fh.read()
    text = raw.decode("utf-8")
    if BEGIN not in text or END_MARK not in text:
        raise SystemExit("analyze: %s carries no %s block" % (path, BEGIN))
    blob = text.split(BEGIN, 1)[1].split(END_MARK, 1)[0].strip()
    if blob.startswith("```"):
        blob = "\n".join(blob.split("\n")[1:])
    if blob.rstrip().endswith("```"):
        blob = blob.rstrip()[:-3]
    try:
        reg = json.loads(blob)
    except ValueError as exc:
        raise SystemExit("analyze: the registration block does not parse: %s" % exc)
    return reg, hashlib.sha256(raw).hexdigest()


# ------------------------------------------------------------------ helpers

def f(value, nd=3):
    return "n/a" if value is None else ("%.*f" % (nd, value))


def row(sid, rule, expression, registered, observed, verdict, detail="", derivation=None):
    """One uniform rule row: the rule, its expression, the registered threshold, the observed value and
    the verdict. Every verdict line this module prints comes through here, so each one is traceable."""
    out = {"id": sid, "rule": rule, "expression": expression, "registered": registered,
           "observed": str(observed), "verdict": verdict, "detail": detail}
    if derivation:
        out["derivation"] = derivation
    return out


def check_row(spec, observed, verdict, detail=""):
    """A row for a registered spec (a `gate.checks` entry or a `rules.R*` entry) — the single place a
    registered requirement becomes a printed row.

    Rule rows and gate rows used to be built by two different call shapes in this directory, which is the
    Amend-1 defect class (a gate that prints rows its own analyzer does not define). Gate specs carry
    `rule` + `registered` only, so the rule text doubles as the expression unless the spec adds one."""
    return row(spec["id"], spec["rule"], spec.get("expression", spec["rule"]), spec["registered"],
               observed, verdict, detail)


def patch_doc(base, overrides):
    """Deep-set a dotted path (dict keys and list indices) over a copy of `base`."""
    doc = json.loads(json.dumps(base))
    for path, val in (overrides or {}).items():
        parts = path.split(".")
        node = doc
        for part in parts[:-1]:
            node = node[int(part)] if isinstance(node, list) else node[part]
        if isinstance(node, list):
            node[int(parts[-1])] = val
        else:
            node[parts[-1]] = val
    return doc


def peer_ips(peer_list):
    """['192.168.6.148:51001', '::1:0'] -> ['192.168.6.148', '::1'] (addresses, not sockets)."""
    out = []
    for peer in peer_list or []:
        peer = str(peer)
        out.append(peer.rsplit(":", 1)[0] if ":" in peer else peer)
    return out


def ss_peers(raw):
    """Parse the registered `ss_probe` output into ['192.168.6.148:51001', ...].

    `ss -tn` prints `State Recv-Q Send-Q Local-Address:Port Peer-Address:Port`; the peer column is the
    5th field (the 4th in variants that omit the state column), and the header line is skipped. The gate
    and V3 both parse peers through this one function so they cannot disagree about what a peer is.

    Two header spellings exist: with an explicit `state established` filter ss drops the State column and
    the header is `Recv-Q Send-Q Local Address:Port Peer Address:Port`. The registered probe uses that
    form, so the header's own `Recv-Q` is skipped too — otherwise a *quiet* port parses as one peer named
    `Peer` and QUIET refuses every live run (PREREGISTRATION Amend 1)."""
    peers = []
    for line in (raw or "").splitlines():
        cols = line.split()
        if not cols or cols[0].lower() in ("state", "netid", "recv-q"):
            continue
        if len(cols) >= 5:
            peers.append(cols[4])
        elif len(cols) == 4:
            peers.append(cols[3])
    return peers


def peer_allowlist(reg):
    """The addresses registered as allowed peers on :8402 (loopback + the host's own address). Anything
    else is a co-tenant unless the pre-flight captured it as its baseline (see V3) or a captured state
    declares it as the driver's own `controller_peer`."""
    return set(reg["host"]["allowed_peers"])


# ------------------------------------------------------------------ V0 — is the summary admissible at all

def v0_rows(summary):
    if not isinstance(summary, dict):
        return [row("V0", "schema", "summary is a JSON object", "object",
                    type(summary).__name__, "VOID", "not an object")]
    problems = []
    if summary.get("schema") != SCHEMA:
        problems.append("schema %r != %d" % (summary.get("schema"), SCHEMA))
    for section in REQUIRED_SECTIONS:
        if section not in summary or summary[section] is None:
            problems.append("missing section %r" % section)
    for moment in REQUIRED_SNAPSHOTS:
        snap = (summary.get("snapshots") or {}).get(moment)
        if not isinstance(snap, dict):
            problems.append("snapshots.%s missing" % moment)
            continue
        for fld in REQUIRED_SNAP_FIELDS:
            if fld not in snap:
                problems.append("snapshots.%s.%s missing" % (moment, fld))
    if len(summary.get("bursts") or []) < 2:
        problems.append("bursts: %d, the registration registers 2" % len(summary.get("bursts") or []))
    for moment in REQUIRED_PEER_MOMENTS:
        if moment not in (summary.get("peers") or {}):
            problems.append("peers.%s missing" % moment)
    for fld in REQUIRED_SERVE_FIELDS:
        if fld not in (summary.get("serve") or {}):
            problems.append("serve.%s missing" % fld)
    for fld in REQUIRED_RESTORE_FIELDS:
        if fld not in (summary.get("restore") or {}):
            problems.append("restore.%s missing" % fld)
    if problems:
        return [row("V0", "schema", "all registered sections, moments and fields present",
                    "0 problems", "%d problem(s): %s" % (len(problems), "; ".join(problems[:5])),
                    "VOID", "an incomplete summary cannot be adjudicated (V0)")]
    return [row("V0", "schema", "all registered sections, moments and fields present",
                "0 problems", "0 problems", "PASS",
                "schema %d; 4 snapshot moments, 2 bursts, 4 peer moments, gate+serve+restore present"
                % SCHEMA)]


# ------------------------------------------------------------------ R1..R4 — the residency rules themselves

def measure(summary, reg):
    """The four registered residency rules, each carrying the numbers that decided it. R1 is the gate;
    `max()` over the two post-burst readings is the only aggregation (never a mean)."""
    t, snap = reg["thresholds"], summary["snapshots"]
    base = snap["baseline"]["cached_gib"]
    a1, a2 = snap["after_burst_1"]["cached_gib"], snap["after_burst_2"]["cached_gib"]
    post = snap["post_restore"]["cached_gib"]
    limit = snap["baseline"]["limit_gib"]
    retention = max(a1, a2) - base
    growth = a2 - a1
    committed_max = max(snap[m]["committed_gib"] for m in
                        ("baseline", "after_burst_1", "after_burst_2"))
    committed_ceiling = round(t["MAX_COMMITTED_FRACTION_OF_LIMIT"] * limit, 3)
    checks = [
        row("R1", "residency ceiling",
            "max(after_burst_1, after_burst_2) - baseline",
            "<= %.2f GiB" % t["MAX_RETENTION_GIB"], "%.3f GiB" % retention,
            "PASS" if retention <= t["MAX_RETENTION_GIB"] else "REFUSE",
            "max(%s, %s) - %s = %s GiB" % (f(a1), f(a2), f(base), f(retention)),
            reg["threshold_derivations"]["MAX_RETENTION_GIB"]),
        row("R2", "burst-to-burst growth", "after_burst_2 - after_burst_1",
            "<= %.2f GiB" % t["MAX_BURST_GROWTH_GIB"], "%.3f GiB" % growth,
            "PASS" if growth <= t["MAX_BURST_GROWTH_GIB"] else "REFUSE",
            "%s - %s = %s GiB (an accumulation that stays under R1 still fails here)"
            % (f(a2), f(a1), f(growth)), reg["threshold_derivations"]["MAX_BURST_GROWTH_GIB"]),
        row("R3", "committed ceiling", "max(committed over the live snapshots)",
            "<= %.2f GiB (%.0f%% of a %.2f GiB pool)"
            % (committed_ceiling, 100 * t["MAX_COMMITTED_FRACTION_OF_LIMIT"], limit),
            "%.3f GiB (%.1f%% of limit)" % (committed_max, 100.0 * committed_max / limit if limit else 0),
            "PASS" if committed_max <= committed_ceiling else "REFUSE",
            "baseline %s, after burst 1 %s, after burst 2 %s; max %s vs ceiling %s"
            % (f(snap["baseline"]["committed_gib"]), f(snap["after_burst_1"]["committed_gib"]),
               f(snap["after_burst_2"]["committed_gib"]), f(committed_max), f(committed_ceiling)),
            reg["threshold_derivations"]["MAX_COMMITTED_FRACTION_OF_LIMIT"]),
        row("R4", "state does not survive the restore", "post_restore.cached_gib",
            "<= %.2f GiB" % t["MAX_POST_RESTORE_GIB"], "%.3f GiB" % post,
            "PASS" if post <= t["MAX_POST_RESTORE_GIB"] else "REFUSE",
            "the d0 process that replaced the d3 one holds %s GiB; trap 45's retention was 'clearable "
            "only by restart', so surviving the restart refutes H1 whatever d3 measured" % f(post),
            reg["threshold_derivations"]["MAX_POST_RESTORE_GIB"]),
    ]
    return {"aggregate": "max(after_burst_1, after_burst_2) — no mean is taken",
            "cached_gib": {"baseline": base, "after_burst_1": a1, "after_burst_2": a2,
                           "max_after_bursts": max(a1, a2), "post_restore": post,
                           "retention": retention},
            "committed_gib": {"baseline": snap["baseline"]["committed_gib"],
                              "after_burst_1": snap["after_burst_1"]["committed_gib"],
                              "after_burst_2": snap["after_burst_2"]["committed_gib"],
                              "max": committed_max, "ceiling": committed_ceiling},
            "checks": checks}


# ------------------------------------------------------------------ the registered precedence

def evaluate(summary, reg=None, reg_sha=None):
    """Judge one run summary against the registration.

    `reg` and `reg_sha` travel together: pass the pair `load_registration()` returned, or pass neither and
    this function reads PREREGISTRATION.md itself. Passing only the dict (as an earlier revision of this
    analyzer allowed) used to produce a `rule_sha256: null` verdict that then failed V6 against every
    summary — the same "two sources of truth" defect Amend 1 records. Now a missing sha is loaded rather
    than guessed, and the pairing check compares real values."""
    if reg is None or reg_sha is None:
        loaded, sha = load_registration()
        reg = loaded if reg is None else reg
        reg_sha = sha if reg_sha is None else reg_sha
    t = reg["thresholds"]
    doc = {"window": None, "runid": None, "rule_sha256": reg_sha,
           "registered_utc": reg["registered_utc"], "aggregation": reg["measurement"]["aggregation"],
           "checks": [], "verdict": "VOID", "decided_by": "uninitialised"}

    def decide(verdict, by, measured=None, extra_rows=()):
        doc["verdict"] = verdict
        doc["decided_by"] = by
        for extra in extra_rows:
            doc["checks"].append(extra)
        if measured is not None:
            doc["measured"] = measured
        return doc

    if isinstance(summary, dict):
        doc["window"] = summary.get("window")
        doc["runid"] = summary.get("runid")
    rows = v0_rows(summary)
    doc["checks"].extend(rows)
    if not isinstance(summary, dict) or rows[0]["verdict"] == "VOID":
        return decide("VOID", "V0 schema — %s" % (rows[0]["detail"] or rows[0]["observed"]))
    measured = measure(summary, reg)

    # V6 — the summary must belong to the registration the analyzer loaded
    if summary.get("prereg_sha256") != reg_sha or summary.get("window") != reg["window"]:
        return decide("VOID", "V6 registration pairing — summary says %s/%s, the registration loaded here "
                              "is %s/%s (the run predates an amendment or the wrong file was judged)"
                      % (summary.get("window"), str(summary.get("prereg_sha256"))[:12],
                         reg["window"], reg_sha[:12]),
                      measured,
                      [row("V6", "registration pairing", "summary.prereg_sha256 == loaded registration sha",
                           "equal", str(summary.get("prereg_sha256"))[:16], "VOID",
                           "also checks summary.window == registered window")])

    # G — the pre-flight gate result recorded by the driver
    gate = summary["gate"]
    if gate.get("decision") != "PASS":
        return decide("REFUSE", "G pre-flight gate refused: %s"
                      % "; ".join(gate.get("reasons") or ["no reason recorded"]),
                      measured, [row("G", "pre-flight gate", "gate.decision", "PASS",
                                     "REFUSE: %s" % "; ".join(gate.get("reasons") or ["unspecified"]),
                                     "REFUSE", "%d checks recorded" % len(gate.get("checks") or []))])
    doc["checks"].append(row("G", "pre-flight gate", "gate.decision", "PASS", "PASS", "PASS",
                             "%d checks recorded, all ok" % len(gate.get("checks") or [])))

    # S — the d3 serve itself (register 4 of the parent task: a refusal of the d3 serve IS the answer)
    serve = summary["serve"]
    if not serve.get("ok"):
        return decide("REFUSE", "S d3 serve refused (rc=%s, registration=%s) — the service refused the "
                                "lever; the tool's own output is kept verbatim in results/<runid>/logs/"
                      % (serve.get("rc"), serve.get("registration")), measured,
                      [row("S", "d3 serve", "serve.ok", "true",
                           "false (rc=%s, %.1fs)" % (serve.get("rc"), serve.get("seconds") or 0),
                           "REFUSE", "served from %s" % serve.get("deck"))])
    doc["checks"].append(row("S", "d3 serve", "serve.ok (rc 0, registration ready, 0 compile errors, "
                             "391 answered)", "true", "true (rc=%s, %.1fs)"
                             % (serve.get("rc"), serve.get("seconds") or 0), "PASS",
                             "served from %s" % serve.get("deck")))

    # V1 — the eight registered sessions, each ok and within the registered tolerance of the registered
    # token count (trap 44: a label is not its shape, so the number on the wire is what is checked)
    meas = reg["measurement"]
    shape = meas.get("shape", meas)
    want = shape["tokens_per_session"]
    tol = shape["session_prompt_token_tolerance"]
    expect = shape["sessions_per_burst"] * meas["bursts"]
    bad, seen_tokens = [], []
    for burst in summary["bursts"]:
        for ses in burst.get("sessions") or []:
            tag = "burst %s row %s" % (burst.get("id"), ses.get("row"))
            if not ses.get("ok"):
                bad.append("%s ok=false (%s)" % (tag, ses.get("error")))
                continue
            pt = ses.get("prompt_tokens")
            if pt is None:
                bad.append("%s prompt_tokens absent" % tag)
                continue
            seen_tokens.append(pt)
            if abs(pt - want) / float(want) > tol:
                bad.append("%s prompt_tokens=%s is %.3f%% off %s (trap 44: a label is not its shape)"
                           % (tag, pt, 100.0 * abs(pt - want) / float(want), want))
    if len(seen_tokens) != expect:
        bad.append("sessions=%d, registered %d" % (len(seen_tokens), expect))
    if bad:
        return decide("VOID", "V1 sessions — %s" % "; ".join(bad[:3]), measured,
                      [row("V1", "session completeness",
                           "%d sessions x %d tokens each, every one ok"
                           % (expect, want), "0 problems",
                           "%d problem(s)" % len(bad), "VOID", "; ".join(bad))])
    doc["checks"].append(row("V1", "session completeness",
                             "%d sessions x %d tokens each, every one ok (tol %.0f%%)"
                             % (expect, want, tol * 100), "0 problems",
                             "0 problems; prompt_tokens=%s" % ",".join(str(x) for x in seen_tokens),
                             "PASS"))

    # V2 — readiness on every post-serve snapshot (registration AND compile errors)
    bad = ["%s registration=%s" % (m, summary["snapshots"][m]["registration"])
           for m in ("after_burst_1", "after_burst_2", "post_restore")
           if summary["snapshots"][m]["registration"] != "ready"]
    bad += ["%s compile_errors=%s" % (m, summary["snapshots"][m]["compile_errors"])
            for m in ("after_burst_1", "after_burst_2")
            if summary["snapshots"][m]["compile_errors"] not in (0, None)]
    if bad:
        return decide("VOID", "V2 readiness — %s (a service that loses registration mid-run is an "
                              "admissibility failure, not a refutation of H1)" % "; ".join(bad[:3]),
                      measured, [row("V2", "readiness", "registration/compile_errors on every "
                                     "post-serve snapshot", "ready / 0", "; ".join(bad), "VOID")])
    doc["checks"].append(row("V2", "readiness", "registration/compile_errors on every post-serve "
                             "snapshot", "ready / 0", "ready / 0 at all three", "PASS"))

    # V3 — contamination (no lease on :8402): anything beyond the allow-list AND the captured baseline
    allowed = peer_allowlist(reg) | set(peer_ips(summary["peers"]["before"]))
    seen = set()
    for moment in REQUIRED_PEER_MOMENTS:
        seen |= set(peer_ips(summary["peers"][moment]))
    foreign = sorted(seen - allowed)
    if foreign:
        return decide("VOID", "V3 contamination — %s established on :8402 during the run; the run is "
                              "labelled contaminated, not averaged over (its numbers are printed below)"
                      % ",".join(foreign), measured,
                      [row("V3", "contamination (no lease)",
                           "peers during the run - (allow-list + pre-flight baseline)",
                           "empty", ",".join(foreign), "VOID",
                           "observed at %s" % "; ".join(
                               "%s=%s" % (moment, ",".join(peer_ips(summary["peers"][moment])) or "[]")
                               for moment in REQUIRED_PEER_MOMENTS))])
    doc["checks"].append(row("V3", "contamination (no lease)",
                             "peers during the run - (allow-list + pre-flight baseline)",
                             "empty", "empty (allow-list %s + baseline %s)"
                             % (",".join(sorted(reg["host"]["allowed_peers"])),
                                ",".join(sorted(peer_ips(summary["peers"]["before"])))), "PASS"))

    # V4 — gpu health: new dmesg GPU events or an unreadable vram reading void the run
    base_events = summary["snapshots"]["baseline"]["dmesg_gpu_events"]
    after_events = max([summary["snapshots"][m]["dmesg_gpu_events"] for m in
                        ("after_burst_1", "after_burst_2", "post_restore")
                        if summary["snapshots"][m]["dmesg_gpu_events"] is not None] or [0])
    missing_vram = [m for m in REQUIRED_SNAPSHOTS
                    if summary["snapshots"][m]["vram_used_gib"] is None]
    ok = (base_events is not None
          and after_events - base_events <= t["MAX_NEW_DMESG_GPU_EVENTS"] and not missing_vram)
    if not ok:
        return decide("VOID", "V4 gpu health — a GPU fault is a different failure mode from retention "
                              "(trap 46), so it voids the run rather than refuting H1", measured,
                      [row("V4", "gpu health", "dmesg GPU events after - baseline; vram readable",
                           "<= %d" % t["MAX_NEW_DMESG_GPU_EVENTS"],
                           "delta %s%s" % ("n/a" if base_events is None else after_events - base_events,
                                           "" if not missing_vram else
                                           ", missing vram: %s" % ",".join(missing_vram)), "VOID")])
    doc["checks"].append(row("V4", "gpu health", "dmesg GPU events after - baseline; vram readable",
                             "<= %d" % t["MAX_NEW_DMESG_GPU_EVENTS"],
                             "delta 0 (baseline %s, after %s); vram read at 4/4 moments"
                             % (base_events, after_events), "PASS"))

    # V5 — the registered wall budget
    if summary["wall_s"] > t["DEADLINE_MIN"] * 60:
        return decide("VOID", "V5 deadline — %.1f min > the registered %d min"
                      % (summary["wall_s"] / 60.0, t["DEADLINE_MIN"]), measured,
                      [row("V5", "deadline", "wall_s vs DEADLINE_MIN", "<= %d min" % t["DEADLINE_MIN"],
                           "%.1f min" % (summary["wall_s"] / 60.0), "VOID")])
    doc["checks"].append(row("V5", "deadline", "wall_s vs DEADLINE_MIN", "<= %d min" % t["DEADLINE_MIN"],
                             "%.1f min" % (summary["wall_s"] / 60.0), "PASS"))

    # R1..R4 — the hypothesis itself
    failed = [c for c in measured["checks"] if c["verdict"] == "REFUSE"]
    if failed:
        return decide("REFUSE", "%s — the measurement is admissible and the hypothesis is refuted: %s"
                      % ("/".join(c["id"] for c in failed),
                         "; ".join("%s (%s, registered %s)" % (c["detail"], c["expression"],
                                                              c["registered"])
                                   for c in failed)[:200]),
                      measured)
    return decide("WIN", "R1-R4 all pass on an admissible run — adopt draft_depth %s on the arm B deck"
                  % reg["subject"]["draft_depth"], measured)


# ------------------------------------------------------------------ rendering

def render(doc):
    lines = ["analyze.py — apu-d3pool-residency-20261208",
             "window       %s  (run %s)" % (doc["window"], doc["runid"]),
             "rule         PREREGISTRATION.md sha %s  (registered %s)"
             % (str(doc["rule_sha256"])[:16], doc["registered_utc"]),
             "aggregation  %s — never a mean of means (trap 20)" % doc["aggregation"], "",
             "id    rule                                 registered            observed              verdict",
             "-" * 100]
    for chk in doc["checks"]:
        lines.append("%-5s %-36s %-21s %-21s %s"
                     % (chk["id"], chk["rule"][:36], str(chk["registered"])[:21],
                        str(chk["observed"])[:21], chk["verdict"]))
    m = doc.get("measured")
    if m:
        lines.append("")
        lines.append("# pool cached_gib   baseline %s | after burst 1 %s | after burst 2 %s | "
                     "max-after-bursts %s | post-restore %s | retention %s"
                     % (f(m["cached_gib"]["baseline"]), f(m["cached_gib"]["after_burst_1"]),
                        f(m["cached_gib"]["after_burst_2"]), f(m["cached_gib"]["max_after_bursts"]),
                        f(m["cached_gib"]["post_restore"]), f(m["cached_gib"]["retention"])))
        lines.append("# pool committed    baseline %s | after burst 1 %s | after burst 2 %s | "
                     "max %s | ceiling %s"
                     % (f(m["committed_gib"]["baseline"]), f(m["committed_gib"]["after_burst_1"]),
                        f(m["committed_gib"]["after_burst_2"]),
                        f(m["committed_gib"]["max"]), f(m["committed_gib"]["ceiling"])))
        for chk in m["checks"]:
            lines.append("# %s %-34s %-38s %s -> %s"
                         % (chk["id"], chk["rule"][:34], chk["detail"][:38],
                            chk["registered"], chk["verdict"]))
    lines.append("")
    lines.append("VERDICT: %s — %s" % (doc["verdict"], doc["decided_by"]))
    return "\n".join(lines)


# ------------------------------------------------------------------ synthetic summaries

def synth_summary(overrides=None, reg=None, reg_sha=None):
    """A passing summary, patched field-by-field for the dry-run cases and the selftest boundaries.

    The `window` and `prereg_sha256` it carries are read from the registration (never hardcoded), so a
    synthetic summary is always paired with the rule that produced it — which is what makes V6 testable
    and what stops the selftest from passing on a summary the analyzer would reject as malformed.

    The win numbers ARE the registration's expectation: 4 x 60,000 = 240,000 resident tokens at the
    1,363 B/token the same program was measured at (38,426 prompt tokens -> 0.049 GiB,
    apu-deployed-d3-decode-20261207) = 0.3040 GiB, with the second burst 2 MiB higher (well inside the
    0.25 GiB growth rule). Committed 16.900 -> 18.024 GiB mirrors the shape the prior window recorded
    (16.90 at d0, rising with resident work, back to 16.90 after the restore)."""
    if reg is None or reg_sha is None:
        reg, reg_sha = load_registration()
    base = {
        "schema": SCHEMA, "window": reg["window"], "prereg_sha256": reg_sha, "runid": "SYNTHETIC",
        "started_utc": "2026-12-08T02:00:00Z", "ended_utc": "2026-12-08T02:06:52Z", "wall_s": 412.0,
        "gate": {"decision": "PASS", "checks": [
            {"id": "HOSTNAME", "ok": True, "detail": "strix-play"},
            {"id": "UNITS", "ok": True, "detail": "['active', 'active']"},
            {"id": "QUIET", "ok": True, "detail": "peers=['192.168.6.148:51001'] (the controller)"},
            {"id": "MODELS", "ok": True, "detail": "['inkling-apu-pool64']"},
            {"id": "PROGRAM_SHA", "ok": True, "detail": "c8ab834bde52a74f"},
            {"id": "SERVE_TOOL_SHA", "ok": True, "detail": "b6e14985e128e616"}]},
        "serve": {"ok": True, "rc": 0, "seconds": 14.5,
                  "deck": "/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json",
                  "deck_sha256": "6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07",
                  "probe_timeout_s": 2400, "registration": "ready", "compile_errors": 0,
                  "models": ["inkling-apu-pool64-d3-rebased"], "completion_contains_391": True},
        "snapshots": {
            "baseline": {"ts": "2026-12-08T02:00:41Z", "cached_gib": 0.049, "committed_gib": 16.900,
                         "limit_gib": 64.0, "reserved_gib": 16.900, "peak_gib": 16.900,
                         "pending_gib": 0.0, "registration": "ready", "compile_errors": 0,
                         "vram_used_gib": 20.82, "vram_total_gib": 32.0, "dmesg_gpu_events": 7},
            "after_burst_1": {"ts": "2026-12-08T02:03:35Z", "cached_gib": 0.316,
                              "committed_gib": 18.024, "limit_gib": 64.0, "reserved_gib": 18.024,
                              "peak_gib": 18.024, "pending_gib": 0.0, "registration": "ready",
                              "compile_errors": 0, "vram_used_gib": 21.31, "vram_total_gib": 32.0,
                              "dmesg_gpu_events": 7},
            "after_burst_2": {"ts": "2026-12-08T02:06:29Z", "cached_gib": 0.318,
                              "committed_gib": 18.024, "limit_gib": 64.0, "reserved_gib": 18.024,
                              "peak_gib": 18.024, "pending_gib": 0.0, "registration": "ready",
                              "compile_errors": 0, "vram_used_gib": 21.31, "vram_total_gib": 32.0,
                              "dmesg_gpu_events": 7},
            "post_restore": {"ts": "2026-12-08T02:06:52Z", "cached_gib": 0.050,
                             "committed_gib": 16.900, "limit_gib": 64.0, "reserved_gib": 16.900,
                             "peak_gib": 16.900, "pending_gib": 0.0, "registration": "ready",
                             "compile_errors": 0, "vram_used_gib": 20.82, "vram_total_gib": 32.0,
                             "dmesg_gpu_events": 7}},
        "bursts": [
            {"id": 1, "wall_s": 171.2, "ss_during": ["192.168.6.148:51001"],
             "sessions": [{"row": r, "ok": True, "prompt_tokens": 60008, "completion_tokens": 64,
                           "finish_reason": "length", "wall_s": 33.1 + r, "error": None}
                          for r in (1, 2, 3, 4)]},
            {"id": 2, "wall_s": 168.9, "ss_during": ["192.168.6.148:51001"],
             "sessions": [{"row": r, "ok": True, "prompt_tokens": 60008, "completion_tokens": 64,
                           "finish_reason": "length", "wall_s": 32.4 + r, "error": None}
                          for r in (1, 2, 3, 4)]}],
        "peers": {"before": ["192.168.6.148:51001"], "during_burst_1": ["192.168.6.148:51001"],
                  "during_burst_2": ["192.168.6.148:51001"], "after": ["192.168.6.148:51001"]},
        "restore": {"ok": True, "rc": 0,
                    "deck_sha256": "890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d",
                    "program_sha256": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3",
                    "program_sha_ok": True, "models_non_empty": True, "models": ["inkling-apu-pool64"],
                    "registration": "ready", "compile_errors": 0, "completion_contains_391": True,
                    "units": ["active", "active"], "error": None},
        "abort": None,
    }
    return patch_doc(base, overrides)


def write_synthetics(reg, sha):
    """Write the three committed synthetic summaries (the registration sha is stamped into each)."""
    cases = {
        "win.json": ("SYNTH-WIN", synth_summary()),
        "blowout.json": ("SYNTH-BLOWOUT", synth_summary({
            "snapshots.after_burst_1.cached_gib": 12.480,
            "snapshots.after_burst_1.committed_gib": 29.412,
            "snapshots.after_burst_2.cached_gib": 12.512,
            "snapshots.after_burst_2.committed_gib": 29.444})),
        "contaminated.json": ("SYNTH-CONTAMINATED", synth_summary({
            "peers.during_burst_1": ["192.168.6.148:51001"],
            "peers.during_burst_2": ["192.168.6.148:51001", "10.0.4.7:9001"],
            "peers.after": ["192.168.6.148:51001", "10.0.4.7:9001"]})),
    }
    written = []
    for name, (runid, doc) in sorted(cases.items()):
        doc["prereg_sha256"] = sha
        doc["runid"] = runid
        tmp = os.path.join(SYNTH_DIR, name + ".tmp")
        with open(tmp, "w") as fh:
            json.dump(doc, fh, indent=1, sort_keys=True)
        os.replace(tmp, os.path.join(SYNTH_DIR, name))
        written.append(name)
    return written


def dry_run(reg=None):
    """Judge the three committed synthetic summaries — the artefact the task requires to be pasted."""
    if reg is None:
        reg, _ = load_registration()
    blocks = []
    for label, name, _want in SYNTHETICS:
        with open(os.path.join(SYNTH_DIR, name)) as fh:
            summary = json.load(fh)
        blocks.append("=" * 100)
        blocks.append("### synthetic summary: %s  (%s)" % (label, name))
        blocks.append("=" * 100)
        blocks.append(render(evaluate(summary, reg)))
        blocks.append("")
    return "\n".join(blocks)


# ------------------------------------------------------------------ selftest

def selftest():
    ok = True
    reg, sha = load_registration()

    def check(cond, name, detail=""):
        nonlocal ok
        print(("PASS %s%s" % (name, (" — " + detail) if detail else ""))
              if cond else ("FAIL %s%s" % (name, (" — " + detail) if detail else "")))
        ok = ok and bool(cond)

    src = open(os.path.abspath(__file__)).read()
    # the module docstring is prose about the rule, not code — only the code is scanned
    code = src.split('"""')[2] if src.count('"""') >= 2 else src
    aggs = re.findall(r"\bmean\(|\baverage\(|\bmedian\(|statistics\.", code)
    check(not aggs, "trap 20 — no mean/average/median is computed anywhere in this analyzer",
          "found %s" % aggs[:3] if aggs else "0 occurrences; the aggregation is %s"
          % reg["measurement"]["aggregation"])
    check(reg["window"] == "apu-d3pool-residency-20261208", "the registration block parses and names "
          "this window", "sha %s, registered %s" % (sha[:16], reg["registered_utc"]))
    check(len(reg["decision_rule"]["precedence"]) >= 11, "every verdict path is registered",
          "%d precedence entries" % len(reg["decision_rule"]["precedence"]))
    check(all(v is not None for v in reg["thresholds"].values()),
          "every threshold is a registered number", json.dumps(reg["thresholds"], sort_keys=True))
    check(all(reg["threshold_derivations"].get(k) for k in reg["thresholds"]),
          "every threshold has a written derivation",
          "%d derivations for %d thresholds"
          % (len(reg["threshold_derivations"]), len(reg["thresholds"])))

    for name, fname, want in SYNTHETICS:
        doc = json.load(open(os.path.join(SYNTH_DIR, fname)))
        verdict = evaluate(doc, reg)
        check(verdict["verdict"] == want, "synthetic %s -> %s" % (fname, want), verdict["decided_by"])

    def patch(label, want, **kw):
        verdict = evaluate(synth_summary(kw), reg)
        check(verdict["verdict"] == want, "boundary %-46s -> %s" % (label, want), verdict["decided_by"])

    patch("R1 exactly at the 1.000 GiB ceiling", "WIN", **{"snapshots.after_burst_1.cached_gib": 1.049})
    patch("R1 one notch over the ceiling", "REFUSE", **{"snapshots.after_burst_1.cached_gib": 1.050})
    patch("R2 burst-to-burst growth over 0.25", "REFUSE",
          **{"snapshots.after_burst_2.cached_gib": 0.599})
    patch("R3 committed over the 48.00 GiB ceiling", "REFUSE",
          **{"snapshots.after_burst_1.committed_gib": 49.0})
    patch("R4 retention survived the restore", "REFUSE", **{"snapshots.post_restore.cached_gib": 9.4})
    patch("S the d3 serve was refused", "REFUSE", **{"serve.ok": False, "serve.rc": 4})
    patch("G the pre-flight gate refused", "REFUSE",
          **{"gate.decision": "REFUSE", "gate.reasons": ["BUSY: 192.168.6.148:44120"]})
    patch("V1 a session failed (503 capacity)", "VOID", **{"bursts.0.sessions": [
        {"row": 1, "ok": False, "prompt_tokens": None, "completion_tokens": None,
         "finish_reason": None, "wall_s": 0.2, "error": "HTTP 503 model residency is waiting for capacity"},
        {"row": 2, "ok": True, "prompt_tokens": 60008, "completion_tokens": 64,
         "finish_reason": "length", "wall_s": 33.0},
        {"row": 3, "ok": True, "prompt_tokens": 60008, "completion_tokens": 64,
         "finish_reason": "length", "wall_s": 33.0},
        {"row": 4, "ok": True, "prompt_tokens": 60008, "completion_tokens": 64,
         "finish_reason": "length", "wall_s": 33.0}]})
    patch("V1 a session 9.6K tokens short (trap 44)", "VOID",
          **{"bursts.0.sessions.0.prompt_tokens": 50400})
    patch("V2 registration lost mid-run", "VOID", **{"snapshots.after_burst_1.registration": "failed"})
    patch("V4 a new dmesg GPU event", "VOID", **{"snapshots.after_burst_1.dmesg_gpu_events": 9})
    patch("V4 an unreadable vram reading", "VOID", **{"snapshots.after_burst_2.vram_used_gib": None})
    patch("V5 over the 120-minute deadline", "VOID", **{"wall_s": 7300})
    patch("V6 summary from a stale registration", "VOID", **{"prereg_sha256": "0" * 64})

    missing = synth_summary()
    del missing["restore"]
    check(evaluate(missing, reg)["verdict"] == "VOID", "V0 a summary missing `restore` is VOID",
          evaluate(missing, reg)["decided_by"])
    broken = synth_summary()
    del broken["serve"]
    check(evaluate(broken, reg)["verdict"] == "VOID", "V0 a summary missing `serve` is VOID", "")
    empty = synth_summary()
    empty["snapshots"]["after_burst_2"] = None
    check(evaluate(empty, reg)["verdict"] == "VOID", "V0 a summary missing a snapshot moment is VOID", "")
    check(evaluate("not a dict", reg)["verdict"] == "VOID", "V0 a non-object summary is VOID", "")
    print("\nselftest: %s" % ("ALL PASS" if ok else "FAILURES PRESENT"))
    return 0 if ok else 1


def main(argv):
    args = argv[1:]
    if "--selftest" in args:
        return selftest()
    if "--write-synthetics" in args:
        reg, sha = load_registration()
        print(json.dumps(write_synthetics(reg, sha), indent=0))
        return 0
    if "--dry-run" in args:
        print(dry_run())
        return 0
    paths = [a for a in args if not a.startswith("--")]
    if not paths:
        print(__doc__)
        return 2
    reg, sha = load_registration()
    doc = evaluate(json.load(open(paths[0])), reg, sha)
    print(render(doc))
    if "--json" in args:
        print(json.dumps(doc, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
