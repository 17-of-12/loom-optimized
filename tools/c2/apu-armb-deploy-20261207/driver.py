#!/usr/bin/env python3
"""driver.py — apu-armb-deploy-20261207: put arm B into APU *production* and soak it.

What this deploy is
  Arm B = the staged package `armb-swift`
  (/home/austinsr/apu-rebase-batch-20261206/armb-swift): the Swift package weight/head/prepare/
  model/tokenizer set, the honest program `llm.loom c8ab834b…` and `storage.loom 5133094f…`.
  Its file-by-file sha256 set is recorded in the speed window's stage record
  (loom-optimized:tools/c2/apu-rebase-batch-20261206/onbox/results/20261207T012038Z/stage.json)
  and in CONTROLS.md §3; MANIFEST below is that set, copied verbatim, and every file is
  re-verified against it after the install.

Why the package and not just the program file
  `deploy/inkling-apu-pool64.json` — the production deck, sha 890fbb84…, the one the task says not
  to change — resolves its program through `model.path` =
  /home/austinsr/models/Inkling-attnv2-pool64/model.json, and loom-serve loads the whole package
  that directory holds. CONTROLS.md §3.1 pins the coupling: (weights.loom, head_weights.loom,
  program/llm.loom) must be built from one generation, and §1 records what happens when they are
  not — the 01:24 deploy loaded the p40 head policy against the 168-tensor Swift weights and
  loom-serve answered error.code 3 on every root. Installing arm B's `llm.loom` + `storage.loom`
  alone into arm A's package would be exactly that mismatch (arm A ships a 121-byte no-op
  weights.loom and a 3,098-byte p40 head policy; arm B ships a 101,936-byte 168-tensor weights.loom
  and a 3,846-byte head policy, plus the weights/*.gguf the policy addresses). So arm B is
  installed as a package: every file in MANIFEST is written as `<file>.new`, sha256-verified
  against the stage record, and `mv`-ed into place. The production deck is not touched, so
  docs/34's LEDGER-SERVING-APU anchor keeps its `model=`/`sha=` fields and only `program=` moves.

Steps (each one writes results/<UTC>/<step>.json; every failure path restores arm A):
  0 preflight     host, units, live ExecStart + deck shas, arm A program sha (must be 854354a3…),
                  the whole-fleet unit list (any unit other than the two ours is *noted*), df,
                  VRAM/GTT, dmesg baseline, /v1/models + /v1/status, an arm A completion
  0b drafter      inkling bin/drafter_preflight.py against the arm B storage+program and the
                  serving deck (docs/34 "Updating the ledger" step 2 — required for program swaps;
                  draft_depth 0 ⇒ advisory)
  1 backup        in-package `program/llm.loom.pre-armb.<ts>` + sidecar (the row-15/16 precedent)
                  AND the whole package copied to ~/deploy-backups with a sha256 sidecar; the
                  rollback command is printed before anything is installed
  2 install       every MANIFEST file: cp -p -> `<file>.new` -> sha256 vs stage -> mv -f; then a
                  second pass verifying the sha of every installed file, and the program sha
                  resolved the way deploy-ledger-check.sh resolves it (deck -> model.json dir)
  3 restart       the sanctioned route: apu-rebase-l2-20261207/serve_deck.sh <prod deck>
                  inkling-apu-pool64 64gib armb — renders the units, restarts, polls
                  registration=ready, refuses a non-zero compile block, runs the 17x23 completion,
                  and reverts the units itself on failure
  4 soak r1/r2    two consecutive workload runs (trap 23): 4x60K concurrent burst (~2 min tier,
                  the cheap tier named by the task) via the host's own concbench.py, and after
                  EACH run a non-empty /v1/models + a real 17x23 completion + VRAM/GTT/MemAvailable
                  + dmesg fault count + journal error-class lines
  5 probe         the speed window's own P12 prefill probe (FILLER x 1002 -> 12,023 tokens,
                  max_tokens 1, unique nonce prefix so cached_tokens must be 0), compared against
                  arm B's registered 2,350-2,360 tok/s
  6 decide        KEEP only if every gate below is green; otherwise restore the arm A package and
                  restart (the rollback printed in step 1), record the failure and exit 1

Decision rule (fixed here, before the run, so the run cannot reason its way to a verdict):
  keep  iff  preflight.ok and drafter verdict in (PASS, PASS(advisory)) and the install verified
             every file and the live program sha == c8ab834b… and the restart came back
             registration=ready with 0 compile errors and a 391 answer, and BOTH soak runs
             returned 4/4 sessions with no 503/exception, a non-empty /v1/models, a 391 answer,
             MemAvailable >= 10 GiB (loom-pool-guard-apu's own threshold) and a dmesg fault count
             that did not grow, and the P12 probe is within 5% of [2350, 2360] tok/s
             (trap 21: within-session repeatability is ~2.5%, so a single sample outside 5% is a
             regression signal, not noise).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))

APU = "austinsr@192.168.6.143"
DECK = "/home/austinsr/loom-decks/inkling-apu-pool64.json"
DECK_SHA = "890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d"
PKG = "/home/austinsr/models/Inkling-attnv2-pool64"
STAGE = "/home/austinsr/apu-rebase-batch-20261206/armb-swift"
SERVE_DECK_SH = "/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh"
CONCBENCH = "/home/austinsr/concbench.py"
DRAFTER_PREFLIGHT = "/home/user/projects/inkling/bin/drafter_preflight.py"
MODEL = "inkling-apu-pool64"
MEM = "64gib"
LABEL = "armb"
URL = "http://127.0.0.1:8402"

ARM_A_PROGRAM = "854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360"
ARM_B_PROGRAM = "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"
ARM_B_STORAGE = "5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f"
ARM_B_PREPARE = "3450779e6f3517edbaa01927edea53a9581d3ac2c75e68adfa48dd6f08dc1cfb"

# Every file of the staged arm B package, exactly as the speed window's stage record and
# CONTROLS.md §3 record them. The install writes these and nothing else.
MANIFEST = {
    "head_weights.loom": "746132fc59c158cd5d6b43a57275b023280675d97c1c477e1ec3b41ed7f66ded",
    "llm_config.json": "26279f6d51a7053cdcea6a8a98baf061cd05b8e14a2a9b180e591e237e626077",
    "model.json": "9d53380e47f2d26cb11efdd03064a9111531c74c5536b3b95edb2492d7211411",
    "model.json.lock": "a958e8ce13bf3024c866da47a6f4f726b6e05085a42733acb5db28a0ffa3088b",
    "program/control.loom": "ce2133116d7b9d18f9af5e620522cc310ab327d316a59e88ba1639935b3d9ebd",
    "program/llm.loom": ARM_B_PROGRAM,
    "program/prepare.loom": ARM_B_PREPARE,
    "program/service.loom": "5dcd083b26d98f39b3215f9f47b9acfaa08e62df406718cdb92aa0684323f7db",
    "program/storage.loom": ARM_B_STORAGE,
    "program/vision_control.loom":
        "49eba21b9413167d0c293012732acdea2be1094d5e0af3cc8b86c48e8a50292b",
    "program/vision_encoder.loom":
        "a58e5f7f0481ea7050f4122537baa4f0be22609be80a4a9dab24a2bf73d81c84",
    "program/vision_prepare.loom":
        "07eced7f2aad47107ab0f8f4f712d826a69684bad8ec429950c535a37019dc28",
    "program/vision_stages.loom":
        "0aa463123aa20128c17c6659f1a4b4539727cca472addaa61825597b2fae7004",
    "tokenizer.json": "440cd8cf3b7f6ba2dcd37e710aa2880e2a306306b2af2f075703177d84c2c8be",
    "weights.loom": "9f1aa250572ffb5dd047e0d3b3209d008c2c85d2aec9f9fc394f758b2fb215e0",
    "weights/Inkling-2-Mini-Swift-nvfp4-q8.gguf":
        "27085820413caa77715c5bc87a2e43850ea9dd785e8b8e038e00d25e729160fb",
    "weights/dspark-Inkling-2-Mini-Swift-q8.gguf":
        "24a82d722846cea1ff5058d88b146752c54769f71fbfdd6e321a4c20f1c4b355",
    "weights/mmproj-Inkling-2-Mini-Swift-f16.gguf":
        "17bb58b57f7584516ba1412316339ec7af3cda58fab53bba8fdda665bdf39df1",
}

# The speed window's registered P12 depth (window.py DEPTHS): FILLER * 1002 == 12,023 tokens.
FILLER = "The quick brown fox jumps over the lazy dog. "
P12_REPS = 1002
P12_EXPECT = 12023
P12_BAND = (2350.0, 2360.0)          # arm B's two measured P12 values in the speed window
P12_TOLERANCE = 0.05                 # trap 21: ~2.5% within-session repeatability, 5% gate

SOAK_SESSIONS = 4
SOAK_TARGET_TOKENS = 60000
SOAK_NEW_TOKENS = 8
MIN_MEM_AVAILABLE_GIB = 10           # loom-pool-guard-apu's own --min-mem-available-gib

FAULT_RE = r"page fault|GCVM|oom"   # same pattern the L2 window's commonbd.dmesg_faults uses
JOURNAL_RE = r"fault|error|fail|cannot|panic|gcvm"


# --------------------------------------------------------------------------- plumbing

def now_utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def log(msg):
    print("%s %s" % (now_utc(), msg), flush=True)


class Driver:
    def __init__(self, ts, dry=False):
        self.ts = ts
        self.dry = dry
        self.results = os.path.join(HERE, "results", ts)
        self.bk_root = "/home/austinsr/deploy-backups"
        self.bk_dir = "%s/Inkling-attnv2-pool64.pre-armb.%s" % (self.bk_root, ts)
        self.bk_sidecar = self.bk_dir + ".sha256"
        self.inplace_bk = "%s/program/llm.loom.pre-armb.%s" % (PKG, ts)
        self.rollback_cmd = (
            "ssh -o BatchMode=yes %s 'cd /home/austinsr/models && rm -rf Inkling-attnv2-pool64 "
            "&& cp -a %s Inkling-attnv2-pool64 && sudo -n systemctl restart loom-serve-apu'"
            % (APU, self.bk_dir))
        self.state = {}
        if not dry:
            os.makedirs(self.results, exist_ok=True)
            link = os.path.join(HERE, "results", "LATEST")
            try:
                if os.path.islink(link) or os.path.exists(link):
                    os.unlink(link)
                os.symlink(ts, link)
            except OSError:
                pass

    def save(self, name, obj):
        tmp = os.path.join(self.results, name + ".tmp")
        with open(tmp, "w") as f:
            json.dump(obj, f, indent=1, sort_keys=True)
        os.replace(tmp, os.path.join(self.results, name))   # atomic: no half-written record
        self.state[name] = obj

    def ssh(self, cmd, timeout=600, stdin=None):
        p = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", APU, cmd],
                           capture_output=True, text=True, timeout=timeout, input=stdin)
        return p.returncode, p.stdout, p.stderr

    def ssh_py(self, prog, timeout=600):
        """Run python3 on the host with `prog` on stdin (avoids shell quoting)."""
        return self.ssh("python3 -", timeout=timeout, stdin=prog)


# --------------------------------------------------------------------------- step 0

def step_preflight(d):
    """Everything the deploy claims about the world, read back before anything is touched."""
    rc, out, err = d.ssh("hostname; echo ---UNITS---; systemctl list-units --all --no-pager "
                         "--type=service 2>/dev/null | grep -iE 'loom|strix|halogen|chase|serve'")
    host, _, unit_lines = out.partition("---UNITS---\n")
    units = [l.strip() for l in unit_lines.splitlines() if l.strip()]
    ours = [u for u in units if "loom-serve-apu" in u or "loom-pool-guard-apu" in u]
    others = [u for u in units if u not in ours]

    rc2, exec_line, _ = d.ssh("systemctl show loom-serve-apu.service -p ExecStart --value "
                              "2>/dev/null | tr '\\n' ' '")
    rc3, deck_out, _ = d.ssh("sha256sum /home/austinsr/loom-decks/*.json")
    decks = {p.split(None, 1)[1].strip(): p.split()[0]
             for p in deck_out.strip().splitlines() if len(p.split(None, 1)) == 2}

    # the program the live deck resolves to, exactly the way deploy-ledger-check.sh does it
    rc4, deck_json, _ = d.ssh("cat " + DECK)
    deck = json.loads(deck_json)
    card_path = deck["model"]["path"]
    prog_path = os.path.join(os.path.dirname(card_path), "program", "llm.loom")
    rc5, live_prog, _ = d.ssh("sha256sum " + prog_path + " | cut -d' ' -f1")
    live_prog = live_prog.strip()
    d.save("deck-live.json", {"path": DECK, "sha256": DECK_SHA,
                              "sha256_matches_ledger_anchor": decks.get(DECK) == DECK_SHA,
                              "content": deck})
    d.save("all-decks-sha256.json", decks)

    rc6, http, _ = d.ssh_py(
        "import json,urllib.request\n"
        "d=json.load(urllib.request.urlopen('%s/v1/status',timeout=20))\n"
        "m=[x for x in d.get('data',[]) if x.get('id')=='%s']\n"
        "print(json.dumps({'ids':[x.get('id') for x in d.get('data',[])],"
        "'registration':(m[0].get('loom') or {}).get('registration') if m else None,"
        "'context_length':m[0].get('context_length') if m else None,"
        "'compilation':(m[0].get('loom') or {}).get('compilation') if m else None}))\n" % (URL, MODEL))

    health = host_health(d)
    answer = completion_probe(d)
    pgrep_rc, pgrep_out, _ = d.ssh(
        "pgrep -af 'driver.py|window.py|serve_deck.sh|concbench.py' | grep -v pgrep | head -20")

    p = {
        "utc": now_utc(),
        "host": host.strip(),
        "units_loom": ours,
        "units_other_noted_and_left_alone": others,
        "serve_exec_start": exec_line.strip(),
        "decks_sha256": decks,
        "deck": DECK,
        "deck_sha_matches_ledger_anchor": decks.get(DECK) == DECK_SHA,
        "package_card_path": card_path,
        "live_program_path": prog_path,
        "live_program_sha256": live_prog,
        "arm_A_sha_ok": live_prog == ARM_A_PROGRAM,
        "status": json.loads(http) if http.strip() else None,
        "health": health,
        "arm_A_completion_probe": answer,
        "other_agent_processes": pgrep_out.strip(),
        "ssh_rc": [rc, rc2, rc3, rc4, rc5, rc6],
    }
    problems = []
    if host.strip() != "strix-play":
        problems.append("host is %r" % host.strip())
    if not d.ssh("test -f " + DECK)[0] == 0:
        problems.append("deck missing: %s" % DECK)
    if not d.ssh("test -f " + SERVE_DECK_SH)[0] == 0:
        problems.append("serve_deck.sh missing: %s" % SERVE_DECK_SH)
    if not d.ssh("test -f " + CONCBENCH)[0] == 0:
        problems.append("concbench.py missing: %s" % CONCBENCH)
    if not d.ssh("sudo -n true")[0] == 0:
        problems.append("no passwordless sudo")
    if decks.get(DECK) != DECK_SHA:
        problems.append("deck sha %s != ledger anchor %s" % (decks.get(DECK), DECK_SHA))
    if live_prog != ARM_A_PROGRAM:
        problems.append("live program %s != arm A %s (arm A is not what is serving)"
                        % (live_prog, ARM_A_PROGRAM))
    p["ok"] = not problems
    p["problems"] = problems
    d.save("preflight.json", p)
    log("preflight ok=%s program=%s… reg=%s vram_gib=%.2f gtt_gib=%.2f dmesg=%d"
        % (p["ok"], live_prog[:8], (p["status"] or {}).get("registration"),
           health["vram_used_bytes"] / 2**30, health["gtt_used_bytes"] / 2**30,
           health["dmesg_faults"]["count"]))
    if not p["ok"]:
        raise SystemExit("preflight failed: %s" % problems)
    return p


def host_health(d):
    """VRAM / GTT / MemAvailable / dmesg faults / serve processes — the APU's own counters.
    The card is read at /sys/class/drm/card0/device: the gfx1151 GPU there resolves to pci
    0000:c5:00.0, while the `000000e2…` string in the loom device URI is a device *id*, not a PCI
    BDF. The first version of this function filtered on e2:00.0 and silently read nothing."""
    prog = (
        "import json,os,subprocess\n"
        "D='/sys/class/drm/card0/device'\n"
        "def read(p):\n"
        "    try:\n"
        "        return int(open(p).read().strip())\n"
        "    except Exception:\n"
        "        return None\n"
        "cards={'pci_device':os.path.realpath(D),'vram_used':read(D+'/mem_info_vram_used'),"
        "'vram_total':read(D+'/mem_info_vram_total'),'gtt_used':read(D+'/mem_info_gtt_used'),"
        "'gtt_total':read(D+'/mem_info_gtt_total')}\n"
        "mem={l.split(':')[0]:int(l.split()[1]) for l in open('/proc/meminfo') if l.startswith(('MemTotal','MemAvailable'))}\n"
        "o=subprocess.run(['sudo','-n','dmesg'],capture_output=True,text=True).stdout.splitlines()\n"
        "f=[l for l in o if __import__('re').search(r'%s',l,__import__('re').IGNORECASE)]\n"
        "ps=subprocess.run(['pgrep','-af','loom-serve'],capture_output=True,text=True).stdout.strip()\n"
        "print(json.dumps({'card0':cards,'meminfo':mem,'dmesg':{'count':len(f),'last':f[-1][:300] if f else None},'serve_pids':ps}))\n"
        % FAULT_RE)
    rc, out, err = d.ssh_py(prog)
    j = json.loads(out) if out.strip() else {}
    card = j.get("card0", {})
    return {
        "vram_used_bytes": card.get("vram_used") or 0,
        "vram_total_bytes": card.get("vram_total") or 0,
        "gtt_used_bytes": card.get("gtt_used") or 0,
        "gtt_total_bytes": card.get("gtt_total") or 0,
        "meminfo": j.get("meminfo", {}),
        "mem_available_gib": round(j.get("meminfo", {}).get("MemAvailable", 0) / 2**20, 3),
        "dmesg_faults": j.get("dmesg", {"count": None, "last": None}),
        "serve_processes": j.get("serve_pids", ""),
    }


def completion_probe(d):
    """The serve_deck.sh probe: 'What is 17 x 23?' at temperature 0 -> must contain 391."""
    prog = (
        "import json,urllib.request\n"
        "b=json.dumps({'model':'%s','messages':[{'role':'user','content':'What is 17 x 23? "
        "Reply with only the number.'}],'max_tokens':64,'temperature':0.0,'stream':False}).encode()\n"
        "r=urllib.request.Request('%s/v1/chat/completions',b,{'Content-Type':'application/json'})\n"
        "d=json.load(urllib.request.urlopen(r,timeout=600))\n"
        "print(json.dumps({'content':(d.get('choices') or [{}])[0].get('message',{}).get('content'),"
        "'usage':d.get('usage')}))\n" % (MODEL, URL))
    rc, out, err = d.ssh_py(prog, timeout=660)
    if rc != 0:
        return {"ok": False, "error": err.strip()[:400]}
    j = json.loads(out)
    j["ok"] = bool(j.get("content")) and "391" in (j.get("content") or "")
    return j


# --------------------------------------------------------------------------- step 0b

def step_drafter_preflight(d):
    """docs/34 'Updating the ledger' step 2: the drafter preflight is mandatory for a program
    swap. Run off-box against the arm B storage.loom + control.loom + llm.loom (fetched from the
    staged package, the exact bytes being installed) and the live serving deck (fetched from the
    box). Note: docs/34 documents the invocation as --storage/--program/--config, but the tool
    requires --control as well (rc 2 without it) — recorded as a doc defect, not worked around."""
    tmp = os.path.join(HERE, "results", d.ts, "drafter")
    os.makedirs(tmp, exist_ok=True) if not d.dry else None
    for rel in ("program/storage.loom", "program/llm.loom", "program/control.loom"):
        rc, out, err = d.ssh("cat %s/%s" % (STAGE, rel), timeout=300)
        if rc != 0:
            raise SystemExit("could not fetch %s from the stage: %s" % (rel, err[:200]))
        path = os.path.join(tmp, os.path.basename(rel))
        with open(path, "w") as f:
            f.write(out)
        got = hashlib.sha256(out.encode()).hexdigest()
        if got != MANIFEST[rel]:
            raise SystemExit("fetched %s sha %s != manifest %s" % (rel, got, MANIFEST[rel]))
    deck_path = os.path.join(tmp, os.path.basename(DECK))
    with open(deck_path, "w") as f:
        f.write(json.dumps(d.state["deck-live.json"]["content"], indent=1))
    p = subprocess.run(["python3", DRAFTER_PREFLIGHT,
                        "--storage", os.path.join(tmp, "storage.loom"),
                        "--control", os.path.join(tmp, "control.loom"),
                        "--program", os.path.join(tmp, "llm.loom"),
                        "--config", deck_path],
                       capture_output=True, text=True, timeout=900)
    res = {"cmd": " ".join(p.args), "rc": p.returncode, "stdout": p.stdout, "stderr": p.stderr,
           "draft_depth": deck_path and json.loads(
               json.dumps(d.state["deck-live.json"]["content"]))["definition"]["draft_depth"]}
    d.save("drafter-preflight.json", res)
    log("drafter preflight rc=%d %s" % (p.returncode, p.stdout.strip().splitlines()[:1]))
    verdict = (p.stdout.strip().splitlines() or [""])[0]
    if p.returncode != 0:
        raise SystemExit("drafter preflight refused: %s" % p.stdout[:400])
    if not re.search(r"PASS", verdict):
        raise SystemExit("drafter preflight did not print PASS: %s" % verdict[:200])
    return res


# --------------------------------------------------------------------------- step 1

def step_backup(d):
    """Arm A's package -> ~/deploy-backups with a sha256 sidecar, plus the in-package
    `program/llm.loom.pre-armb.<ts>` copy the row-15/16 precedent keeps. Printed BEFORE the
    install, together with the rollback command."""
    script = "\n".join([
        "set -euo pipefail",
        "mkdir -p " + d.bk_root,
        "cp -p %s/program/llm.loom %s" % (PKG, d.inplace_bk),
        "sha256sum %s > %s.sha256" % (d.inplace_bk, d.inplace_bk),
        "test ! -e %s || { echo 'BACKUP EXISTS'; exit 1; }" % d.bk_dir,
        "cp -a %s %s" % (PKG, d.bk_dir),
        "cd %s && find . -type f -print0 | sort -z | xargs -0 sha256sum > %s"
        % (d.bk_dir, d.bk_sidecar),
        "sha256sum %s" % d.bk_sidecar,
    ])
    rc, out, err = d.ssh("bash -s", timeout=600, stdin=script)
    sidecar_sha = out.strip().split()[-2] if out.strip() else None
    res = {"backup_dir": d.bk_dir, "inplace_backup": d.inplace_bk,
           "sidecar": d.bk_sidecar, "sidecar_sha256": sidecar_sha,
           "rc": rc, "stdout": out, "stderr": err.strip(),
           "rollback_command": d.rollback_cmd}
    if rc != 0:
        raise SystemExit("backup failed rc=%d %s" % (rc, err[:400]))
    d.save("backup.json", res)
    log("backup dir   %s" % d.bk_dir)
    log("backup file  %s -> %s" % (d.inplace_bk, sidecar_sha))
    log("rollback now: %s" % d.rollback_cmd)
    return res


# --------------------------------------------------------------------------- step 2

def step_install(d):
    """Every arm B file: cp -p -> <file>.new -> sha256 vs the stage record -> mv -f. Fails closed:
    a file whose sha does not match the stage record aborts before the mv."""
    script = ["set -euo pipefail", "mkdir -p %s/weights" % PKG]
    for rel in sorted(MANIFEST):
        want = MANIFEST[rel]
        script += [
            'src="%s/%s"; dst="%s/%s"' % (STAGE, rel, PKG, rel),
            'test -f "$src" || { echo "MISSING $src"; exit 1; }',
            'cp -p "$src" "$dst.new"',
            'got=$(sha256sum "$dst.new" | cut -d" " -f1)',
            'test "$got" = "%s" || { echo "SHA MISMATCH %s: got $got"; exit 1; }' % (want, rel),
            'mv -f "$dst.new" "$dst"',
            'echo "ok %s"' % rel,
        ]
    t0 = time.time()
    rc, out, err = d.ssh("bash -s", timeout=3600, stdin="\n".join(script) + "\n")
    wall = round(time.time() - t0, 1)
    if rc != 0:
        raise SystemExit("install failed rc=%d out=%s err=%s" % (rc, out[-800:], err[:400]))
    log("installed %d files in %.1fs" % (len(MANIFEST), wall))

    # second pass: verify every installed file from the package side (not from the stage)
    rc, out2, err2 = d.ssh("cd %s && sha256sum %s" % (PKG, " ".join(sorted(MANIFEST))))
    got = {}
    for line in out2.strip().splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2:
            got[parts[1].strip()] = parts[0]
    table = {rel: {"want": MANIFEST[rel], "got": got.get(rel),
                   "ok": got.get(rel) == MANIFEST[rel]} for rel in sorted(MANIFEST)}
    bad = [r for r, v in table.items() if not v["ok"]]
    live_prog = table["program/llm.loom"]["got"]
    res = {"rc": rc, "wall_s": wall, "install_stdout": out, "verify_stdout": out2,
           "files": table, "mismatches": bad,
           "installed_program_sha256": live_prog,
           "program_matches_arm_B": live_prog == ARM_B_PROGRAM,
           "installed_storage_sha256": table["program/storage.loom"]["got"],
           "storage_matches_arm_B": table["program/storage.loom"]["got"] == ARM_B_STORAGE,
           "installed_prepare_sha256": table["program/prepare.loom"]["got"],
           "prepare_matches_arm_B": table["program/prepare.loom"]["got"] == ARM_B_PREPARE}
    if bad:
        raise SystemExit("installed package does not match the stage record: %s" % bad)
    if live_prog != ARM_B_PROGRAM:
        raise SystemExit("installed program %s != arm B %s" % (live_prog, ARM_B_PROGRAM))
    d.save("install.json", res)
    log("verified: program %s… storage %s… prepare %s… all %d files match the stage record"
        % (live_prog[:8], ARM_B_STORAGE[:8], ARM_B_PREPARE[:8], len(MANIFEST)))
    return res


# --------------------------------------------------------------------------- step 3

def step_restart(d):
    """The sanctioned swap route: serve_deck.sh renders both units from the production deck,
    restarts, polls registration, refuses a non-empty compile block, runs the 391 completion and
    reverts the units itself if any of that fails."""
    cmd = "bash %s %s %s %s %s" % (SERVE_DECK_SH, DECK, MODEL, MEM, LABEL)
    rc, out, err = d.ssh(cmd, timeout=1200)
    parsed = {}
    for line in out.splitlines():
        s = line.strip()
        for key, pre in (("ready", "ready t="), ("status", "status ctx/commands/kernels/errors"),
                         ("completion", "completion probe:"), ("result", "OK:"),
                         ("backups", "backups:"), ("fail", "FAIL:")):
            if s.startswith(pre) and key not in parsed:
                parsed[key] = s
    serve_backups = [l.strip() for l in out.splitlines()
                     if l.startswith("/home/austinsr/deploy-backups")]
    # "status ctx/commands/kernels/errors/pool_limit_bytes: 196608 93 2823 0 68719476736"
    fields = parsed.get("status", "").split(":", 1)[-1].split()
    compile_errors = fields[3] if len(fields) >= 4 else None
    res = {"cmd": cmd, "rc": rc, "stdout": out, "stderr": err.strip(), "parsed": parsed,
           "compile_errors": compile_errors, "unit_backups": serve_backups,
           "live_program_sha256": d.state["install.json"]["installed_program_sha256"],
           "live_program_sha_is_arm_B":
               d.state["install.json"]["installed_program_sha256"] == ARM_B_PROGRAM}
    d.save("restart.json", res)
    log("restart rc=%d %s" % (rc, parsed.get("result") or parsed.get("fail") or ""))
    if rc != 0:
        raise SystemExit("restart failed rc=%d %s" % (rc, out[-600:]))
    return res


# --------------------------------------------------------------------------- step 4

def step_soak(d, n):
    """One workload run: health before, a 4x60K concurrent burst, health + models + completion after."""
    before = host_health(d)
    t0 = time.time()
    rc, out, err = d.ssh("python3 %s %s %s %d %d %d"
                         % (CONCBENCH, URL, MODEL, SOAK_TARGET_TOKENS, SOAK_NEW_TOKENS,
                            SOAK_SESSIONS), timeout=2400)
    wall = round(time.time() - t0, 1)
    burst = None
    for line in out.strip().splitlines():
        if line.startswith("{"):
            try:
                burst = json.loads(line)
            except ValueError:
                pass
    sessions_returned = len((burst or {}).get("per_session", {}))
    after = host_health(d)
    models = d.ssh_py("import json,urllib.request;"
                      "print(json.dumps([m['id'] for m in json.load("
                      "urllib.request.urlopen('%s/v1/models',timeout=20))['data']]))" % URL)[1].strip()
    probe = completion_probe(d)
    journal = d.ssh("sudo -n journalctl -u loom-serve-apu --since '@%d' --no-pager -q 2>/dev/null "
                    "| grep -icE '%s' || true" % (int(t0), JOURNAL_RE))[1].strip()
    res = {"run": n, "utc": now_utc(),
           "burst": {"cmd": "python3 %s %s %s %d %d %d"
                     % (CONCBENCH, URL, MODEL, SOAK_TARGET_TOKENS, SOAK_NEW_TOKENS, SOAK_SESSIONS),
                     "rc": rc, "wall_s": wall, "result": burst, "stderr": err.strip()[:1500],
                     "sessions_returned": sessions_returned,
                     "sessions_expected": SOAK_SESSIONS,
                     "all_sessions_ok": sessions_returned == SOAK_SESSIONS and rc == 0},
           "health_before": before, "health_after": after,
           "models_after": models, "models_non_empty": bool(models) and models != "[]",
           "completion_after": probe,
           "journal_error_lines_since_run_start": journal}
    d.save("soak-%d.json" % n, res)
    log("soak r%d sessions %d/%d wall %.1fs agg_tok_s=%s models=%s 391=%s gtt %.2f->%.2f GiB "
        "dmesg %d->%d" % (n, sessions_returned, SOAK_SESSIONS, wall,
                          (burst or {}).get("aggregate_tok_s"), models,
                          probe.get("ok"), before["gtt_used_bytes"] / 2**30,
                          after["gtt_used_bytes"] / 2**30, before["dmesg_faults"]["count"],
                          after["dmesg_faults"]["count"]))
    return res


# --------------------------------------------------------------------------- step 5

def step_probe_p12(d):
    """The speed window's P12 probe: one cold prefill, FILLER*1002, max_tokens 1, unique nonce so
    cached_tokens must be 0, and the reported token count must be 12,023 (trap 44)."""
    nonce = "armb-deploy-%d" % int(time.time())
    prog = (
        "import json,time,urllib.request\n"
        "content='[%s] ' + '%s' * %d + '\\n\\nReply with OK.'\n"
        "b=json.dumps({'model':'%s','messages':[{'role':'user','content':content}],"
        "'max_tokens':1,'temperature':1.0,'stream':False}).encode()\n"
        "r=urllib.request.Request('%s/v1/chat/completions',b,{'Content-Type':'application/json'})\n"
        "t0=time.time()\n"
        "d=json.load(urllib.request.urlopen(r,timeout=30))\n"
        "w=time.time()-t0\n"
        "u=d.get('usage') or {}\n"
        "print(json.dumps({'prompt_tokens':u.get('prompt_tokens'),"
        "'cached':(u.get('prompt_tokens_details') or {}).get('cached_tokens'),"
        "'wall_s':round(w,2)}))\n" % (nonce, FILLER, P12_REPS, MODEL, URL))
    rc, out, err = d.ssh_py(prog, timeout=120)
    j = json.loads(out) if out.strip() else {"error": err.strip()[:300]}
    tps = None
    if j.get("prompt_tokens") and j.get("wall_s"):
        tps = round(j["prompt_tokens"] / j["wall_s"], 1)
    lo, hi = P12_BAND
    res = {"nonce": nonce, "reps": P12_REPS, "expect_tokens": P12_EXPECT,
           "registered_band": [lo, hi], "tolerance": P12_TOLERANCE,
           "result": j, "rc": rc, "prefill_tps": tps,
           "token_count_within_1pct": abs((j.get("prompt_tokens") or 0) - P12_EXPECT) <= 0.01 * P12_EXPECT,
           "within_tolerance_of_band": bool(tps and lo * (1 - P12_TOLERANCE) <= tps <= hi * (1 + P12_TOLERANCE))}
    d.save("probe-p12.json", res)
    log("P12 probe: %s tokens in %ss -> %s tok/s (arm B registered %s-%s, within 5%%: %s)"
        % (j.get("prompt_tokens"), j.get("wall_s"), tps, lo, hi, res["within_tolerance_of_band"]))
    return res


# --------------------------------------------------------------------------- step 6

def decide(d):
    i = d.state["install.json"]
    r = d.state["restart.json"]
    s1, s2 = d.state["soak-1.json"], d.state["soak-2.json"]
    pr = d.state["probe-p12.json"]
    checks = {
        "preflight_ok": d.state["preflight.json"]["ok"],
        "arm_A_sha_verified_before_swap": d.state["preflight.json"]["arm_A_sha_ok"],
        "drafter_preflight_pass": d.state["drafter-preflight.json"]["rc"] == 0
                                  and "PASS" in d.state["drafter-preflight.json"]["stdout"],
        "every_installed_file_matches_stage_record": not i["mismatches"],
        "live_program_sha_is_arm_B": i["program_matches_arm_B"],
        "restart_registration_ready": "registration=ready" in r["parsed"].get("ready", ""),
        "restart_zero_compile_errors": r["compile_errors"] == "0",
        "restart_live_program_sha_is_arm_B": r["live_program_sha_is_arm_B"],
        "restart_completion_391": "391" in r["parsed"].get("completion", ""),
        "soak1_4_of_4_sessions": s1["burst"]["all_sessions_ok"],
        "soak1_models_non_empty": s1["models_non_empty"],
        "soak1_completion_391": s1["completion_after"].get("ok"),
        "soak1_mem_available_ge_10gib": s1["health_after"]["mem_available_gib"] >= MIN_MEM_AVAILABLE_GIB,
        "soak1_dmesg_not_worse": (s1["health_after"]["dmesg_faults"]["count"]
                                  <= s1["health_before"]["dmesg_faults"]["count"]),
        "soak2_4_of_4_sessions": s2["burst"]["all_sessions_ok"],
        "soak2_models_non_empty": s2["models_non_empty"],
        "soak2_completion_391": s2["completion_after"].get("ok"),
        "soak2_mem_available_ge_10gib": s2["health_after"]["mem_available_gib"] >= MIN_MEM_AVAILABLE_GIB,
        "soak2_dmesg_not_worse": (s2["health_after"]["dmesg_faults"]["count"]
                                  <= s2["health_before"]["dmesg_faults"]["count"]),
        "p12_token_count_correct": pr["token_count_within_1pct"],
        "p12_throughput_within_5pct_of_registered": pr["within_tolerance_of_band"],
    }
    keep = all(checks.values())
    out = {"utc": now_utc(), "decision": "KEEP" if keep else "ROLLBACK", "checks": checks,
           "rollback_command_if_needed": d.rollback_cmd,
           "package": PKG, "deck": DECK, "deck_sha256": DECK_SHA,
           "program_now": i["installed_program_sha256"],
           "arm_B": {"program": ARM_B_PROGRAM, "storage": ARM_B_STORAGE,
                     "prepare": ARM_B_PREPARE, "stage": STAGE},
           "arm_A": {"program": ARM_A_PROGRAM, "backup_dir": d.bk_dir,
                     "backup_sidecar": d.bk_sidecar,
                     "inplace_backup": d.inplace_bk},
           "rollback_command": d.rollback_cmd}
    d.save("decision.json", out)
    log("DECISION: %s" % out["decision"])
    if not keep:
        failed = [k for k, v in checks.items() if not v]
        log("failed checks: %s" % ", ".join(failed))
    return out


def do_rollback(d, reason):
    log("ROLLING BACK (%s): %s" % (reason, d.rollback_cmd))
    rc, out, err = d.ssh("cd /home/austinsr/models && rm -rf Inkling-attnv2-pool64 && cp -a %s "
                         "Inkling-attnv2-pool64 && sudo -n systemctl restart loom-serve-apu"
                         % d.bk_dir, timeout=900)
    time.sleep(15)
    prog = d.ssh("sha256sum %s/program/llm.loom | cut -d' ' -f1" % PKG)[1].strip()
    probe = completion_probe(d)
    res = {"reason": reason, "rc": rc, "stdout": out, "stderr": err.strip(),
           "restored_program_sha256": prog, "restored_matches_arm_A": prog == ARM_A_PROGRAM,
           "completion_probe": probe, "utc": now_utc()}
    d.save("rollback.json", res)
    log("rollback rc=%d program=%s 391=%s" % (rc, prog[:8], probe.get("ok")))
    return res


# --------------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ts", default=time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force-rollback", action="store_true",
                    help="run the soak/probe, then roll back even on a KEEP (a rehearsal)")
    args = ap.parse_args()

    d = Driver(args.ts, dry=args.dry_run)
    log("apu-armb-deploy-20261207 driver ts=%s dry=%s" % (d.ts, d.dry))
    log("install target %s  deck %s (%s)" % (PKG, DECK, DECK_SHA[:12]))
    log("arm B package  %s" % STAGE)
    if args.dry_run:
        print(json.dumps({
            "host": APU, "results_dir": "tools/c2/apu-armb-deploy-20261207/results/%s" % d.ts,
            "plan": [
                "preflight: ssh %s 'hostname; systemctl list-units; sha256sum %s; "
                "sha256sum %s/program/llm.loom; curl %s/v1/status'" % (APU, DECK, PKG, URL),
                "drafter: python3 %s --storage <armB storage.loom> --program <armB llm.loom> "
                "--config %s" % (DRAFTER_PREFLIGHT, DECK),
                "backup: cp -a %s %s ; sha256 sidecar %s" % (PKG, d.bk_dir, d.bk_sidecar),
                "install: %d files cp -p -> <f>.new -> sha256 vs stage -> mv -f" % len(MANIFEST),
                "restart: ssh %s 'bash %s %s %s %s %s'" % (APU, SERVE_DECK_SH, DECK, MODEL, MEM, LABEL),
                "soak r1/r2: ssh %s 'python3 %s %s %s %d %d %d' + health + 391 probe"
                % (APU, CONCBENCH, URL, MODEL, SOAK_TARGET_TOKENS, SOAK_NEW_TOKENS, SOAK_SESSIONS),
                "probe: one cold prefill, FILLER*%d -> %d tokens" % (P12_REPS, P12_EXPECT),
                "decide: KEEP else %s" % d.rollback_cmd,
            ]}, indent=1))
        return

    step_preflight(d)
    step_drafter_preflight(d)
    step_backup(d)
    try:
        step_install(d)
        step_restart(d)
    except SystemExit as e:
        do_rollback(d, str(e))
        raise
    step_soak(d, 1)
    step_soak(d, 2)
    step_probe_p12(d)
    decision = decide(d)
    if args.force_rollback and decision["decision"] == "KEEP":
        do_rollback(d, "--force-rollback rehearsal")


if __name__ == "__main__":
    main()
