#!/usr/bin/env python3
"""preflight.py — pre-deploy package/candidate compatibility check (apu-rebase-batch-20261206).

Why this exists (the class of failure it closes)
------------------------------------------------
Attempt 4 of this window staged `llm.rebase-fp8.honest.loom` into the *arm-A* package, deployed
it, and the service refused it at registration:

    "registration": "failed", "error": {"code": 3,
     "message": "weight policy for 'output.weight' requires 259275168 bytes,
                 reflected parameter has 492106752"}

and then restart-looped until the unit was reverted. The unit had to be swapped, the service
restarted and polled before that sentence appeared - a ~20 min deploy-and-revert cycle on the only
GPU. The reason it was missable is that nothing on the box compared the *candidate program's*
parameter extents with the *package's* declared weight policy before the swap, so the first
oracle for "this program belongs to this package" was the service itself. `tools/c2/
headp40-deploy-20261128/README.md:26-32` states the rule the pair has to obey ("the two halves
deploy together or not at all": the program half declares the head extent, the stage-table half
retargets the root binding's weight policy global), and `tools/c2/apu-rebase-batch-20261206/
REPORT.md` §5 records the pair that was missing.

What it checks, in order (all before the service is touched)
------------------------------------------------------------
1. **inventory** - every path the card (`model.json`) references (program inputs, their `data`
   files, libraries, and the `parameters.*.files[]` checkpoints) exists, and every file in the
   package directory is hashed. A card that points at a missing file is refused - a package that
   cannot be assembled is not a deploy.
2. **D1 - the program asks what the package provides.** Every `command.parameter %doc, "name"
   : view<NxT>` the *candidate program* references must be provided by the package at exactly that
   byte size. The provider lookup mirrors what the service resolves: the package's own program
   table (same document + name) first, then the weight-policy documents (`weights.loom`,
   `head_weights.loom`), then the checkpoint GGUF headers. Policy-derived requirements are
   reported first, because those are the ones the service names in its error message.
3. **D2 - the package provides what a program declares.** Every tensor a weight-policy document
   declares (`@kN` name + the bytes its `@prepare_weight` returns) must be declared by the
   candidate program at the same size. This is the p40 rule: a policy that converts a tensor and a
   program that asks for a different size for it are one change, and shipping one half is the
   failure this window hit.

Usage
-----
    preflight.py --package DIR --program FILE [--json OUT] [--no-hash]
    preflight.py --selftest

Exit 0 = PASS, 1 = REFUSE (one-line reason on stdout, detail in the JSON report), 2 = usage or
unreadable input. `--no-hash` skips the sha256 of the file inventory (structure-only checks).
`--selftest` is hermetic: inline fixture text, no filesystem dependency.

Negative/positive controls (the pair that this window's REPORT asked for), run against the real
packages on strix-play, are recorded in CONTROLS.md next to this file.
"""
import argparse
import binascii
import json
import os
import re
import struct
import sys

# --------------------------------------------------------------------------- program parsing

# Element size in bytes for the scalar types a Loom `view<NxT>` can carry. An unknown type is a
# hard error rather than a silent skip: a parameter we cannot size is a parameter we cannot verify.
ELEM_BYTES = {
    "i1": None, "i8": 1, "i16": 2, "i32": 4, "i64": 8,
    "f16": 2, "bf16": 2, "f32": 4, "f64": 8,
    "f8E4M3FN": 1, "f8E4M3F16": 1, "f8E5M2": 1, "f8E5M2F16": 1,
}
PARAM_RE = re.compile(
    r"command\.parameter\s+%([A-Za-z0-9_]+)\s*,\s*\"([^\"]+)\"\s*:\s*view<(\d+)x([A-Za-z0-9]+)>")


class PreflightError(Exception):
    """Anything that makes a verdict impossible. Never guess a PASS."""


def program_table(text, origin):
    """{(document, tensor_name) -> {byte_size, ...}} from Loom program source.

    A program may reference the same tensor from several documents (`%weights`, `%w_phead`, ...)
    and each reference carries its own typed view. Multiple *different* sizes for one
    (document, name) pair is a defect in the program, not a judgement call, so it is reported.
    """
    table, bad = {}, []
    for line in text.splitlines():
        for m in PARAM_RE.finditer(line):
            doc, name, count, typ = m.group(1), m.group(2), int(m.group(3)), m.group(4)
            elem = ELEM_BYTES.get(typ, "unknown")
            if elem is None or elem == "unknown":
                bad.append("%s: cannot size view<%dx%s> for %r" % (origin, count, typ, name))
                continue
            table.setdefault((doc, name), set()).add(count * elem)
    if bad:
        raise PreflightError("unsizable parameter views: " + "; ".join(bad[:3]))
    dupes = ["%s.%s %s" % (d, n, sorted(v)) for (d, n), v in table.items() if len(v) > 1]
    if dupes:
        raise PreflightError("conflicting parameter declarations: " + "; ".join(dupes[:3]))
    return {(d, n): next(iter(v)) for (d, n), v in table.items()}


def program_bytes_by_name(table):
    """name -> {byte_size, ...} across every document (a tensor name may legitimately appear in
    more than one document at different sizes, e.g. the q8 checkpoint head and the converted
    draft head), so the callers get the set and decide what equality means."""
    out = {}
    for (_doc, name), size in table.items():
        out.setdefault(name, set()).add(size)
    return out


# --------------------------------------------------------------------------- policy documents

KEY_RE = re.compile(r"global\.rodata\.def @k(\w+) = bytes\(\"([0-9a-f]+)\"\)")
BLOCKS_RE = re.compile(r"%nb(\w+) = scalar\.constant (\d+) : i64")
OUTB_RE = re.compile(r"%no(\w+) = scalar\.constant (\d+) : i64")
NOOP_WEIGHTS_RE = re.compile(r"func\.def public @prepare_weight\(%key: buffer\) -> \(i64\)")


def policy_table(text, origin):
    """{tensor_name -> byte_size} from a generated weight-policy document.

    These files are generated (`draft/prep_weights.py`) and always shaped the same: one
    `global.rodata.def @kN = bytes("<hex name>")` per staged tensor, and per key N the constants
    `%nbN` (staged input blocks) and `%noN` (output bytes per block). The value the generated
    `@prepare_weight` returns for a matching key is always `scalar.muli %blocks_N, %outb_N`, in
    both the old schema (arm-A `head_weights.loom`) and the new one (the Swift package's, which
    adds `%nlN`/`%nspN`/`%nskN`): so `nb * no` is the provided byte size.

    A document with no `@prepare_weight` at all is not a weight policy; a *no-op* policy (the
    121-byte `weights.loom` that returns 0 for every key, i.e. "every tensor keeps its file
    bytes") declares nothing and is legitimately empty.
    """
    if not NOOP_WEIGHTS_RE.search(text):
        raise PreflightError("%s: no `func.def public @prepare_weight` - not a weight policy"
                             % origin)
    keys = KEY_RE.findall(text)
    blocks = dict(BLOCKS_RE.findall(text))
    outb = dict(OUTB_RE.findall(text))
    out = {}
    if not keys:
        return out                                            # the no-op policy
    missing = [k for k, _ in keys if k not in blocks or k not in outb]
    if missing:
        raise PreflightError("%s: %d key(s) without a block/output-size pair (e.g. @k%s)"
                             % (origin, len(missing), missing[0]))
    for idx, hexname in keys:
        try:
            name = binascii.unhexlify(hexname).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            raise PreflightError("%s: @k%s is not decodable hex" % (origin, idx))
        size = int(blocks[idx]) * int(outb[idx])
        if name in out and out[name] != size:
            raise PreflightError("%s: %s declared twice with %d and %d bytes"
                                 % (origin, name, out[name], size))
        out[name] = size
    return out


# --------------------------------------------------------------------------- checkpoint (gguf)

# GGUF tensor dtype ids -> (elements per block, bytes per block). These are the *ggml enum's* ids.
# The table this replaces was a shifted copy of them: id 2 was labelled BF16 where the enum has
# Q4_0, id 7 was labelled Q8_0 where the enum has Q5_1, id 8 was spelled Q8_1 (64,68) where these
# files are Q8_0 (32,34), and it stopped at 16 - so ids 30 (BF16) and 40 (NVFP4), the two the
# unsloth Inkling-2-Mini GGUFs actually use, were missing and every one of those tensors was
# unsizable. An id's size is listed only when a record binds it: `tools/c2/refbase-20261215/
# h2-ckpt-diff/DIFF.md` §3 (spans measured on both files, 734/734 and 744/744 exact, summing to the
# data section) and the W2-E geometry checks (30/32, 40/40). Ids not listed are deliberately absent
# rather than guessed: an unknown dtype must raise (see gguf_tensors), never become a silent PASS.
# (9-29, i.e. Q8_1/Q8_K/Q2_K..Q6_K/IQ*/I8..F64, had entries here before, but they sat on the wrong
# ids and their geometry was a mix of right and wrong - e.g. old id 12 was Q5_K's 192 B/256 where
# the enum's id 12 is Q4_K. They need a record before they can come back.)
GGUF_TYPE_BYTES = {                                       # (elements per block, bytes per block)
    0: (1, 4),      # F32
    1: (1, 2),      # F16
    2: (32, 18),    # Q4_0
    3: (32, 20),    # Q4_1
    6: (32, 22),    # Q5_0
    7: (32, 24),    # Q5_1
    8: (32, 34),    # Q8_0: 2-byte scale + 32 one-byte values per 32 (not Q8_1 64/68)
    30: (1, 2),     # BF16
    40: (64, 36),   # NVFP4: 4x UE4M3 block scale + 32 B of nibbles per 64 values (0.5625 B/elem)
}


class GgufError(Exception):
    pass


def _gguf_string(f):
    n = struct.unpack("<Q", f.read(8))[0]
    return f.read(n).decode("utf-8", "replace")


def gguf_tensors(path, max_read=64 * 1024 * 1024):
    """{tensor_name -> byte_size} from a GGUF **header only** (never the weight payload).

    Only the header is read, so a 17 GB checkpoint costs milliseconds. Tensors whose dtype this
    table does not know raise GgufError: an unknown dtype means an unknown size, and an unknown
    size must not silently become a PASS.
    """
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        head = f.read(min(max_read, max(size, 1)))
    if not head.startswith(b"GGUF"):
        raise GgufError("%s: not a GGUF file" % path)
    try:
        off = 4
        version = struct.unpack_from("<I", head, off)[0]; off += 4
        n_tensors = struct.unpack_from("<Q", head, off)[0]; off += 8
        n_kv = struct.unpack_from("<Q", head, off)[0]; off += 8
        ttypes = {32: (1, 4), 33: (1, 2)}                 # v3 typed-union form is not parsed here
        for _ in range(n_kv):
            _k = _gguf_string(head[off:off + 8 + 0]) if False else None  # noqa: F841
            off += 8
            vtype = struct.unpack_from("<I", head, off)[0]; off += 4
            if vtype in ttypes:
                off += ttypes[vtype][1]
            elif vtype == 4:                              # STRING (in v3 metadata unions)
                off -= 4
                s = struct.unpack_from("<Q", head, off)[0]; off += 8
                off += s
            else:
                raise GgufError("%s: metadata value type %d is not supported" % (path, vtype))
        tensors = {}
        for _ in range(n_tensors):
            nlen = struct.unpack_from("<Q", head, off)[0]; off += 8
            name = head[off:off + nlen].decode("utf-8", "replace"); off += nlen
            dtype = struct.unpack_from("<I", head, off)[0]; off += 4
            ndim = struct.unpack_from("<I", head, off)[0]; off += 4
            dims = struct.unpack_from("<%dQ" % ndim, head, off); off += 8 * ndim
            off += 8                                      # alignment
            off += 8                                      # data offset (not needed here)
            if dtype not in GGUF_TYPE_BYTES:
                raise GgufError("%s: tensor %r dtype %d is not in the size table" % (path, name, dtype))
            elems, block = GGUF_TYPE_BYTES[dtype]
            n = 1
            for d in dims:
                n *= d
            tensors[name] = (n + elems - 1) // elems * block if elems > 1 else n * block
        return tensors
    except struct.error as e:
        raise GgufError("%s: header truncated (%s)" % (path, e))


# --------------------------------------------------------------------------- the package side

class Package:
    """Everything a package directory declares, parsed once."""

    def __init__(self, path, hash_files=True):
        self.path = os.path.abspath(path).rstrip("/")
        if not os.path.isdir(self.path):
            raise PreflightError("package %s is not a directory" % self.path)
        self.files = {}                                   # relpath -> sha256
        self.card_path = None
        self.card = None
        self.program_paths = []                           # program/*.loom the card references
        self.data_paths = []                              # weights.loom / head_weights.loom etc.
        self.checkpoints = []                             # (key, relpath) ggufs from the card
        self._load_inventory(hash_files)
        self.policies = {}                                # doc basename -> {name: bytes}
        self.program = {}                                 # (doc, name) -> bytes, from program/llm.loom
        self.checkpoint_tables = {}                       # relpath -> {tensor: bytes}
        self.gguf_error = None
        self._load_content()

    # -- inventory ------------------------------------------------------------
    def _load_inventory(self, hash_files):
        root = self.path
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for fn in filenames:
                if fn.startswith("."):
                    continue
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, root)
                if os.path.islink(full) and not os.path.exists(full):
                    self.files[rel] = "broken-symlink"
                elif hash_files and os.path.isfile(full):
                    self.files[rel] = sha256_file(full)
                else:
                    self.files[rel] = None
        self.card_path = os.path.join(root, "model.json")
        if not os.path.isfile(self.card_path):
            raise PreflightError("package %s has no model.json" % self.path)
        with open(self.card_path) as f:
            try:
                self.card = json.load(f)
            except ValueError as e:
                raise PreflightError("package %s model.json is not json: %s" % (self.path, e))
        missing, seen = [], []
        for key, path in self._card_paths(self.card):
            if os.path.islink(os.path.join(root, path)) and not os.path.exists(os.path.join(root, path)):
                missing.append("%s: %s (broken symlink)" % (key, path))
            elif not os.path.exists(os.path.join(root, path)):
                missing.append("%s: %s" % (key, path))
            else:
                seen.append((key, path))
        self.card_paths = seen
        if missing:
            raise PreflightError("card references %d missing file(s): %s"
                                 % (len(missing), "; ".join(missing[:3])))

    @staticmethod
    def _card_paths(card):
        """Every file path the card references, as (section, path) pairs."""
        out = []
        src = (card.get("programs") or {}).get("source") or {}
        for entry in src.get("inputs") or []:
            if entry.get("path"):
                out.append(("programs.source.inputs", entry["path"]))
            for d in entry.get("data") or []:
                if d.get("path"):
                    out.append(("programs.source.inputs.data", d["path"]))
        for entry in src.get("libraries") or []:
            if entry.get("path"):
                out.append(("programs.source.libraries", entry["path"]))
        for vname, variant in (card.get("variants") or {}).items():
            for sname, svc in (variant.get("services") or {}).items():
                for key, spec in (svc.get("parameters") or {}).items():
                    for f in (spec or {}).get("files") or []:
                        if f.get("path"):
                            out.append(("variants.%s.services.%s.parameters.%s" % (vname, sname, key),
                                        f["path"]))
        return out

    # -- content --------------------------------------------------------------
    def _load_content(self):
        src = (self.card or {}).get("programs") or {}
        source = src.get("source") or {}
        for entry in (source.get("inputs") or []) + (source.get("libraries") or []):
            p = entry.get("path") or ""
            if p.endswith(".loom"):
                self.program_paths.append(p)
            for d in entry.get("data") or []:
                dp = d.get("path") or ""
                if dp.endswith(".loom") and (dp.endswith("weights.loom") or
                                             dp.endswith("head_weights.loom")):
                    self.data_paths.append(dp)
        # Also pick up root-level weight documents the card did not list: `model.json` data lists
        # are how prepare.loom finds them, but a package can carry a policy the card omits.
        for name in ("weights.loom", "head_weights.loom"):
            p = os.path.join(self.path, name)
            rel = name
            if os.path.isfile(p) and rel not in self.data_paths:
                self.data_paths.append(rel)
        for key, path in getattr(self, "card_paths", []):
            if ".parameters." in key and path.endswith(".gguf") and path not in self.checkpoints:
                self.checkpoints.append((key, path))
        for p in self.data_paths:
            full = os.path.join(self.path, p)
            if os.path.isfile(full):
                self.policies[os.path.basename(p)] = policy_table(read_text(full), p)
        llm = os.path.join(self.path, "program", "llm.loom")
        if os.path.isfile(llm):
            self.program = program_table(read_text(llm), "package program/llm.loom")
        for _key, path in self.checkpoints:
            full = os.path.join(self.path, path)
            if os.path.isfile(full):
                try:
                    self.checkpoint_tables[path] = gguf_tensors(full)
                except GgufError as e:
                    # unknown dtype: the size is unknowable, so it must never become a silent PASS
                    self.checkpoint_tables[path] = None
                    if self.gguf_error is None:
                        self.gguf_error = str(e)

    # -- provider lookup ------------------------------------------------------
    def provides(self, doc, name):
        """(knows, byte_size, source) for a (document, tensor) pair the program references.

        Precedence follows the service: the package's own program table for that exact document
        (that is the binding table the service renders), then a weight-policy document that stages
        the name, then a checkpoint header that contains the name.
        """
        if self.program and (doc, name) in self.program:
            return True, self.program[(doc, name)], "package program/llm.loom"
        for doc_name, table in self.policies.items():
            if name in table:
                return True, table[name], "weight policy %s" % doc_name
        for path, table in self.checkpoint_tables.items():
            if table and name in table:
                return True, table[name], "checkpoint %s" % path
        return False, None, None


def read_text(path):
    with open(path, "r", errors="replace") as f:
        return f.read()


def sha256_file(path, chunk=1 << 20):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


# --------------------------------------------------------------------------- the two directions

def check(package, program_path):
    """Run D1 + D2. Returns (ok:int 0/1, report:dict)."""
    text = read_text(program_path)
    if not text.strip():
        raise PreflightError("candidate program %s is empty" % program_path)
    cand = program_table(text, program_path)
    cand_by_name = program_bytes_by_name(cand)
    policy_names = set()
    for table in package.policies.values():
        policy_names |= set(table)
    report = {
        "package": package.path,
        "program": os.path.abspath(program_path),
        "program_parameters": len(cand),
        "package_program_parameters": len(package.program),
        "policy_documents": {k: len(v) for k, v in package.policies.items()},
        "files": package.files,
        "checkpoints": {p: (None if t is None else len(t))
                        for p, t in package.checkpoint_tables.items()},
        "checkpoint_errors": getattr(package, "gguf_error", None),
        "mismatches_d1": [], "mismatches_d2": [], "unresolved": [],
    }

    # D1 - every parameter the candidate references must exist in the package at that size.
    # Order: policy-declared tensors first (the service reports those), then the rest by name.
    # Order = the program's own declaration order (the order the service registers parameters in),
    # with policy-staged tensors first: those are the ones the service quotes in its error line,
    # so the first line here is comparable with the journal verbatim.
    positions = {key: i for i, key in enumerate(cand)}
    ordered = sorted(cand.items(),
                     key=lambda kv: (0 if kv[0][1] in policy_names else 1, positions[kv[0]]))
    for (doc, name), size in ordered:
        known, want, source = package.provides(doc, name)
        if not known:
            report["unresolved"].append("%s.%s (%d bytes) - the package provides no such parameter"
                                        % (doc, name, size))
        elif want != size:
            report["mismatches_d1"].append(
                {"tensor": name, "document": doc, "requires": want, "has": size,
                 "source": source,
                 "message": "weight policy for '%s' requires %d bytes, reflected parameter has %d"
                            % (name, want, size)})

    # D2 - every tensor a policy document stages must be declared by the program at that size.
    for doc_name, table in package.policies.items():
        for name, want in sorted(table.items()):
            have = cand_by_name.get(name)
            if have is None:
                report["mismatches_d2"].append(
                    {"tensor": name, "requires": want, "has": None, "source": doc_name,
                     "message": "weight policy for '%s' requires %d bytes, the program declares no "
                                "parameter with that name" % (name, want)})
            elif want not in have:
                where = ", ".join("%d (%s)" % (s, d) for (d, n), s in sorted(cand.items())
                                  if n == name)
                report["mismatches_d2"].append(
                    {"tensor": name, "requires": want, "has": sorted(have), "source": doc_name,
                     "message": "weight policy for '%s' requires %d bytes, the program declares %s"
                                % (name, want, where)})

    ok = not (report["mismatches_d1"] or report["mismatches_d2"] or report["unresolved"])
    report["verdict"] = "PASS" if ok else "REFUSE"
    reasons = []
    for m in report["mismatches_d1"][:5]:
        reasons.append(m["message"])
    for m in report["mismatches_d2"][:5]:
        reasons.append("%s [%s]" % (m["message"], m["source"]))
    for u in report["unresolved"][:5]:
        reasons.append(u)
    report["reasons"] = reasons
    if ok:
        report["reason"] = ("PASS: %d program parameters match the package's declared weight "
                            "policy (%d policy documents, %d package program parameters)"
                            % (len(cand), len(package.policies), len(package.program)))
    else:
        report["reason"] = "REFUSE: %d incompatible parameter(s); first: %s" % (
            len(report["mismatches_d1"]) + len(report["mismatches_d2"]) +
            len(report["unresolved"]), reasons[0])
    report["counts"] = {"d1_mismatch": len(report["mismatches_d1"]),
                        "d2_mismatch": len(report["mismatches_d2"]),
                        "unresolved": len(report["unresolved"])}
    return (0 if ok else 1), report


# --------------------------------------------------------------------------- selftest (hermetic)

SELFTEST = [
    # (name, function)
    ("program: parses a command.parameter line and sizes the view", lambda: (
        program_table('  %head = command.parameter %weights, "output.weight" : view<492106752xi8>',
                      "t") == {("weights", "output.weight"): 492106752})),
    ("program: f32 views are sized by element count x 4", lambda: (
        program_table('  %n = command.parameter %w, "x.norm" : view<2304xf32>', "t")
        == {("w", "x.norm"): 9216})),
    ("program: two different sizes for one (doc,name) is an error", lambda: _raises(
        program_table, 'a = command.parameter %w, "t" : view<4xi8>\n'
                       'b = command.parameter %w, "t" : view<8xi8>', "t")),
    ("program: an unknown element type is an error, not a skip", lambda: _raises(
        program_table, 'a = command.parameter %w, "t" : view<4xq7>', "t")),
    ("policy(old schema): output.weight = blocks 14404176 x outb 18 = 259275168", lambda:
        _raises_free(policy_table, _POLICY_OLD, "p") == {"output.weight": 259275168}),
    ("policy(new schema): blocks x outb still sizes the tensor; len/split/skip are inputs",
     lambda: _raises_free(policy_table, _POLICY_NEW, "p") == {"output.weight": 84934656}),
    ("policy(no-op weights.loom) declares nothing", lambda: _raises_free(
        policy_table, "func.def public @prepare_weight(%key: buffer) -> (i64) {\n"
                      "  %bytes = scalar.constant 0 : i64\n  func.return %bytes : i64\n}\n",
        "p") == {}),
    ("policy: a file without @prepare_weight is not a weight policy", lambda: _raises(
        policy_table, "target.decl @device\n", "p")),
    ("check: a package whose policy sizes differ from the program refuse with the head named",
     lambda: _pair_refuses()),
    ("check: a matching package/program pair passes", lambda: _pair_passes()),
    ("check: a card that points at a missing file is refused", lambda: _missing_file_refuses()),
    ("gguf table: ids 2/6/7/8 are the ggml enumerators, not the shifted spellings", lambda: (
        GGUF_TYPE_BYTES[2], GGUF_TYPE_BYTES[6], GGUF_TYPE_BYTES[7], GGUF_TYPE_BYTES[8])
        == ((32, 18), (32, 22), (32, 24), (32, 34))),
    ("gguf table: the four dtype ids of the Inkling-2 GGUFs reproduce their measured spans", lambda:
        _gguf_spans_reproduce()),
    ("gguf table: an id with no record raises instead of being sized with a guess", lambda:
        _gguf_raises(gguf_tensors, _gguf_fixture([("blk.0.ffn_gate.weight", 12, [256, 8])]))),
]
_POLICY_OLD = """
func.decl import("weights") @input(%source: i32, %key: buffer, %key_offset: i64, %key_length:
  i64, %offset: i64, %length: i64, %alignment: i64) -> (i64)
global.rodata.def @k0 = bytes("6f75747075742e776569676874")
func.def public @prepare_weight(%key: buffer) -> (i64) {
  %nb0 = scalar.constant 14404176 : i64
  %no0 = scalar.constant 18 : i64
  %length = scalar.muli %blocks_1, %inb_1 : i64
  %prepared = scalar.muli %blocks_1, %outb_1 : i64
}
"""
_POLICY_NEW = """
func.decl import("weights") @input(%source: i32, %key: buffer, %key_offset: i64, %key_length:
  i64, %offset: i64, %length: i64, %alignment: i64) -> (i64)
global.rodata.def @k0 = bytes("6f75747075742e776569676874")
func.def public @prepare_weight(%key: buffer) -> (i64) {
  %nb0 = scalar.constant 4718592 : i64
  %no0 = scalar.constant 18 : i64
  %nl0 = scalar.constant 489741984 : i64
  %nsp0 = scalar.constant 65536 : i64
  %nsk0 = scalar.constant 72 : i64
  %length = scalar.addi %len_1, %zero : i64
  %prepared = scalar.muli %blocks_1, %outb_1 : i64
}
"""


def _raises(fn, *args):
    try:
        fn(*args)
    except PreflightError:
        return True
    return False


def _raises_free(fn, *args):
    return fn(*args)


def _gguf_raises(fn, *args):
    """GgufError is its own exception (gguf_tensors' contract), so it needs its own probe."""
    try:
        fn(*args)
    except GgufError:
        return True
    return False


def _gguf_fixture(tensors):
    """A minimal GGUF v3 header (no metadata keys) carrying (name, dtype_id, dims) records."""
    import tempfile
    out = bytearray(b"GGUF") + struct.pack("<I", 3)
    out += struct.pack("<Q", len(tensors)) + struct.pack("<Q", 0)          # n_tensors, n_kv
    for name, dtype, dims in tensors:
        nb = name.encode("utf-8")
        out += struct.pack("<Q", len(nb)) + nb + struct.pack("<I", dtype)
        out += struct.pack("<I", len(dims)) + b"".join(struct.pack("<Q", d) for d in dims)
        out += struct.pack("<Q", 0) + struct.pack("<Q", 0)                  # alignment, offset
    fd, path = tempfile.mkstemp(prefix="preflight-gguf-", suffix=".gguf")
    with os.fdopen(fd, "wb") as f:
        f.write(bytes(out))
    return path


def _gguf_spans_reproduce():
    """Four real records from the two Inkling-2-Mini GGUFs (dims, dtype id and measured span from
    `tools/c2/refbase-20261215/h2-ckpt-diff/out_casper/spans.json`, where the spans sum exactly to
    each file's data section). Ids 30 and 40 are the ones the table printed `? unknown` for; id 8 is
    the one it spelled q8_1."""
    cases = [
        ("output.weight", 8, [2304, 201024], 492106752),                    # q8_0, 32 / 34
        ("blk.0.attn_sink_proj.weight", 30, [2304, 24], 110592),             # bf16, 1 / 2
        ("blk.0.ffn_down_exps.weight", 40, [1152, 2304, 128], 191102976),    # nvfp4, 64 / 36
        ("loop_kv_res_query.weight", 0, [2304, 24], 221184),                 # f32, 1 / 4
    ]
    got = gguf_tensors(_gguf_fixture([(n, d, dims) for n, d, dims, _ in cases]))
    return got == {n: span for n, _d, _dims, span in cases}


def _fixture_package(policy_text, program_text, extra_files=None):
    """Materialise a minimal package directory: model.json + program/llm.loom + weights.loom."""
    import tempfile
    d = tempfile.mkdtemp(prefix="preflight-fixture-")
    os.makedirs(os.path.join(d, "program"))
    with open(os.path.join(d, "program", "llm.loom"), "w") as f:
        f.write(program_text)
    with open(os.path.join(d, "weights.loom"), "w") as f:
        f.write(policy_text)
    card = {"model": {"id": "fixture"},
            "programs": {"source": {"inputs": [{"path": "program/llm.loom",
                                                "data": [{"path": "weights.loom"}]}],
                                    "libraries": []}}}
    for rel, body in (extra_files or {}).items():
        os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
        with open(os.path.join(d, rel), "w") as f:
            f.write(body)
    with open(os.path.join(d, "model.json"), "w") as f:
        json.dump(card, f)
    return d


def _pair_refuses():
    """The arm-A / arm-B pair, as a fixture: the package's policy stages output.weight at
    259,275,168 while the candidate program asks for 492,106,752 - REFUSE, naming it."""
    pkg = _fixture_package(_POLICY_OLD,
                           '  %head = command.parameter %weights, "output.weight"'
                           ' : view<259275168xi8>\n')
    prog = os.path.join(pkg, "..", "candidate.loom")
    with open(prog, "w") as f:
        f.write('  %head = command.parameter %weights, "output.weight" : view<492106752xi8>\n')
    p = Package(pkg, hash_files=True)
    rc, rep = check(p, prog)
    return rc == 1 and "output.weight" in rep["reason"] and \
        "requires 259275168 bytes, reflected parameter has 492106752" in rep["reason"]


def _pair_passes():
    pkg = _fixture_package(_POLICY_OLD,
                           '  %head = command.parameter %weights, "output.weight"'
                           ' : view<259275168xi8>\n')
    prog = os.path.join(pkg, "..", "matching.loom")
    with open(prog, "w") as f:
        f.write('  %head = command.parameter %weights, "output.weight" : view<259275168xi8>\n')
    rc, rep = check(Package(pkg, hash_files=True), prog)
    return rc == 0 and rep["verdict"] == "PASS"


def _missing_file_refuses():
    import tempfile
    d = tempfile.mkdtemp(prefix="preflight-fixture-")
    with open(os.path.join(d, "model.json"), "w") as f:
        json.dump({"model": {"id": "x"},
                   "programs": {"source": {"inputs": [{"path": "program/llm.loom"}],
                                            "libraries": []}}}, f)
    try:
        Package(d, hash_files=False)
    except PreflightError as e:
        return "program/llm.loom" in str(e)
    return False


def selftest():
    ok = True
    for name, fn in SELFTEST:
        try:
            cond = fn()
        except Exception as e:                                   # a crash is a FAIL, not a skip
            cond, name = False, "%s (%r)" % (name, e)
        print(("PASS %-78s" % name) if cond else ("FAIL %-78s" % name))
        ok = ok and bool(cond)
    print("preflight selftest:", "OK" if ok else "FAILED")
    return 0 if ok else 1


# --------------------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(description="pre-deploy package/candidate compatibility check")
    ap.add_argument("--package", help="package directory (the candidate package to deploy)")
    ap.add_argument("--program", help="candidate program file (llm.loom to be installed)")
    ap.add_argument("--json", dest="json_out", help="write the machine-readable report here")
    ap.add_argument("--no-hash", action="store_true",
                    help="skip sha256 of the file inventory (structure-only)")
    ap.add_argument("--quiet", action="store_true", help="only print the verdict line")
    if argv is None:
        argv = sys.argv[1:]
    if "--selftest" in argv:
        return selftest()
    args = ap.parse_args(argv)
    if not args.package or not args.program:
        ap.error("--package and --program are required (or --selftest)")
    try:
        pkg = Package(args.package, hash_files=not args.no_hash)
        rc, report = check(pkg, args.program)
    except PreflightError as e:
        print("REFUSE: %s" % e)
        if args.json_out:
            with open(args.json_out, "w") as f:
                json.dump({"verdict": "REFUSE", "reason": str(e)}, f, indent=1, sort_keys=True)
        return 1
    print(report["reason"])
    if not args.quiet and report["verdict"] == "REFUSE":
        for line in report["reasons"]:
            print("  - %s" % line)
    if args.json_out:
        tmp = args.json_out + ".tmp"
        with open(tmp, "w") as f:
            json.dump(report, f, indent=1, sort_keys=True)
        os.replace(tmp, args.json_out)
    return rc


if __name__ == "__main__":
    sys.exit(main())
