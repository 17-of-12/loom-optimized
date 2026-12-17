#!/usr/bin/env python3
"""check-doc-pins.py — do the sha256 tables in this repository's documents match the tree?

Lane W31-B (implement-halogen), 2026-12-17.

WHY THIS EXISTS
---------------
Documents in this campaign pin artifacts by hash — "the W26-A pairing record
`w26a-armd/records/w26a-pairing.json` sha256 `6baf8d54…`" — and until now nothing
machine-checked those pairings, so they were hand-caught only. Two named defects motivated it:

  * **W29-C D1** (fixed in place by W30-A in `544da02`): DETERMINISM-BOUNDARY §1 item 4 and §8
    quoted `6baf8d54e5aff8750bf2265195783c8a710cae638b3264dc675723153a38e3d1` for
    `w26a-armd/records/w26a-pairing.json`. The file, the git blob and `SHA256SUMS` all say
    `638eb9f5b5b9358a169847658056ea283d658a6bf0a3378566754a1c298ad027`; the quoted string
    existed nowhere in the tree (pi-dispatch investigation `81af7e4a-aac6-4cbe-97e8-37f3828af115`).
  * **W29-C D3**: the W28-B map hashes were swapped between `w28b-admit-logz/records/w5/
    w28b-admit-map.md` (`.md` = `0901726d…`) and its sibling `.json` (`.json` = `b0ed3ef3…`) —
    the right hash, the wrong file.

`docs/DETERMINISM-BOUNDARY-20261217.md` §4 records 14-of-15 §8 pins as verified *by hand*;
W30-B row 408 asked for a tool. This is it.

WHAT COUNTS AS A CLAIM (a closed set of formats, on purpose)
------------------------------------------------------------
The gate must not invent claims, so only these documented shapes are read:

  `table`    a markdown table whose header declares a hash column — a header cell matching
             `\\b(sha256|sha256sum|sha|hash|digest)\\b` (`| artifact | sha256 |`,
             `| artifact | live sha256 | matches |`, `| hsaco sha256 |`). Every data row yields
             one claim per hash in its hash columns: the hash is the backticked 64-hex token (or
             a backticked `prefix…` of 12..63 hex, a legitimate abbreviation — matched by
             prefix); the path is the last path token in the row *before* the hash column (that
             cell is what the row labels the hash), falling back to the first path token after
             it. A table without a hash column (`| salt | prompt bytes |`, `| shape | tok/s |`)
             yields nothing, so salts, shapes and KL statistics can never be read as pins.
  `inline`  prose of the form `` `path/to/file` sha256 `<64 hex>` `` — also `sha`, `hash`,
             `digest`, `sha256sum`, optionally prefixed `pinned`/`source`/`actual`/`record`/
             `expected`, optionally with a bare (unbackticked) path, and including the variant
             where the hash continues on the next line of the same paragraph. A backticked span
             counts as a path only if it looks like one (a slash-separated path or a known
             extension) and is never hex.
  `sumline` a `sha256sum`-style line `<64 hex>  <path>` inside a fenced block — a pasted
             read-back, e.g. the W30-C §1.1 `ssh … sha256sum` transcript.
  `anchor`  a ledger anchor line `<!-- LEDGER-LIVE program=<hex> prepare=<hex> -->`
             (the lean-kernel docs/34 convention) and `KEY=<hex>` pairs on `PINS`-style lines,
             provided the line also names the file that hash belongs to.

Every occurrence is checked on its own — a hash quoted in §1 and again in §8 is two claims, so
fixing one and forgetting the other is still caught (that is exactly how D1 survived one fix).

WHAT A CLAIM IS CHECKED AGAINST
-------------------------------
  1. `sha256(bytes)` of the file the path resolves to (file-system truth); and
  2. the repository's `SHA256SUMS` entry for that path where one is published (loom-optimized
     publishes one; lean-kernel and inkling do not, so only rule 1 applies there).

The index of hashable files is **tracked ∪ present on disk**, not tracked-only:
`inkling:reference/hrx-system/loom/src/…` is an untracked reference checkout whose six hashes
W25-C quoted correctly, and a work-tree artifact is normally quoted in a report before its
commit lands. `tools/make-manifest.sh` indexes tracked files only; using that set alone here
would report W25-C's six correct quotes as failures. A row whose path does not exist but whose
hash is found elsewhere on disk is reported separately (`MISSING-PATH`), not kept silent.

Statuses:
  `PASS`            the file hashes to the claim (and, where a manifest exists, agrees with it).
  `FAIL`            hash mismatch. The message names the hash the file really has and, whenever
                    the quoted hash belongs to some *other* file, that file too — which is how
                    the D1 "hash exists nowhere" class is told apart from the D3 "right hash,
                    wrong file" class. A local path that resolves to no file is a FAIL, not a
                    skip (the W22-B "documented deck pins do not resolve" class). A path whose
                    file and `SHA256SUMS` disagree is a FAIL and the message says so.
  `SKIP`            a remote or unknown-prefix path (`casper:…`, `venus:…`, `/opt/loom/…`) —
                    never a silent PASS: a CPU gate cannot read another host's bytes.
  `SKIP-NOT-A-FILE` a hash the document explicitly says is not a file hash ("text fingerprint").

RESOLUTION RULES (documented, because each one decides who is asked about a hash)
---------------------------------------------------------------------------------
  1. `path:line` / `path:12-20` — the suffix is stripped, the path is kept
     (`docs/DETERMINISM-BOUNDARY-20261217.md:181` cites the same document).
  2. `repo:relpath` (`loom-optimized:`/`lean-kernel:`/`inkling:`) → that repository's index.
  3. `host:relpath` for a host in `REMOTE_HOSTS`; an absolute path in `REMOTE_ABS`
     (`/opt/loom/…`, `/home/austinsr/…`); and any path inside a fenced block that runs
     `ssh <host> 'cd <dir> && sha256sum …'` — the W30-C §1.1 transcript, whose paths live on that
     host, so `program/llm.loom` there becomes `casper:/opt/loom/Inkling-2-Mini-fp8kv/…` →
     `SKIP`. `local:` (a prefix that is neither a known repo nor a known host) →
     `SKIP-UNKNOWN-ROOT`: the honest answer, never a guessed pass. W27-A's
     `local:/tmp/prod-deck.json` belongs to another machine's filesystem; the first version of
     this tool guessed it against the sibling checkout and disagreed with the document that
     quoted it (`w27a-packing-order/REPORT.md:304`).
  4. An absolute local path (`/home/user/projects/…`) is used directly.
  5. Otherwise (relative, no prefix): resolve against the **document's own directory first**, then
     the document's repository, then the other repositories alphabetically — exact path, then a
     `*/path` glob (manifest-listed or on disk), then the basename. The first hit answers; `--json`
     keeps every candidate so a guess can be audited. A document's own file is excluded from
     basename matching, so a report that lists its own hash cannot also claim it as a neighbour's.

MACHINE-SPECIFIC STRINGS (the deliberate cost of a content-addressed index)
---------------------------------------------------------------------------
Three tables name machines and roots rather than taking them from config: `REMOTE_HOSTS` (casper,
venus, strix-play, open-terminal, legion, balthasar, gpu-host, apu-host), `REMOTE_ABS` (remote
absolute prefixes) and `HOST_IPS` (`192.168.4.15` → casper, so an `ssh` transcript addressed by
IP is still recognised). A document naming a host missing from these tables yields a SKIP and the
fix is one line here. That is the price of saying "this file" globally; the alternative is not
checking.

EXCLUSIONS (exclusions.txt — an argument on paper, never a silent pass)
-----------------------------------------------------------------------
A document can be marked uncheckable **with a reason**, per document (`docs/X.md\treason`) or per
line (`docs/X.md:42\treason`), listed in `exclusions.txt` beside this script. Excluded claims are
still printed (as `EXCLUDED`) and still appear in `--json`, and a missing document fails before
any exclusion applies — so the only ways to make a claim disappear are to fix it or to argue for
it in a file that gets reviewed. `tools/verify.py` used to exclude a whole manifest for its own
missing hash (lint `doc-013`), which hid every other hash in that file; here an exclusion is per
document or per line, is printed on every run, and W31-B's own entries say why each one exists
(e.g. a report quoting hashes that later moved the same day).

USAGE
-----
    python3 check_doc_pins.py --selftest              # controls; exit 0 only if all pass
    python3 check_doc_pins.py --all                   # the corpus listed in corpus.txt
    python3 check_doc_pins.py --emit-corpus           # print the command that rebuilds it
    python3 check_doc_pins.py --doc PATH [--doc PATH] # ad hoc
    python3 check_doc_pins.py --all --quiet           # failures + summary only
    python3 check_doc_pins.py --all --json            # machine-readable

Exit: 0 = every checkable claim passed · 1 = a claim failed, or a corpus document is missing,
or the selftest failed · 2 = nothing was checked, so nothing was verified.

GATE WIRING
-----------
Not wired into `gate/check.sh` (loom-optimized's publication gate runs `tools/verify.py` and
`tools/lint_card.py`; the campaign script beside a campaign is the precedent lean-kernel set
with `scripts/deploy-ledger-check.py`). It is wired into lean-kernel's
`scripts/cpu-only-check.sh` — the gate that reads the documents this tool checks, and the runner
that records the result. See `RUNBOOK.md` beside this script.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

# --------------------------------------------------------------------------------------------
# configuration: repositories, remote prefixes, the path/hash vocabulary
# --------------------------------------------------------------------------------------------
THIS_FILE = os.path.realpath(__file__)
# The tool lives at <loom-optimized>/tools/c2/refbase-20261215/w31b-docpins/, so the repository
# root is four levels up. Derived rather than hardcoded, for the same reason lean-kernel
# resolves its siblings with `dirname`: a published tree must not embed a home directory.
LOOM_ROOT = os.path.abspath(os.path.join(os.path.dirname(THIS_FILE), *[os.pardir] * 4))

REPO_ENV = {"loom-optimized": "LOOM_OPTIMIZED_DIR",
            "lean-kernel": "LEAN_KERNEL_DIR",
            "inkling": "INKLING_DIR"}

# Host-qualified paths and known remote absolute prefixes: skipped and named, never passed.
REMOTE_HOSTS = ("casper", "venus", "strix-play", "open-terminal", "legion", "balthasar",
                "gpu-host", "apu-host")
REMOTE_ABS = ("/opt/loom/", "/opt/llama-cpp", "/home/austinsr/", "/srv/models/", "/var/log/",
              "/home/[user-home]/")

# Address → machine name, so `ssh austinsr@192.168.4.15` in a document is recognised as casper.
# Machine-specific like REMOTE_HOSTS is; the peers here are the fleet the campaign shares.
HOST_IPS = {"192.168.4.15": "casper", "192.168.6.115": "open-terminal"}

# Absolute prefixes that belong to a machine rather than to a checkout. `tools/make-manifest.sh`
# publishes only `local:` paths and `file://` URLs and its `is_relative_to` check silently drops
# an absolute path outside its root, so `SHA256SUMS` can never carry these entries and a document
# quoting one cannot be verified from here.
SYSTEM_ABS = ("/etc/", "/usr/", "/var/", "/opt/", "/srv/", "/sys/", "/proc/", "/dev/")

# Extensions that make a token a file rather than a branch name, a number or a shell word.
# `20261217` and `HEAD` must not become paths; that gate is what keeps the checker silent on
# tables and prose it does not understand.
EXTS = ("py|pyi|sh|bash|md|markdown|json|loom|c|h|hpp|cpp|cc|txt|rst|toml|lean|elf|hsaco|"
        "patch|jsonl|csv|log|yaml|yml|ndjson|def|cmake|mk|cfg|ini|service|conf|gz|npz|bin|"
        "ts|js|sql|ipynb|cff|ttf|safetensors|gguf|sig")
SLASHED = r"[A-Za-z0-9._+\-]+(?:/[A-Za-z0-9._+\-]+)+"
FILEEXT = r"[A-Za-z0-9._+\-]+\.(?:%s)" % EXTS
PATH_BODY = r"(?:%s|%s)" % (SLASHED, FILEEXT)

HEX64 = r"[0-9a-f]{64}"
SPAN_RE = re.compile(r"`([^`\n]+)`")
HEX64_RE = re.compile(r"\b(%s)\b" % HEX64)
HEXPFX_RE = re.compile(r"\A([0-9a-f]{12,63})(?:…|\.\.\.)\Z")
LINES_SUFFIX_RE = re.compile(r":\d+(?:[-–]\d+)?\Z")
HASH_HEADER_RE = re.compile(r"\b(?:sha256|sha256sum|sha|hash|digest)\b", re.I)
SEPARATOR_RE = re.compile(r"\A\|(?:\s*:?-{3,}:?\s*\|)+\Z")
NOT_A_FILE_RE = re.compile(r"not a file", re.I)
CONNECTOR = (r"(?:pinned\s+|source\s+|actual\s+|file\s+|record(?:'s)?\s+|expected\s+)?"
             r"(?:sha256sum|sha256|sha-256|sha|hash|digest)")
# `` `path` sha256 `hex` `` (connector optional) and `path sha256 hex` (connector required).
INLINE_BACKTICK_RE = re.compile(
    r"`(?P<p>[^`\n]+)`\s*(?:(?P<c>%s)\s*)?(?:`(?P<bb>%s)`|(?P<bn>\b%s\b))(?![0-9a-f])"
    % (CONNECTOR, HEX64, HEX64), re.I)
INLINE_BARE_RE = re.compile(
    r"(?<![\w./`-])(?P<p>%s)(?![\w./`-])\s*%s\s*[:=]?\s*(?:`(?P<bb>%s)`|(?P<bn>\b%s\b))"
    % (PATH_BODY, CONNECTOR, HEX64, HEX64), re.I)
ANCHOR_KV_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9_.\-]{0,40})[=:]\s*(`?)(%s)\2" % HEX64)
ANCHOR_LINE_RE = re.compile(r"LEDGER-[A-Z-]+|^\s*(?:>\s*)?\*\*(?:program|prepare|binary)\b",
                            re.I)


# --------------------------------------------------------------------------------------------
# repositories: file lists, SHA256SUMS, hash lookup
# --------------------------------------------------------------------------------------------
class Repo:
    """One repository: its file list, its `SHA256SUMS` when it publishes one, and hash lookups.

    An absent repository is tolerated — claims that need it resolve to nothing and are reported,
    which is how a partial (published) tree differs from a wrong answer: `--all` on a tree with
    no checkouts reports the paths it could not resolve instead of passing them.
    """

    PRUNE = {".git", ".lake", "__pycache__", ".pytest_cache", "node_modules", "out", "work"}

    def __init__(self, name: str, root: str, deep: bool = False) -> None:
        self.name = name
        self.root = os.path.normpath(root)
        self.exists = os.path.isdir(self.root)
        self.deep = bool(deep)
        self.files: list[str] = []
        self.by_name: dict[str, list[str]] = {}
        self.manifest: dict[str, str] = {}
        self._disk: dict[str, str | None] = {}
        self._scan: dict[str, str] | None = None
        if not self.exists:
            return
        for rel in self._listing():
            self.files.append(rel)
            self.by_name.setdefault(os.path.basename(rel), []).append(rel)
        sums = os.path.join(self.root, "SHA256SUMS")
        if os.path.isfile(sums):
            with open(sums, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    parts = line.rstrip("\n").split(None, 1)
                    if len(parts) == 2 and re.fullmatch(HEX64, parts[0]):
                        self.manifest[parts[1].lstrip("*").strip()] = parts[0]

    def _listing(self) -> list[str]:
        """Tracked files ∪ files present on disk (PRUNE applied) — the set this tool hashes.

        `tools/make-manifest.sh` lists tracked files only, and that set alone is not enough here:
        documents pin files that exist without being tracked. `inkling:reference/hrx-system/…` is
        an untracked reference checkout whose six hashes W25-C quoted correctly, and a work-tree
        artifact is often quoted in a report before its commit lands. Indexing tracked-only turns
        those correct quotes into false failures, so the index is the union (git for the tracked
        set, a walk for everything else) and hashing uses the same list.
        """
        found: set[str] = set()
        if os.path.isdir(os.path.join(self.root, ".git")):
            try:
                proc = subprocess.run(["git", "-C", self.root, "ls-files", "-z"],
                                      capture_output=True, text=True, timeout=120)
                if proc.returncode == 0:
                    found.update(p for p in proc.stdout.split("\0") if p)
            except Exception:
                pass
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if d not in self.PRUNE]
            for fn in filenames:
                found.add(os.path.relpath(os.path.join(dirpath, fn), self.root))
        return sorted(found)

    def disk_sha(self, rel: str) -> str | None:
        """sha256 of the bytes on disk, or None when the path is unreadable. Memoized."""
        if rel not in self._disk:
            try:
                with open(os.path.join(self.root, rel), "rb") as fh:
                    self._disk[rel] = hashlib.sha256(fh.read()).hexdigest()
            except OSError:
                self._disk[rel] = None
        return self._disk[rel]

    def disk_index(self) -> dict[str, str]:
        """Every file's hash. Built once, and only on request (`--deep-hash`): reading a whole
        checkout over NFS costs minutes, so a normal run asks for the files it was told about."""
        if self._scan is None:
            scan: dict[str, str] = {}
            for rel in self.files:
                sha = self.disk_sha(rel)
                if sha is not None:
                    scan[rel] = sha
            self._scan = scan
        return self._scan

    def sha_for(self, rel: str) -> tuple[str | None, str | None]:
        """(disk sha, manifest sha) for a path in this repository."""
        return self.disk_sha(rel), self.manifest.get(rel)

    def owners(self, sha: str, candidates: Iterable[str] = ()) -> list[str]:
        """Files in this repository that could carry `sha`, cheapest source first.

        1. `SHA256SUMS` answers for free and is the list that ships — a published hit needs no
           read at all;
        2. `--deep-hash` indexes the whole tree (one read per file, cached) — the only way to
           name a file that was renamed or deleted in a repository with no manifest;
        3. otherwise only the paths a document actually named (`candidates`) are hashed.

        Option 3 alone would miss "the file moved and nothing shares its name"; option 2 on every
        run would make the gate cost ten minutes. Hence the order, and the flag.
        """
        hits = sorted(rel for rel, h in self.manifest.items() if h == sha)
        if hits:
            return hits
        if self.deep:
            return sorted(rel for rel, h in self.disk_index().items() if h == sha)
        return sorted(rel for rel in candidates if self.disk_sha(rel) == sha)

    def known_sha(self, rel: str) -> str | None:
        """The best known hash for a path: the SHA256SUMS entry where one is published (no read
        needed), otherwise the bytes on disk. `disk_sha` stays the raw read — a check has to be
        able to tell the two apart, which is the 'the file changed under the manifest' failure."""
        if rel in self.manifest:
            return self.manifest[rel]
        return self.disk_sha(rel)

    def candidates(self, rel: str) -> list[tuple[str, str]]:
        """(repo, rel) pairs for a relative path: the exact path first, then any deeper path
        ending in it — the `…/file.c` elision and the bare-name case where a doc says only
        `packing.c`. Shallowest-first, so the literal reading wins. A path listed only in
        `SHA256SUMS` (deleted from the tree) still resolves, via the manifest."""
        out: list[tuple[str, str]] = []
        if rel in self.files:
            out.append((self.name, rel))
        elif rel.startswith("./"):
            return self.candidates(rel[2:])
        if "/" in rel:
            needle = "/" + rel
            out.extend((self.name, c)
                       for c in sorted(x for x in self.files
                                       if x.endswith(needle) and x != rel))
        elif rel in self.by_name:
            out.extend((self.name, c)
                       for c in sorted(x for x in self.by_name[rel] if x != rel))
        if rel not in self.files and self.manifest.get(rel) is not None:
            out.append((self.name, rel))
        return out


class Repos:
    """The repository map plus the path-resolution rules every document shares."""

    def __init__(self, roots: dict[str, str], deep: bool = False) -> None:
        self.repos: dict[str, Repo] = {name: Repo(name, root, deep)
                                       for name, root in sorted(roots.items())}
        self._by_root = sorted((r.root, r) for r in self.repos.values() if r.exists)
        self._plain: dict[str, str | None] = {}

    def sha_at(self, root_name: str, rel: str) -> str | None:
        """Hash of a resolved candidate. A repository answers for its own paths (manifest first,
        then bytes); `~` and `/` candidates — paths outside every checkout — are read directly."""
        if root_name in self.repos:
            return self.repos[root_name].known_sha(rel)
        return self.plain_sha(rel)

    def plain_sha(self, path: str) -> str | None:
        """Hash a file that belongs to no repository (`~/x`, `/etc/x`), or name it in that
        root's index when the bytes are gone but the name survives. Memoized per root."""
        root, rel = os.path.split(os.path.normpath(path))
        root = root or "/"
        if root not in self._plain:
            self._plain[root] = {}
            try:                                  # the manifest of the root itself, when it has one
                with open(os.path.join(root, "SHA256SUMS"), encoding="utf-8",
                          errors="replace") as fh:
                    for line in fh:
                        parts = line.rstrip("\n").split(None, 1)
                        if len(parts) == 2 and re.fullmatch(HEX64, parts[0]):
                            self._plain[root][parts[1].lstrip("*").strip()] = parts[0]
            except OSError:
                pass
        if rel in self._plain[root]:
            return self._plain[root][rel]
        try:
            with open(path, "rb") as fh:
                sha = hashlib.sha256(fh.read()).hexdigest()
        except OSError:
            return None
        self._plain[root][rel] = sha
        return sha

    def owner_of(self, path: str) -> Repo | None:
        """The repository a document lives in — its relative claims resolve against it first."""
        real = os.path.realpath(path)
        best: Repo | None = None
        for root, repo in self._by_root:
            if (real == root or real.startswith(root + os.sep)) and \
                    (best is None or len(root) > len(best.root)):
                best = repo
        return best

    def resolve(self, token: str, doc_path: str) -> tuple[str, list[tuple[str, str]], str]:
        """(status, candidates, reason) for a path token.
        status ∈ {ok, remote, unknown-root, unreachable, absent, unresolved}."""
        token = LINES_SUFFIX_RE.sub("", token.strip())
        if not token:
            return "unresolved", [], "empty path token"
        host = re.match(r"^(%s):" % "|".join(REMOTE_HOSTS), token, re.I)
        if host:
            return "remote", [], "%s: is another host, unreadable from this tree" % host.group(1)
        pref = re.match(r"^([A-Za-z][A-Za-z0-9._-]*):(.+)$", token)
        if pref and pref.group(1) not in self.repos:
            # `<word>:<path>` where word is neither a configured repository nor a known host —
            # `local:/tmp/prod-deck.json` in W27-A's report. Another machine's filesystem is not
            # this tree to answer for, and guessing it produced a wrong answer once already.
            return "unknown-root", [], "%s: is neither a configured repository nor a known host" \
                % pref.group(1)
        if pref:
            repo, rel = self.repos[pref.group(1)], pref.group(2)
            cands = repo.candidates(rel)
            if cands:
                return "ok", cands, "repo-qualified"
            return "unresolved", [], "%s:%s is in no index and has no SHA256SUMS entry" \
                % (pref.group(1), rel)
        if token.startswith("~"):
            expanded = os.path.expanduser(token)
            if os.path.isfile(expanded):
                return "ok", [("~", expanded)], "home-relative"
            return "unresolved", [], "%s is not a file under $HOME" % token
        if token.startswith("/"):
            if any(token.startswith(p) for p in REMOTE_ABS):
                return "remote", [], "%s is an absolute path on another host" % token
            if os.path.isfile(token):
                return "ok", [("/", token)], "absolute local path"
            # A relative path resolves against a repository, so its absence is the document's
            # defect. An absolute path names a filesystem: when this machine has no such file the
            # document quoted something it read elsewhere, and the only honest answer is that this
            # checkout cannot confirm it.
            if any(token.startswith(p) for p in SYSTEM_ABS):
                return "unreachable", [], \
                    "%s is a system path no repository publishes (see make-manifest.sh)" % token
            return "absent", [], "%s does not exist on this machine" % token
        doc_repo = self.owner_of(doc_path)
        # A path written in a document is first looked for **next to the document**: W25-C's
        # `sources/PINS.md` lists `control.loom` and `prepare.loom` for the files it sits beside,
        # and a repo-wide search answered with `tmp/from-tmp-20261210/armbcheck/control.loom` and
        # `dist/pkg/…/prepare.loom` — two different files, chosen by alphabetical luck. The
        # sibling is checked before anything else, and only when it exists.
        if doc_repo is not None and not token.startswith("./"):
            sib = os.path.relpath(os.path.join(os.path.dirname(doc_path), os.path.normpath(token)),
                                  doc_repo.root)
            if not sib.startswith("..") and (sib in doc_repo.files or
                                             doc_repo.known_sha(sib) is not None):
                return "ok", [(doc_repo.name, sib)], "resolved next to the document"
        if "/" not in token:
            # A bare name means "the file we are talking about here": the document's own
            # directory, then its repository — never a basename hunt across every checkout.
            # W30-C's `10-variant.conf` (a path in /etc/systemd on casper) matched inkling's
            # `tools/c2/moepad2-win-20261126/evidence/10-variant.conf` and produced a confident
            # wrong answer; `Repo.candidates` says why an exact hit always beats a basename.
            if doc_repo is None:
                return "unknown-root", [], \
                    "%s is a bare name outside any indexed repository" % token
            cands = doc_repo.candidates(token)
            if cands:
                return "ok", cands, "resolved by name inside %s" % doc_repo.name
            return "unresolved", [], "%s is not a file of %s (the document's own repository)" \
                % (token, doc_repo.name)
        order = ([doc_repo] if doc_repo else []) + \
                [r for r in sorted(self.repos.values(), key=lambda r: r.name)
                 if r is not doc_repo and r.exists]
        for repo in order:
            cands = repo.candidates(os.path.normpath(token))
            if cands:
                return "ok", cands, "resolved relative to %s" % repo.name
        return "unresolved", [], "%s resolves in no indexed repository" % token

    def owner_of_sha(self, sha: str, prefer: str = "",
                     candidates: Iterable[tuple[str, str]] = ()) -> tuple[str, str] | None:
        """(repo, path) whose hash is `sha`, preferring the repository the claim came from.

        The paths the claim itself named are consulted first — they are what the document could
        have meant — and then every repository, through its `SHA256SUMS` for free or through the
        `--deep-hash` index. This is the function that separates D1 ("the hash exists nowhere")
        from D3 ("right hash, wrong file"), so it never answers without hashing bytes or reading
        a manifest line: a guess about a name is not evidence about content.
        """
        by_root: dict[str, list[str]] = {}
        for name, rel in candidates:
            by_root.setdefault(name, []).append(rel)
        order = sorted(by_root, key=lambda n: (n != prefer, n)) + \
                sorted(n for n in self.repos if n != prefer and n not in by_root)
        for name in order:
            hits = self.repos[name].owners(sha, by_root.get(name, ())) \
                if name in self.repos else \
                [rel for rel in by_root[name] if self.sha_at(name, rel) == sha]
            if hits:
                return name, hits[0]
        return None


def default_roots() -> dict[str, str]:
    """Repository roots: env overrides, else this file's own loom-optimized root and siblings."""
    parent = os.path.dirname(LOOM_ROOT)
    roots: dict[str, str] = {}
    for name, env in REPO_ENV.items():
        override = os.environ.get(env)
        if override:
            roots[name] = override
        elif name == "loom-optimized":
            roots[name] = LOOM_ROOT
        elif os.path.isdir(os.path.join(parent, name)):
            roots[name] = os.path.join(parent, name)
    return roots


# --------------------------------------------------------------------------------------------
# claims
# --------------------------------------------------------------------------------------------
class Claim:
    """One (path, sha) assertion at one location in one document."""

    __slots__ = ("doc", "line", "form", "sha", "exact", "path", "also")

    def __init__(self, doc: str, line: int, form: str, sha: str, exact: bool,
                 path: str, also: tuple[str, ...] = ()) -> None:
        self.doc = doc          # file the claim was found in
        self.line = line        # 1-based line of the claim
        self.form = form        # table | inline | sumline | anchor
        self.sha = sha          # claimed hash (64-hex, or a prefix when exact is False)
        self.exact = exact      # False → the document wrote `prefix…`; matched by prefix only
        self.path = path        # the path the document names as the owner of that hash
        self.also = also        # other paths the same row names (D3 cross-check)

    def key(self) -> tuple:
        return (self.doc, self.line, self.form, self.sha, self.path)


def path_like(span: str) -> str | None:
    """The path a token denotes, or None when the token is not path-like.

    Being path-like is deliberately narrow: a slash-separated path, a name with a known
    extension, or a `repo:`-qualified remainder. Hex literals never become paths — that single
    rule is what stops salts and short-sha columns from being read as claims.
    """
    span = span.strip()
    if not span:
        return None
    if re.fullmatch(r"[0-9a-f]{7,64}(…|\.\.\.)?", span):
        return None                      # a hash (full or truncated), not a path
    stripped = LINES_SUFFIX_RE.sub("", span)          # drop `:123` / `:12-40` line refs
    if re.fullmatch(PATH_BODY, stripped):
        return stripped
    m = re.match(r"^([A-Za-z][A-Za-z0-9._-]*):(.+)$", stripped)
    if m and re.fullmatch(PATH_BODY, m.group(2)):
        return stripped
    return None


def cell_hashes(cell: str) -> list[tuple[str, bool]]:
    """Hashes quoted in a table cell, in order: backticked 64-hex and backticked `prefix…`,
    then bare 64-hex. Nothing else in a hash column is a claim."""
    out: list[tuple[str, bool]] = []
    for span in SPAN_RE.findall(cell):
        s = span.strip()
        if re.fullmatch(HEX64, s):
            out.append((s, True))
        else:
            m = HEXPFX_RE.match(s)
            if m:
                out.append((m.group(1), False))
    for m in re.finditer(r"\b(%s)\b" % HEX64, re.sub(r"`[^`]*`", " ", cell)):
        if m.group(1) not in [h for h, _ in out]:
            out.append((m.group(1), True))
    return out


def cell_paths(cell: str) -> list[str]:
    """Path tokens in a cell, ordered by position: backticked spans first-hand, then bare
    path-looking text with the backticked spans blanked out."""
    found: list[tuple[int, str]] = []
    for m in SPAN_RE.finditer(cell):
        p = path_like(m.group(1))
        if p:
            found.append((m.start(), p))
    bare = SPAN_RE.sub(lambda m: " " * (m.end() - m.start()), cell)
    for m in re.finditer(PATH_BODY, bare):
        p = path_like(m.group(0))
        if p:
            found.append((m.start(), p))
    return list(dict.fromkeys(p for _, p in sorted(found)))


def inline_claims(joined: str, offsets: list[int], first_line: int) -> list[Claim]:
    """`inline` claims from a paragraph, mapping character offsets back to line numbers. The
    paragraph is scanned as one string so `path` sha256\\n`<hex>` — a hash on the next line of
    the same paragraph, which several campaign documents use — is a claim and not a stray."""
    out: list[Claim] = []
    for regex in (INLINE_BACKTICK_RE, INLINE_BARE_RE):
        for m in regex.finditer(joined):
            p = path_like(m.group("p"))
            if not p:
                continue
            sha = m.group("bb") or m.group("bn")
            line = first_line
            for idx, off in enumerate(offsets):
                if off <= m.start():
                    line = first_line + idx
                else:
                    break
            out.append(Claim("", line, "inline", sha, True, p))
    return out


def anchor_claims(line: str) -> list[tuple[str, str]]:
    """(path, sha) pairs an anchor line asserts: `KEY=<hex>` plus the path that key names.
    Anchors that carry no path yield no claim — a hash with no named file cannot be verified."""
    out: list[tuple[str, str]] = []
    for key, _tick, sha in ANCHOR_KV_RE.findall(line):
        m = re.search(r"\b%s[=:](\S+)" % re.escape(key), line, re.I)
        p = path_like(m.group(1).strip("`")) if m else None
        if p:
            out.append((p, sha))
    return out


REMOTE_PREFIX = "remote:"      # a path on a host that is not one of REMOTE_HOSTS and not local
SSH_RE = re.compile(r"\bssh\b(.*)")
USER_AT_RE = re.compile(r"[\w.+-]+@([\w.-]+)")


def ssh_host(line: str) -> str:
    """The host an `ssh …` command line names, ignoring its options (`-o BatchMode=yes`).

    `user@host` wins; otherwise the first token that is not an option and not an option value
    (`BatchMode=yes`) is the host. A line like `ssh -p 22 box` is beyond the parser and yields no
    host, which is the safe direction: the block's paths then resolve against the document.
    """
    m = SSH_RE.search(line)
    if not m:
        return ""
    rest = m.group(1)
    at = USER_AT_RE.search(rest)
    if at:
        return at.group(1).rstrip("'\"`")
    for tok in rest.split():
        if not tok.startswith("-") and "=" not in tok and not tok.startswith("'"):
            return tok.rstrip("'\"`")
    return ""


def fenced_origin(body: list[tuple[int, str]]) -> str:
    """What the paths inside a fenced block are relative to, when the block says so.

    ```
    $ ssh -o BatchMode=yes austinsr@casper 'cd /srv/models && sha256sum a.json'
    ```

    The paths in such a block are paths **on casper**, not paths next to the document. Returning
    `casper:/srv/models` turns its `sha256sum` lines into remote claims (SKIP) — the honest
    answer. The alternative is what the first version of this tool did: a fuzzy search found some
    unrelated local file with the same basename and reported a wrong PASS. A block with no ssh
    command returns "" and its paths resolve against the document as usual.
    """
    text = "\n".join(line for _lineno, line in body)
    target = next((h for line in text.splitlines() if line.strip().startswith("$")
                   for h in [ssh_host(line)] if h), "") or ssh_host(text)
    if not target or target in ("localhost", "127.0.0.1"):
        # The W30-C §1.2 block runs `$ sha256sum /etc/systemd/system/…/*.conf` and then lists the
        # hashes of bare filenames. With no `cd` in the block the directory lives on the command
        # line, and joining it with the filename recovers the path the rows name instead of
        # matching some other repository's file of the same basename.
        cmd_dir = re.match(r"\s*(?:\$[ \t]*)?(?:sha256sum|sha1sum|md5sum)[ \t]+(/[^\s'\"`;)]+)/\S",
                           next((ln for ln in text.splitlines()
                                 if re.match(r"^\s*(?:\$[ \t]*)?(sha256sum|sha1sum|md5sum)\b", ln)), ""))
        return cmd_dir.group(1) if cmd_dir else ""
    # `192.168.4.15` is casper; an unmapped host keeps the `remote:` marker so its claims are
    # still skipped rather than guessed at locally.
    host = HOST_IPS.get(target, target) if re.search(r"[.:]", target) else target
    cwd = re.search(r"\bcd\s+(/[^\s'\"`;)]+)", text)
    if host in REMOTE_HOSTS:
        return "%s:%s" % (host, cwd.group(1) if cwd else "")
    return "%s%s" % (REMOTE_PREFIX, host)


def qualify(path: str, origin: str) -> str:
    """Apply a fenced block's origin to a path token (`a.json` → `casper:/srv/models/a.json`)."""
    if not origin:
        return path
    if re.match(r"^(%s):" % "|".join(REMOTE_HOSTS), path, re.I) or path.startswith(REMOTE_PREFIX):
        return path                       # already host-qualified
    if ":" not in origin:                 # a local absolute directory taken from the command line
        return path if path.startswith("/") else os.path.join(origin, path)
    prefix, _, base = origin.partition(":")
    joined = "%s:%s" % (prefix, os.path.join(base, path)) if base else origin
    return joined if base else "%s%s/%s" % (REMOTE_PREFIX, prefix.rstrip(":"), path)


def parse_table(lines: list[str], i: int) -> tuple[list[Claim], int] | None:
    """Parse the markdown table starting at `i`. Returns None unless it is a table with a
    declared hash column (in which case the caller falls through to the paragraph branch)."""
    header = [c.strip() for c in lines[i].strip().strip("|").split("|")]
    if len(header) < 2 or not SEPARATOR_RE.match(lines[i + 1].strip()):
        return None
    sep = [c.strip() for c in lines[i + 1].strip().strip("|").split("|")]
    if len(sep) != len(header) or not any(HASH_HEADER_RE.search(c) for c in header):
        return None
    hash_cols = {k for k, c in enumerate(header) if HASH_HEADER_RE.search(c)}
    claims: list[Claim] = []
    j = i + 2
    while j < len(lines) and lines[j].lstrip().startswith("|"):
        cells = [c.strip() for c in lines[j].strip().strip("|").split("|")]
        if len(cells) != len(header):
            break
        prose = " ".join(c for k, c in enumerate(cells) if k not in hash_cols)
        for k in sorted(hash_cols):
            hashes = cell_hashes(cells[k])
            if not hashes:
                continue
            # Pair a hash column with the column before it **positionally**: W27-A writes
            # `| `sources/abi_v1.h` / `sources/abi_v1.c` | `0264936a…` / `ea5306fa…` |` — two
            # paths, two hashes — and only position gets both right. When the counts differ the
            # first path is the subject and the rest become `also`, so a hash that belongs to one
            # of them is named rather than guessed at.
            prev = cell_paths(cells[k - 1]) if k >= 1 else []
            after = [p for m in range(k + 1, len(cells)) for p in cell_paths(cells[m])]
            for idx, (sha, exact) in enumerate(hashes):
                if NOT_A_FILE_RE.search(prose):
                    claims.append(Claim("", j + 1, "table", sha, exact, "not-a-file"))
                    continue
                primary = prev[idx] if idx < len(prev) else \
                    (prev[0] if prev else (after[0] if after else None))
                if primary is None:
                    continue
                also = tuple(dict.fromkeys(p for p in prev + after if p != primary))
                claims.append(Claim("", j + 1, "table", sha, exact, primary, also))
        j += 1
    return claims, j


def extract_claims(text: str, doc: str) -> tuple[list[Claim], int]:
    """Every claim a document makes, plus the count of 64-hex tokens it never pairs with a path
    (reported, never guessed at)."""
    lines = text.splitlines()
    claims: list[Claim] = []
    seen: set[tuple] = set()

    def add(claim: Claim) -> None:
        if claim.key() in seen:
            return
        seen.add(claim.key())
        claims.append(claim)

    i, n = 0, len(lines)
    while i < n:
        stripped = lines[i].strip()

        # --- fenced block: `sumline` + `anchor` claims, then skip the whole block -----------
        if stripped.startswith("```"):
            j, body = i + 1, []
            while j < n and not lines[j].strip().startswith("```"):
                body.append((j, lines[j]))
                j += 1
            origin = fenced_origin(body)
            for lineno, line in body:
                m = re.match(r"\s*(%s)\s+(\S+)" % HEX64, line)
                if m and path_like(m.group(2)):
                    add(Claim(doc, lineno + 1, "sumline", m.group(1), True,
                              qualify(m.group(2), origin)))
                    continue
                for p, sha in anchor_claims(line):
                    add(Claim(doc, lineno + 1, "anchor", sha, True, qualify(p, origin)))
            i = (j + 1) if j < n else n
            continue

        # --- markdown table with a declared hash column: `table` claims ----------------------
        if stripped.startswith("|"):
            parsed = parse_table(lines, i)
            if parsed is not None:
                table_claims, end = parsed
                for claim in table_claims:
                    add(Claim(doc, claim.line, "table", claim.sha, claim.exact,
                              claim.path, claim.also))
                i = end
                continue

        # --- paragraph (run of non-blank lines): `inline` + `anchor` claims ------------------
        j, para = i, []
        while j < n and lines[j].strip() and not lines[j].strip().startswith("```"):
            if lines[j].strip().startswith("|") and j + 1 < n and \
                    SEPARATOR_RE.match(lines[j + 1].strip()):
                break                      # a table begins here; handle it on the next round
            para.append(lines[j])
            j += 1
        if not para:
            i += 1
            continue
        offsets, pos = [], 0
        for line in para:
            offsets.append(pos)
            pos += len(line) + 1
        for claim in inline_claims("\n".join(para), offsets, i + 1):
            add(Claim(doc, claim.line, "inline", claim.sha, True, claim.path))
        for k, line in enumerate(para):
            if ANCHOR_LINE_RE.search(line):
                for p, sha in anchor_claims(line):
                    add(Claim(doc, i + k + 1, "anchor", sha, True, p))
        i = j if j > i else i + 1

    claimed = {c.sha for c in claims if c.exact}
    stray = sum(1 for h in set(HEX64_RE.findall(text)) if h not in claimed)
    return claims, stray


# --------------------------------------------------------------------------------------------
# verification
# --------------------------------------------------------------------------------------------
PASS = "PASS"
FAIL = "FAIL"
SKIP = "SKIP"                            # a path on another host, or a path not on this machine
SKIP_NOT_A_FILE = "SKIP-NOT-A-FILE"      # the document says the hash is not a file hash
SKIP_UNKNOWN_ROOT = "SKIP-UNKNOWN-ROOT"  # `local:`/other prefix — not this tree to answer for
SKIP_UNREACHABLE = "SKIP-UNREACHABLE"    # `/etc`, `/usr`: a system path no manifest can publish
MISSING_PATH = "MISSING-PATH"            # no such file, but the hash exists elsewhere on disk
ALL_STATUSES = (PASS, FAIL, MISSING_PATH, SKIP, SKIP_NOT_A_FILE, SKIP_UNKNOWN_ROOT,
                SKIP_UNREACHABLE)


class Result:
    __slots__ = ("claim", "status", "detail")

    def __init__(self, claim: Claim, status: str, detail: str) -> None:
        self.claim = claim
        self.status = status
        self.detail = detail

    def to_dict(self) -> dict:
        return {"doc": self.claim.doc, "line": self.claim.line, "form": self.claim.form,
                "path": self.claim.path, "sha": self.claim.sha, "exact": self.claim.exact,
                "status": self.status, "detail": self.detail}


def short(sha: str | None) -> str:
    return (sha[:12] + "…") if sha else "—"


def matches(claim: Claim, sha: str | None) -> bool:
    if sha is None:
        return False
    return sha == claim.sha if claim.exact else sha.startswith(claim.sha)


def check_claim(claim: Claim, repos: Repos) -> Result:
    """Verify one claim against the file bytes and, where published, the repository manifest."""
    if claim.path == "not-a-file":
        return Result(claim, SKIP_NOT_A_FILE,
                      "the document says this hash is not a file hash (a text fingerprint)")
    if claim.path.startswith(REMOTE_PREFIX):
        return Result(claim, SKIP,
                      "%s — a path on a host with no local checkout, so unverifiable from here"
                      % claim.path)
    status, cands, reason = repos.resolve(claim.path, claim.doc)
    if status == "remote":
        return Result(claim, SKIP, "%s — %s" % (claim.path, reason))
    if status == "unknown-root":
        return Result(claim, SKIP_UNKNOWN_ROOT, "%s — %s" % (claim.path, reason))
    if status in ("unreachable", "absent"):
        # An absolute path outside every repository: a system path (`/etc`, `/usr`) or a path this
        # machine simply does not have. Neither is a document defect — see `Repos.resolve`.
        return Result(claim, SKIP_UNREACHABLE if status == "unreachable" else SKIP,
                      "%s — %s" % (claim.path, reason))
    # A location that names several paths for one hash (`| live deck `x.json` (byte-copy
    # `w18b-….json`) | `7581042b…` |`) is satisfied when ANY path it names carries the hash:
    # picking the primary among them is the parser's decision, not the document's assertion, so a
    # correct row must not read as a failure because the parser chose the other name.
    if claim.exact:
        alt = list(cands[1:])
        for p in claim.also:
            st, cs, _r = repos.resolve(p, claim.doc)
            if st == "ok":
                alt.extend(cs)
        hit = next(((rn, rel) for rn, rel in alt if matches(claim, repos.sha_at(rn, rel))), None)
        if hit:
            return Result(claim, PASS,
                          "%s [%s] == %s (this location names several paths; the hash is this "
                          "file's)" % (hit[1], hit[0], short(claim.sha)))

    if status == "unresolved":
        # The W22-B class: a documented pin that resolves to no file is a defect, not a skip. If
        # the hash still belongs to some file on disk the document's path is what moved (a rename
        # or a delete), which the message says instead of silently dropping the row.
        owner = repos.owner_of_sha(claim.sha, "") if claim.exact else None
        if owner:
            return Result(claim, MISSING_PATH,
                          "%s — no such file, but %s is the hash of %s:%s "
                          "(the file moved or was renamed since the document quoted it)"
                          % (claim.path, short(claim.sha), owner[0], owner[1]))
        return Result(claim, FAIL, "%s — %s" % (claim.path, reason))

    repo_name, rel = cands[0]
    repo = repos.repos[repo_name]
    disk, man = repo.sha_for(rel)

    if matches(claim, disk):
        if man is not None and not matches(claim, man):
            return Result(claim, FAIL,
                          "%s [%s]: the file matches %s but SHA256SUMS says %s "
                          "(a pinned file changed without regenerating the manifest)"
                          % (rel, repo_name, short(claim.sha), short(man)))
        return Result(claim, PASS,
                      "%s [%s] == %s (%s)"
                      % (rel, repo_name, short(claim.sha),
                         "file bytes and SHA256SUMS agree" if man is not None else "file bytes"))

    # The file disagrees. Say everything known about the quoted hash — the difference between
    # D1 and D3 is exactly whether the hash exists somewhere else or nowhere at all.
    if man is not None and matches(claim, man):
        return Result(claim, FAIL,
                      "%s [%s]: SHA256SUMS says %s but the working bytes hash to %s "
                      "(a pinned file changed without regenerating the manifest)"
                      % (rel, repo_name, short(claim.sha), short(disk)))

    where = ""
    named = [(repo_name, other) for other in claim.also
             if matches(claim, repos.sha_at(repo_name, other))]
    if not named:
        named = [(rn, other) for rn, other in cands[1:]
                 if matches(claim, repos.sha_at(rn, other))]
    if named:
        where = " — the quoted hash is the hash of %s:%s (wrong-file pairing)" % named[0]
    elif claim.exact:
        owner = repos.owner_of_sha(claim.sha, repo_name, list(cands))
        if owner:
            where = " — the quoted hash is the hash of %s:%s (wrong-file pairing)" % owner
        else:
            where = " — the quoted hash matches no file or manifest entry in %s" % repo_name
    return Result(claim, FAIL, "%s [%s]: claimed %s, file %s%s"
                  % (rel, repo_name, short(claim.sha), short(disk), where))


def check_document(path: str, repos: Repos) -> list[Result]:
    """Every claim in one document, verified."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    claims, _stray = extract_claims(text, path)
    return [check_claim(c, repos) for c in claims]


# --------------------------------------------------------------------------------------------
# selftest — a fixture repository, planted contradictions, one control per code path
# --------------------------------------------------------------------------------------------
FIXTURES = {"a.json": '{"result":"pass","seed":1}\n',
            "b.json": '{"result":"pass","seed":2}\n',
            "nested/c.md": "# c\n",
            "stale.txt": "committed once, edited later\n"}

# The fixture publishes a deliberately wrong manifest entry for stale.txt: the case where a pinned
# file changed and SHA256SUMS was not regenerated (loom-optimized's lint `doc-013`).
MANIFEST_OVERRIDES = {"stale.txt": "0" * 64}


def build_fixture(root: str) -> tuple[str, dict[str, str]]:
    """Write a tiny repository (a.json, b.json, nested/c.md, stale.txt) plus its SHA256SUMS, and a
    document that exercises every extraction form. Returns (doc path, {rel: sha256})."""
    for rel, body in FIXTURES.items():
        os.makedirs(os.path.dirname(os.path.join(root, rel)) or root, exist_ok=True)
        with open(os.path.join(root, rel), "w", encoding="utf-8") as fh:
            fh.write(body)
    shas = {rel: hashlib.sha256(body.encode()).hexdigest() for rel, body in FIXTURES.items()}
    with open(os.path.join(root, "SHA256SUMS"), "w", encoding="utf-8") as fh:
        for rel in sorted(FIXTURES):
            fh.write("%s  %s\n" % (MANIFEST_OVERRIDES.get(rel, shas[rel]), rel))

    a, b, c = shas["a.json"], shas["b.json"], shas["nested/c.md"]
    s = shas["stale.txt"]
    d1 = ("f" + a[1:]) if a[0] != "f" else ("e" + a[1:])    # a hash that exists nowhere
    doc = f"""# check-doc-pins selftest fixture document

| artifact | sha256 |
|---|---|
| `a.json` | `{a}` |
| `b.json` | `{a}` |
| `nested/missing.md` | `{c}` |
| `a.json` | `{d1}` |
| `nested/c.md` | `{c[:16]}…` |
| `stale.txt` | `{s}` |
| control fingerprint (not a file; the sha sessions share) | `{a}` |

| salt | prompt bytes |
|---|---|
| `2c219e52812f` | 225,133 |

Prose: the record `a.json` sha256
`{a}` was re-read, and the sibling `b.json` sha256 `{b}` agrees with the table.
Nothing else here — `2c219e52812f`, 200,058 columns, `HEAD`, `{a[:24]}…` — is a claim.

```
$ ssh -o BatchMode=yes austinsr@casper 'cd /srv/models && \\
{a}  a.json
```

The runner recorded `2c219e52812f` on `HEAD`, 200,058 columns.
"""
    doc_path = os.path.join(root, "DOC.md")
    with open(doc_path, "w", encoding="utf-8") as fh:
        fh.write(doc)
    return doc_path, shas


# (description, line, form, path, expected status, expected detail substring)
FIXTURE_EXPECTATIONS: tuple[tuple[str, int, str, str, str, str], ...] = (
    ("exact match on a table row (file+SHA256SUMS)", 5, "table", "a.json",
     PASS, "file bytes and SHA256SUMS agree"),
    ("D3 wrong-file pairing (b.json row, a.json hash)", 6, "table", "b.json",
     FAIL, "the quoted hash is the hash of repo:a.json"),
    ("path that moved but whose hash survives (W22-B class)", 7, "table", "nested/missing.md",
     MISSING_PATH, "no such file, but"),
    ("D1 hash that exists nowhere", 8, "table", "a.json",
     FAIL, "matches no file or manifest entry"),
    ("truncated `prefix…` pin matched by prefix", 9, "table", "nested/c.md",
     PASS, "SHA256SUMS agree"),
    ("file changed without regenerating SHA256SUMS (lint doc-013)", 10, "table", "stale.txt",
     FAIL, "SHA256SUMS says"),
    ("document says the hash is not a file hash", 11, "table", "not-a-file",
     SKIP_NOT_A_FILE, "not a file hash"),
    ("prose pairing across a line break", 17, "inline", "a.json", PASS, "file bytes"),
    ("prose pairing on one line", 18, "inline", "b.json", PASS, "file bytes"),
    ("path inside an ssh read-back block is remote, not guessed locally", 23, "sumline",
     "casper:/srv/models/a.json", SKIP, "another host"),
)


def run_selftest() -> tuple[bool, list[str]]:
    """Assert the exact results the fixture must produce, including the wording of the failure
    diagnoses. The tool is checked against itself: a check that cannot fail is not a check."""
    ok = True
    out: list[str] = []
    with tempfile.TemporaryDirectory(prefix="check-doc-pins.") as tmp:
        root = os.path.join(tmp, "repo")
        os.makedirs(root)
        doc, _shas = build_fixture(root)
        results = {(r.claim.line, r.claim.form, r.claim.path): r
                   for r in check_document(doc, Repos({"repo": root}))}

        for desc, line, form, path, status, detail in FIXTURE_EXPECTATIONS:
            r = results.get((line, form, path))
            if r is None:
                ok = False
                out.append("FAIL   %-50s no claim at line %d/%s/%s (%d claims parsed)"
                           % (desc, line, form, path, len(results)))
            elif r.status != status or detail not in r.detail:
                ok = False
                out.append("FAIL   %-50s expected %s %r, got %s %r"
                           % (desc, status, detail, r.status, r.detail))
            else:
                out.append("PASS   %-50s %s — %s" % (desc, status, r.detail))

        # Negative control: the `| salt | prompt bytes |` table and the non-path backticked
        # tokens must contribute ZERO claims — nothing is invented from a 12-hex salt or `HEAD`.
        counts: dict[str, int] = {f: 0 for f in ("table", "inline", "sumline", "anchor")}
        for r in results.values():
            counts[r.claim.form] += 1
        want = {"table": 7, "inline": 2, "sumline": 1, "anchor": 0}
        good = counts == want
        ok = ok and good
        out.append("%s   claim counts %s (want %s) — nothing invented from salts/shapes"
                   % ("PASS" if good else "FAIL", json.dumps(counts, sort_keys=True),
                      json.dumps(want, sort_keys=True)))

        # Negative control: delete the bytes (fresh Repos, no cache). Every claim that was
        # checkable before must still be reported, and none of them may still read PASS — a
        # checker that silently stopped reading files would keep reporting them green.
        before = [r for r in results.values() if r.status in (PASS, FAIL, MISSING_PATH)]
        for rel in FIXTURES:
            os.remove(os.path.join(root, rel))
        after = [r for r in check_document(doc, Repos({"repo": root}))
                 if r.status in (PASS, FAIL, MISSING_PATH)]
        good = bool(before) and len(after) == len(before) and \
            all(r.status in (FAIL, MISSING_PATH) for r in after) and \
            not any(r.status == PASS for r in after)
        out.append("%s   deleting the files turns all %d file-backed claims FAIL"
                   % ("PASS" if good else "FAIL", len(after)))
        ok = ok and good

        # Negative control: the same document alone in an empty repository (no files, no
        # manifest) must not produce a single PASS — an unreadable tree is never a green gate.
        empty = os.path.join(tmp, "empty")
        os.makedirs(empty)
        with open(os.path.join(empty, "DOC.md"), "w", encoding="utf-8") as fh:
            fh.write(open(doc, encoding="utf-8").read())
        res = check_document(os.path.join(empty, "DOC.md"), Repos({"repo": empty}))
        good = bool(res) and not any(r.status == PASS for r in res)
        out.append("%s   empty tree: %d claims, %d PASS (an unreadable tree is never green)"
                   % ("PASS" if good else "FAIL", len(res),
                      sum(1 for r in res if r.status == PASS)))
        ok = ok and good
    return ok, out


# --------------------------------------------------------------------------------------------
# driver
# --------------------------------------------------------------------------------------------
def load_corpus(repos: "Repos") -> list[str]:
    """Documents to check: `corpus.txt` beside this script, one path per line. A line may be
    relative (resolved against the loom-optimized root), absolute, or repo-qualified
    (`lean-kernel:docs/34-DEPLOYMENT-LEDGER.md`) — the last form is how another repository's
    documents join this corpus without baking a machine-specific absolute path into the file. A
    line starting with `@` records the command that produced the list and is skipped. `--all`
    refuses to be empty rather than reporting a vacuous pass."""
    path = os.path.join(os.path.dirname(THIS_FILE), "corpus.txt")
    if not os.path.isfile(path):
        return []
    roots = {name: repo.root for name, repo in repos.repos.items()}
    out = []
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or line.startswith("@"):
                continue
            m = re.match(r"^([A-Za-z][A-Za-z0-9._-]*):(.+)$", line)
            if m and m.group(1) in roots:
                out.append(os.path.join(roots[m.group(1)], m.group(2)))
            else:
                out.append(line if os.path.isabs(line) else os.path.join(LOOM_ROOT, line))
    return out


def corpus_command(repos: "Repos") -> str:
    """The command that produced corpus.txt, recorded in the file as a `#@` line. `--emit-corpus`
    prints it, so a corpus is reproducible instead of a pile of paths nobody can re-derive."""
    path = os.path.join(os.path.dirname(THIS_FILE), "corpus.txt")
    if not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("#@"):
                return line[2:].strip()
    return ""


def load_exclusions(repos: "Repos") -> dict[tuple[str, int | None], str]:
    """`exclusions.txt` beside this script: claims deliberately not checked, each with a reason.

    Entries are `path` (the whole document) or `path:line`, the subject separated from its reason
    by a tab; subjects use the same forms as corpus.txt (relative, absolute, `repo:`-qualified).
    Exclusions never turn a run green by stealth — every one is printed and included in `--json`,
    so removing one is a visible diff — and a document that is listed but absent still fails,
    because that is the W22-B class of defect rather than a formatting choice.
    """
    path = os.path.join(os.path.dirname(THIS_FILE), "exclusions.txt")
    out: dict[tuple[str, int | None], str] = {}
    if not os.path.isfile(path):
        return out
    roots = {name: repo.root for name, repo in repos.repos.items()}
    with open(path, encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            entry = raw.strip()
            if not entry or entry.startswith("#"):
                continue
            subject, _, reason = entry.partition("\t")
            subject, line = subject.strip(), None
            m = re.match(r"^(.*?):(\d{1,6})$", subject)
            if m:
                subject, line = m.group(1), int(m.group(2))
            m = re.match(r"^([A-Za-z][A-Za-z0-9._-]*):(.+)$", subject)
            if m and m.group(1) in roots:
                doc = os.path.join(roots[m.group(1)], m.group(2))
            else:
                doc = subject if os.path.isabs(subject) else os.path.join(LOOM_ROOT, subject)
            out[(doc, line)] = (reason or "(no reason given)").strip()
    return out


def display_path(path: str) -> str:
    """Path as printed: relative to the loom-optimized root when it is inside it."""
    try:
        rel = os.path.relpath(path, LOOM_ROOT)
        return rel if not rel.startswith("..") else path
    except ValueError:
        return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="check_doc_pins.py",
        description="Verify the sha256 tables in documents against the tree and SHA256SUMS. "
                    "The formats it reads and the statuses it emits are documented in this "
                    "script's module docstring.")
    ap.add_argument("--doc", action="append", default=[],
                    help="document to check (repeatable); relative paths resolve against the "
                         "loom-optimized repository root")
    ap.add_argument("--all", action="store_true",
                    help="check every document listed in corpus.txt beside this script")
    ap.add_argument("--selftest", action="store_true",
                    help="run the built-in controls and exit: a fixture repository, planted "
                         "contradictions and one negative control per code path")
    ap.add_argument("--quiet", action="store_true",
                    help="print FAIL lines and the summary only")
    ap.add_argument("--json", action="store_true", help="emit results as JSON")
    ap.add_argument("--max-lines", type=int, default=80,
                    help="cap on printed PASS/SKIP lines in text mode (default 80); every "
                         "FAIL is printed regardless")
    ap.add_argument("--deep-hash", action="store_true",
                    help="hash every file in each repository to answer \"whose hash is this\" when "
                         "SHA256SUMS has no entry (minutes over NFS; off by default)")
    ap.add_argument("--emit-corpus", action="store_true",
                    help="print the command that rebuilds corpus.txt, then exit")
    args = ap.parse_args(argv)
    repos = Repos(default_roots(), deep=args.deep_hash)

    if args.emit_corpus:
        cmd = corpus_command(repos)
        print(cmd or "check-doc-pins: corpus.txt has no `#@` command line")
        return 0 if cmd else 2

    if args.selftest:
        ok, lines = run_selftest()
        for line in lines:
            print(line)
        print("SELFTEST %s" % ("PASS" if ok else "FAIL"))
        return 0 if ok else 1

    docs = [os.path.normpath(d if os.path.isabs(d) else os.path.join(LOOM_ROOT, d))
            for d in args.doc]
    if args.all:
        docs += load_corpus(repos)
    if not docs:
        print("check-doc-pins: nothing to check — pass --doc PATH, or --all with a populated "
              "corpus.txt (nothing verified)", file=sys.stderr)
        return 2

    results: list[Result] = []
    missing: list[str] = []
    seen: set[str] = set()
    exclusions = load_exclusions(repos)
    excluded: list[tuple[str, int | None, str]] = []
    for doc in docs:
        if doc in seen:
            continue
        seen.add(doc)
        if not os.path.isfile(doc):
            missing.append(doc)
            continue
        doc_claims = check_document(doc, repos)
        for r in doc_claims:
            reason = (exclusions.get((doc, r.claim.line))
                      or exclusions.get((doc, None)) or "")
            if reason:
                excluded.append((doc, r.claim.line, reason))
            else:
                results.append(r)
        for (xdoc, xline), reason in sorted(exclusions.items(), key=str):   # stale entries
            if xdoc == doc and xline is not None and \
                    not any(r.claim.line == xline for r in doc_claims):
                excluded.append((xdoc, xline, reason + " (no claim on this line — stale)"))

    counts = {s: sum(1 for r in results if r.status == s) for s in ALL_STATUSES}
    rc = 1 if (counts[FAIL] or missing) else 0
    if args.json:
        print(json.dumps({"documents": [display_path(d) for d in sorted(seen)],
                          "missing_documents": [display_path(d) for d in missing],
                          "counts": counts,
                          "excluded": [{"doc": display_path(d), "line": l, "reason": r}
                                       for d, l, r in sorted(excluded, key=str)],
                          "results": [r.to_dict() for r in results]}, indent=2, sort_keys=True))
        return rc

    print("== check-doc-pins: %d document(s), %d claim(s) ==" % (len(seen), len(results)))
    shown = 0
    for r in results:
        if r.status == FAIL or shown < args.max_lines:
            print("%-14s %s:%d [%s] %s" % (r.status, display_path(r.claim.doc), r.claim.line,
                                           r.claim.form, r.detail))
            shown += 1
    for doc, line, reason in sorted(excluded, key=str):
        print("%-14s %s:%s %s" % ("EXCLUDED", display_path(doc),
                                  line if line is not None else "*", reason))
    for doc in missing:
        print("MISSING        %s (listed in corpus.txt but absent)" % display_path(doc))
    print("summary: " + "  ".join("%s=%d" % (s, counts[s]) for s in ALL_STATUSES) +
          "  EXCLUDED=%d" % len(excluded))
    return rc


if __name__ == "__main__":
    sys.exit(main())
