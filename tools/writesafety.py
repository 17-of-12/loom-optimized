#!/usr/bin/env python3
"""Write-safety guard for campaign harnesses: no driver may write into a
committed record path.

The class this closes (loom-optimized, 2026-12-10, lane `apu-ggu-addr-20261210`):
`moe_chain.py` hard-coded its record at `HERE/../records/chain-record.json` and
validated nothing in `argv`. Run with a stray token, `workdir` became that token
and the record path stayed hard-coded, so the run **overwrote another lane's
committed `records/chain-record.json`**. It was recovered with `git checkout`
only because the runner noticed. A harness whose default output path is
committed evidence can silently rewrite history; the recovery was luck, not a
gate.

Contract, uniform across every writer that imports this module:

  1. an explicit output argument (`--out PATH` / `-o PATH`, or the env override
     `WRITESAFETY_OUT`) whose value is never defaulted into `records/`;
  2. a refusal when the resolved target is tracked by git --
     `git ls-files --error-unmatch` -- before any work is done, exit code 2,
     message `REFUSING: <abs path> is tracked by git ...`;
  3. where a default is unavoidable, a timestamped path under the lane's
     `work/`, so a re-run produces a *new* artifact instead of editing the
     committed one. The committed record is then a deliberate `git add`, not a
     side effect.

`--force` overrides the refusal. It prints `OVERRIDING:` on stderr so the
override is visible in a log rather than silent.

Stdlib only. No absolute host path appears in this file: it is imported by both
`loom-optimized` and `inkling`, and inkling's `scripts/check-hygiene.sh` refuses
tracked content carrying `/home/<user>`.

Bootstrap from a script anywhere under a tree (depth-independent):

    import os, sys
    _d = os.path.dirname(os.path.abspath(__file__))
    while _d != os.path.dirname(_d) and not os.path.exists(
            os.path.join(_d, "tools", "writesafety.py")):
        _d = os.path.dirname(_d)
    sys.path.insert(0, os.path.join(_d, "tools"))
    import writesafety
"""

import os
import subprocess
import sys
import time

REFUSAL_EXIT = 2
ENV_OUT = "WRITESAFETY_OUT"
ENV_FORCE = "WRITESAFETY_FORCE"


class WritesafetyError(Exception):
    """A guard that could not decide. Fail closed: never guess a path."""


def _git(root, *args):
    return subprocess.run(["git", "-C", root] + list(args),
                          capture_output=True, text=True)


def repo_root(path):
    """Absolute repo root containing `path`, or None if it is not in a repo."""
    path = os.path.abspath(path)
    if not os.path.exists(path):
        d = os.path.dirname(path)
    else:
        d = path
    while d and d != os.path.dirname(d):
        r = _git(d, "rev-parse", "--show-toplevel")
        if r.returncode == 0 and r.stdout.strip():
            return os.path.realpath(r.stdout.strip())
        d = os.path.dirname(d)
    return None


def is_tracked(path, root=None):
    """True when `path` is in the index of the repo containing it.

    A path tracked but absent from the worktree counts as tracked: writing a new
    file at a tracked path rewrites the identity of committed evidence.
    """
    ap = os.path.abspath(path)
    if root is None:
        root = repo_root(ap)
    if root is None:
        return False
    rel = os.path.relpath(ap, root)
    if rel.startswith("..") or os.path.isabs(rel):
        return False
    r = _git(root, "ls-files", "--error-unmatch", "--", rel)
    return r.returncode == 0


def tracked_reason(path, root=None):
    """Human-readable why, for the refusal message."""
    ap = os.path.abspath(path)
    if root is None:
        root = repo_root(ap)
    if root is None:
        return "not under version control"
    rel = os.path.relpath(ap, root)
    where = "committed in the worktree" if os.path.exists(ap) else \
        "tracked in the index but absent from the worktree"
    return "%s (%s @ %s)" % (where, os.path.basename(root), rel)


def refuse_if_tracked(path, what="output", force=False, stream=sys.stderr):
    """Refuse to let `path` be written when git tracks it. Returns the path.

    Raises SystemExit(REFUSAL_EXIT) with a `REFUSING:` line unless `force`.
    """
    ap = os.path.abspath(path)
    if not is_tracked(ap):
        return ap
    if force:
        print("OVERRIDING: %s is %s; --force accepted" % (ap, tracked_reason(ap)),
              file=stream, flush=True)
        return ap
    print(
        "REFUSING: %s is tracked by git -- %s.\n"
        "  %s would rewrite committed evidence. Pass --out <path under work/> "
        "for a fresh artifact, or --force to overwrite knowingly."
        % (ap, tracked_reason(ap), what), file=stream, flush=True)
    sys.exit(REFUSAL_EXIT)


def timestamped(lane_work, stem, suffix=".json", tag=None):
    """`<lane_work>/<stem>-<UTC>-<tag><suffix>` -- never collides, never tracked."""
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    name = "%s-%s%s" % (stem, stamp, ("-" + tag) if tag else "")
    return os.path.join(lane_work, name + suffix)


def lane_work_for(script):
    """The lane's `work/` for a script: the nearest ancestor named `work`, else
    `<script dir>/work`. Depth-independent, so one bootstrap serves every lane
    layout in the tree."""
    d = os.path.dirname(os.path.abspath(script))
    while d != os.path.dirname(d):
        if os.path.basename(d) == "work":
            return d
        d = os.path.dirname(d)
    return os.path.join(os.path.dirname(os.path.abspath(script)), "work")


def resolve_out(default, what="output", argv=None, lane_work=None,
                force=None, stream=sys.stderr, quiet=False):
    """Resolve this run's output path. The one call every writer needs.

    `default`     the path the script used before the guard existed. It is used
                  as-is only when it is *not* tracked.
    `argv`        sys.argv[1:]; `--out PATH` / `-o PATH` is honoured, and an
                  unrecognised token is left to the caller (this does not
                  validate the rest of the CLI).
    `lane_work`   the lane's `work/` directory; where the timestamped fallback
                  lands when `default` is tracked. Required in that case.
    `force`       overrides the refusal (env WRITESAFETY_FORCE=1 also works).

    Returns an absolute path that is guaranteed untracked, or raises
    SystemExit(2) when the caller explicitly named a tracked target.
    """
    argv = list(argv if argv is not None else sys.argv[1:])
    if force is None:
        force = os.environ.get(ENV_FORCE, "") not in ("", "0", "false", "False")

    explicit = os.environ.get(ENV_OUT, "").strip() or None
    if not explicit:
        i = 0
        while i < len(argv):
            a = argv[i]
            if a in ("--out", "-o") and i + 1 < len(argv):
                explicit = argv[i + 1]
                break
            if a.startswith("--out="):
                explicit = a.split("=", 1)[1]
                break
            i += 1

    if explicit:
        return refuse_if_tracked(os.path.abspath(explicit), what=what,
                                 force=force, stream=stream)

    ap = os.path.abspath(default)
    if not is_tracked(ap):
        return ap
    if force:
        print("OVERRIDING: default %s is %s; --force accepted"
              % (ap, tracked_reason(ap)), file=stream, flush=True)
        return ap
    if not lane_work:
        print(
            "REFUSING: %s is tracked by git -- %s.\n"
            "  This writer has no lane_work/ for a timestamped fallback, so it "
            "cannot choose a safe default. Pass --out <path>."
            % (ap, tracked_reason(ap)), file=stream, flush=True)
        sys.exit(REFUSAL_EXIT)
    lane_work = os.path.abspath(lane_work)
    os.makedirs(lane_work, exist_ok=True)
    base = os.path.basename(ap)
    stem, suffix = os.path.splitext(base)
    out = timestamped(lane_work, stem, suffix or ".json")
    if not quiet:
        print("NOTICE: %s is %s; writing %s instead. Commit the new artifact "
              "deliberately." % (ap, tracked_reason(ap), out),
              file=stream, flush=True)
    return out


def ensure_dir(path):
    d = os.path.dirname(os.path.abspath(path))
    if d:
        os.makedirs(d, exist_ok=True)
    return path


def safe_write(path, text, what="output", force=False):
    """Refuse-if-tracked then write. For writers that hold the content already."""
    p = refuse_if_tracked(path, what=what, force=force)
    ensure_dir(p)
    with open(p, "w") as fh:
        fh.write(text)
    return p


def add_out_argument(parser, default=None, what="output", lane_work=None,
                     help=None):
    """argparse wiring: `--out` plus the guard, in one call.

    Sets `args.out` to a guaranteed-untracked absolute path.
    """
    parser.add_argument("--out", "-o", metavar="PATH", default=None,
                        help=help or "output path (refused if git-tracked)")
    parser.add_argument("--force", action="store_true",
                        help="overwrite a git-tracked target knowingly")

    def _post(args):
        args.out = resolve_out(default or args.out, what=what,
                               argv=["--out", args.out] if args.out else [],
                               lane_work=lane_work, force=args.force)
        return args
    parser.set_defaults(_writesafety_post=_post)
    return parser


def post_parse(parser, args):
    """Call after parse_args when add_out_argument was used."""
    post = getattr(args, "_writesafety_post", None)
    return post(args) if post else args