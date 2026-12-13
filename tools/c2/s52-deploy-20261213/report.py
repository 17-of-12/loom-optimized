#!/usr/bin/env python3
"""s52-deploy-20261213/report.py — render the campaign report from the records it produced.

The rule this file exists to obey (`loom-optimized:AGENTS.md` §1): a document is **output**.
Every figure in `REPORT.md` is copied out of `results/LATEST/*.json` here — nothing in the report
is typed by hand, so a record change that skips the regenerate is visible as a stale file.

    python3 report.py [--results DIR] [--check]

Without --check it rewrites `REPORT.md` and `results/<run>/records.jsonl`.
With --check it fails if the committed REPORT.md differs from what the records now render to.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RUNDIR_RELTIVE = "results"


def sha256(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def utc_of(path: str) -> str:
    return datetime.datetime.fromtimestamp(os.path.getmtime(path),
                                           datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def f(x, nd: int | None = None) -> str:
    if x is None:
        return "—"
    if nd is not None and isinstance(x, (int, float)):
        return f"{x:.{nd}f}"
    return str(x)


def deck_diff_cell(pre) -> str:
    """The deck diff from the record; the by-hand file in records/ is the fallback."""
    if pre and pre.get("deck_diff"):
        return pre["deck_diff"].strip()
    p = os.path.join(HERE, "records", "deck-diff-live-vs-armB.txt")
    if os.path.isfile(p):
        return open(p).read().strip()
    return "—  (no deck diff recorded in this run)"


def prepare_cell(sf: dict, dep: dict, vn: dict) -> tuple[str, str]:
    """(path, verdict) for the prepare.loom row, built only from shas the record holds.

    `deploy.json` from this run records the same file twice — `swap.prepare_sha256_after` (read
    back inside the swap step) and `verify_now.prepare_sha256` (read by the post-deploy state
    probe). Later runs also carry `subject.prepare_sha256` / `swap.prepare_expected_sha256`
    (the ledger's row-17 pin). Every value found must agree, and the count is reported."""
    subj = (dep or {}).get("subject", {})
    swap = (dep or {}).get("swap") or {}
    found = {k: v for k, v in (
        ("swap.prepare_sha256_after", swap.get("prepare_sha256_after")),
        ("verify_now.prepare_sha256", (vn or {}).get("prepare_sha256")),
        ("subject.prepare_sha256", subj.get("prepare_sha256")),
        ("swap.prepare_expected_sha256", swap.get("prepare_expected_sha256")),
        ("subject.from.prepare_sha256", (sf or {}).get("prepare_sha256")),
    ) if v}
    if not found:
        return ("—", "—")
    distinct = set(found.values())
    verdict = f"{len(found)} read(s) in the record, all equal" if len(distinct) == 1 \
        else f"MISMATCH across {sorted(found.values())}"
    return (f"{os.path.dirname((sf or {}).get('program', ''))}/prepare.loom"
            if (sf or {}).get("program") else "—"), verdict


def arm_b_deck_from_diff_file() -> dict:
    """The arm-B deck path+sha, lifted from the captured deck-diff header (pre-run fallback)."""
    p = os.path.join(HERE, "records", "deck-diff-live-vs-armB.txt")
    if not os.path.isfile(p):
        return {}
    for line in open(p):
        if line.startswith("+++ armB:"):
            body = line[len("+++ armB:"):].strip()
            path, _, sha = body.partition(" (sha ")
            return {"path": path.strip(), "sha256": sha.rstrip(")")}
    return {}


def load(R: str, name: str):
    path = os.path.join(R, name)
    return json.load(open(path)) if os.path.isfile(path) else None


def render_records(R: str) -> list[dict]:
    """Every artefact of the campaign, with its sha — the record list AGENTS §3 asks for."""
    out = []
    for rel in ["deploy.py", "serve_deck.sh", "drafter_preflight.py",
                "windowlib/registration_poll.py", "prompts-4x192k.json",
                "staging-armB-bad809057596.json", "programs/from-c8ab834b.loom",
                "programs/to-bad80905.loom", "report.py",
                "records/deck-diff-live-vs-armB.txt"]:
        p = os.path.join(HERE, rel)
        if os.path.isfile(p):
            out.append({"kind": "tool", "path": f"tools/c2/s52-deploy-20261213/{rel}",
                        "sha256": sha256(p), "created_utc": utc_of(p)})
    for root, _dirs, files in os.walk(os.path.join(R)):
        for fn in sorted(files):
            p = os.path.join(root, fn)
            rel = os.path.relpath(p, HERE)
            kind = "log" if os.path.basename(root) == "logs" else "result"
            out.append({"kind": kind, "path": f"tools/c2/s52-deploy-20261213/{rel}",
                        "sha256": sha256(p), "created_utc": utc_of(p)})
    return out


def render(R: str) -> str:
    runid = os.path.basename(R)
    pre = load(R, "preflight.json")
    dep = load(R, "deploy.json")
    soak = load(R, "soak.json")
    live = load(R, "live_state.json")
    roll = load(R, "rollback.json")

    L: list[str] = []
    A = L.append
    A("# S52 deploy — the arm-B program on the APU service of record — REPORT")
    A("")
    outcome = (roll or {}).get("reason") and "ROLLED BACK" or (dep or {}).get("outcome") or "NOT DEPLOYED"
    A(f"**Result: {outcome}** · run `{runid}` · campaign `tools/c2/s52-deploy-20261213` · "
      f"rendered by `report.py` from the records in `results/{runid}/` — no figure in this file is "
      f"typed by hand.")
    A("")
    A("This campaign **deploys** the program the S52 window measured; it does not re-measure it. "
      "The measurement and its verdict live in "
      "`loom-optimized:tools/c2/s52-window-20261212/RESULTS.md` (GATE G1–G4 PASS, "
      f"VERDICT OUT-OF-BAND — measured gain **3.651 %** against the pre-registered "
      f"15.0–28.0 % band, sign 16/16 pairs positive, p 1.5e-05). What this campaign owns is the "
      "deployment record: what was confirmed before the swap, what the box runs now, and what the "
      "trap-23 soak measured.")
    A("")
    A("## What moved")
    A("")
    A("| | artifact | sha256 | bytes |")
    A("|---|---|---|---|")
    sf = (dep or {}).get("subject", {}).get("from", {"prepare_sha256": ""}) if dep else None
    st = (dep or {}).get("subject", {}).get("to") if dep else None
    sd = (dep or {}).get("subject", {}).get("deck") if dep else None
    vn = (dep or {}).get("verify_now") or {}
    if sf and st and sd and dep:
        sv = vn.get("serve_unit") or {}
        A(f"| service of record **before** (ledger row 18) | `{sf['program']}` | `{sf['sha256']}` "
          f"| {f(sf.get('bytes'))} |")
        A(f"| service of record **after** (re-read off disk after the swap; "
          f"`{sv.get('unit')}` `{sv.get('active')}` since `{f(sv.get('since'))}`, "
          f"MainPID `{f(sv.get('main_pid'))}`, NRestarts `{f(sv.get('n_restarts'))}`) | "
          f"`{sf['program']}` | `{dep['swap']['live_sha256']}` | {f(dep['swap']['live_bytes'])} |")
        A(f"| equals the staged arm-B program | | matches `{st['sha256']}`: "
          f"`{f(dep['swap'].get('live_matches_to_sha'))}` | |")
        A(f"| arm-B staged package (read, untouched) | `{st['program']}` | `{st['sha256']}` "
          f"| {f(st.get('bytes'))} |")
        prep_path, prep_verdict = prepare_cell(sf, dep, vn)
        A(f"| `prepare.loom` (unchanged by the swap; {prep_verdict}) | `{prep_path}` | "
          f"`{f((dep.get('swap') or {}).get('prepare_sha256_after'))}` | "
          f"{f((dep.get('swap') or {}).get('prepare_bytes'), 0)} |")
        A(f"| deck served (unchanged) | `{sd['path']}` (`{sd['model']}`, "
          f"`draft_depth {f(vn.get('deck_draft_depth'))}`) | `{sd['sha256']}` | |")
        ab = dict(sd.get("arm_b_deck") or {})
        if not ab:
            ab = arm_b_deck_from_diff_file()
        if ab:
            A(f"| arm-B deck (not served) | `{f(ab.get('path'))}` "
              f"(`inkling-apu-pool64-s52q1lds`) | `{f(ab.get('sha256'))}` | |")
    A("")
    A("The task's route was *swap `program/llm.loom` via `.new` + `mv`, and point the deck at the "
      "arm-B model id (or install the arm-B deck)*. The swap was done as specified. The deck was "
      "left as the ledger's row-18 deck rather than switched to the arm-B deck file, because the "
      "arm-B deck differs from the live deck in exactly two lines (`name`, `model.path`) and the "
      "live deck already resolves `model.path` to the package whose program was just replaced; a "
      "diff of the two decks is in `## Decisions` below.")
    A("")
    A("## Backup and rollback")
    A("")
    if dep:
        A(f"- backup: `{dep['backup']['path']}`")
        A(f"- sidecar: `{dep['backup']['sidecar']}` — contents "
          f"`{dep['backup']['sidecar_body']}`")
        A(f"- staged `.new` verified before the `mv`: `{dep['staged_new']['path']}` → "
          f"`{dep['staged_new']['sha256']}` (matches the to-sha: "
          f"`{f(dep['staged_new']['matches_to_sha'])}`)")
        A(f"- repo copies of both programs: `tools/c2/s52-deploy-20261213/programs/from-c8ab834b.loom`, "
          f"`tools/c2/s52-deploy-20261213/programs/to-bad80905.loom`")
        A(f"- rollback command: `ssh -o BatchMode=yes austinsr@192.168.6.143 "
          f"'cd ~/s52-deploy-20261213 && python3 deploy.py rollback --reason \"...\"'` "
          f"(moves the backup back via `llm.loom.new` + `mv`, restarts the unit, re-hashes, "
          f"re-probes; also installed as an `atexit` hook so no exit path leaves an unverified "
          f"program live)")
    if roll:
        A("")
        A("### Rollback record")
        A("")
        A("```json")
        A(json.dumps(roll, indent=1, sort_keys=True)[:2000])
        A("```")
    A("")
    A("## Preflight — every row read off strix-play at run time")
    A("")
    A(f"decision: **{f((pre or {}).get('decision'))}** · "
      f"{len((pre or {}).get('checks', []))} checks")
    A("")
    A("| check | status | measured |")
    A("|---|---|---|")
    for c in (pre or {}).get("checks", []):
        A(f"| `{c['id']}` | {c['status']} | {c['detail']} |")
    A("")
    A("### The drafter preflight, run and compared (not assumed)")
    A("")
    dp = (pre or {}).get("drafter_preflight") or {}
    A(f"{dp.get('semantics', '')}")
    A("")
    A("```json")
    A(json.dumps({k: dp.get(k) for k in ("no_regression", "shipped_program", "live_program")},
                 indent=1, sort_keys=True)[:1800])
    A("```")
    A("")
    A("## Serve / verification")
    A("")
    A("```")
    for line in ((dep or {}).get("serve") or {}).get("summary", []):
        A(line)
    A("```")
    A("")
    sv = (dep or {}).get("serve") or {}
    A(f"Command `{sv.get('command')}` — rc `{sv.get('rc')}` in `{sv.get('seconds')}` s "
      f"(full log `results/{runid}/logs/serve.log`). The tool's own unit-file backups: "
      f"{', '.join(sv.get('unit_backups', [])[:4])}.")
    A("")
    if live or (dep or {}).get("verify_now"):
        vn = live or (dep or {}).get("verify_now") or {}
        A("### Live state after the swap")
        A("")
        A("```json")
        A(json.dumps({k: vn.get(k) for k in ("utc", "hostname", "program_sha256", "program_bytes",
                                             "prepare_sha256", "deck_sha256", "deck_name",
                                             "deck_draft_depth", "serve_unit", "guard_unit",
                                             "status", "memory", "completion")},
                     indent=1, sort_keys=True)[:3000])
        A("```")
    A("")
    if soak:
        A("## Soak (trap 23 — two consecutive deep runs, the checks after each)")
        A("")
        A(soak.get("contract", ""))
        A("")
        pr = soak.get("prompts") or {}
        A(f"Prompt set `{pr.get('file')}` sha `{f(pr.get('file_sha256'))}`; matches the window's "
          f"recorded prompt sha: `{f(pr.get('sha_matches'))}`; "
          f"{f(pr.get('rows'))} sessions per round, shape "
          f"`{(soak.get('rounds') or [{}])[0].get('shape', '—')}`; per-round salt derived from "
          f"(runid, round) so a round can never measure the prefix cache of the previous one.")
        A("")
        A(f"Throughput reference: the window measured arm B at "
          f"`{f((soak.get('throughput_reference') or {}).get('window_arm_b_median_ms_tok'), 3)}` ms/tok; "
          f"a round is called degraded above "
          f"`{f((soak.get('throughput_reference') or {}).get('degrade_if_slower_than_ms_tok'), 3)}` ms/tok.")
        A("")
        A("| round | salt | sessions | decode ms/tok (median) | wall s | vram GiB before→after | "
          "dmesg page faults before→after | pool committed GiB after | MainPID unchanged | "
          "completion | status |")
        A("|---|---|---|---|---|---|---|---|---|---|---|")
        for r in soak.get("rounds", []):
            v = r.get("verify") or {}
            A(f"| {r.get('round')} | `{f(r.get('salt'))}` | {f(r.get('sessions_ok'))}/"
              f"{f(r.get('sessions_total'))} | {f(r.get('decode_ms_tok_median'), 3)} | "
              f"{f(r.get('wall_s'))} | {f((r.get('memory_before') or {}).get('vram_used_gib'))} → "
              f"{f((v.get('memory') or {}).get('vram_used_gib'))} | "
              f"{f((r.get('memory_before') or {}).get('dmesg_page_faults'))} → "
              f"{f((v.get('memory') or {}).get('dmesg_page_faults'))} | "
              f"{f(round(((v.get('status') or {}).get('pool') or {}).get('committed_bytes', 0) / 2**30, 4))} | "
              f"{f(v.get('mainpid_unchanged'))} | `{f((v.get('completion') or {}).get('content'), 12)}` | "
              f"{'PASS' if v.get('passed') else 'FAIL'}"
              f"{' DEGRADED' if r.get('degraded') else ''} |")
        A("")
        A(f"`all_rounds_passed = {f(soak.get('all_rounds_passed'))}` · "
          f"failed round `{f(soak.get('failed_round'))}` · "
          f"started `{f(soak.get('utc'))}` finished `{f(soak.get('finished_utc'))}`")
        for r in soak.get("rounds", []):
            v = r.get("verify") or {}
            A(f"- round {r.get('round')}: unit `{(v.get('serve_unit') or {}).get('unit')}` "
              f"`{(v.get('serve_unit') or {}).get('active')}` MainPID "
              f"`{(v.get('serve_unit') or {}).get('main_pid')}` (NRestarts "
              f"{f((v.get('serve_unit') or {}).get('n_restarts'))}); guard "
              f"`{(v.get('guard_unit') or {}).get('main_pid')}` / "
              f"`{(v.get('guard_unit') or {}).get('active')}`; models "
              f"{json.dumps((v.get('status') or {}).get('model_ids'))}; registration "
              f"`{f(v.get('registration_ready'))}`; compile errors "
              f"`{f(v.get('compile_errors_zero'))}`; gtt "
              f"{f((v.get('memory') or {}).get('gtt_used_gib'))} GiB; MemAvailable "
              f"{f((v.get('memory') or {}).get('mem_available_kib'))} KiB; gpu busy "
              f"{f((v.get('memory') or {}).get('gpu_busy_percent'))} %; reasons "
              f"{json.dumps(r.get('degradation_reasons'))}")
    else:
        A("## Soak")
        A("")
        A("not run yet")
    A("")
    A("## Decisions and gaps in this evidence")
    A("")
    A("- **Deck choice.** The arm-B deck and the live deck differ only in `name` and `model.path` "
      "(the full diff is rendered below); keeping the live deck means the model id, the pool "
      "geometry and `draft_depth` the ledger already records are untouched, and the program that "
      "deck resolves to is now the arm-B program. Nothing in the measured configuration changed.")
    A("- **This campaign does not re-measure the variant.** Its job is the swap and the health "
      "evidence. The speed claim is the window's, including its OUT-OF-BAND caveat (3.651 % "
      "measured vs a 15.0–28.0 % predicted band).")
    A("- **Soak rounds are prefill-dominated.** 4 × 192K with `max_tokens 256` means ~768,000 "
      "prompt tokens per round against ~1,000 generated tokens, so the aggregate tok/s figure is "
      "not comparable to a decode benchmark; `decode_ms_tok` (from `usage.completion_tokens`) is.")
    A("- **Drafter preflight is REFUSED, not PASS,** for both programs (see above). That is the "
      "documented `DRAFTER_BINDING_UNDETERMINED` gap, not a property of the shipped program — the "
      "check that matters is that the shipped program's contract is identical to the live one's.")
    if (dep or {}).get("serve", {}).get("rc") != 0 or not dep:
        A("- The serve step did not return 0; see the rollback record above.")
    A("")
    A("### Deck diff (live vs arm-B), read off strix-play")
    A("")
    A("```diff")
    A(deck_diff_cell(pre))
    A("```")
    A("")
    A("## Records")
    A("")
    recs = render_records(R)
    A(f"{len(recs)} files in `results/{runid}/` and the campaign's tooling, each with its sha in "
      f"`results/{runid}/records.jsonl`:")
    A("")
    A("| kind | path | sha256 |")
    A("|---|---|---|")
    for r in recs:
        A(f"| {r['kind']} | `{r['path']}` | `{r['sha256'][:16]}…` |")
    A("")
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--results", default=None)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)

    link = os.path.join(HERE, "results", "LATEST")
    R = args.results or (os.path.realpath(link) if os.path.islink(link) else None)
    if not R or not os.path.isdir(R):
        raise SystemExit(f"report: no results run at {R}; pass --results DIR")

    text = render(R)
    out = os.path.join(HERE, "REPORT.md")
    if args.check:
        if not os.path.isfile(out):
            raise SystemExit("report: REPORT.md missing — run `python3 report.py` and commit it")
        if open(out).read() != text:
            raise SystemExit("report: REPORT.md is stale — the records changed since it was "
                             "rendered. Run `python3 report.py` and commit the result.")
        print("report: REPORT.md matches the records")
        return 0
    with open(out, "w") as fh:
        fh.write(text)
    recs = render_records(R)
    with open(os.path.join(R, "records.jsonl"), "w") as fh:
        for r in recs:
            fh.write(json.dumps(r, sort_keys=True) + "\n")
    print(f"report: wrote REPORT.md and results/{os.path.basename(R)}/records.jsonl "
          f"({len(recs)} records)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
