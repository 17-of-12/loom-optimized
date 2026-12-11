#!/usr/bin/env bash
# Write-safety guard, shell side. Source it; do not execute it.
#
#   . "$ROOT/tools/writesafety.sh"
#   OUT=$(ws_resolve_out "$DEFAULT" "chain record" "$LANE/work")
#   ws_refuse_tracked "$OUT" "chain record"
#
# The contract is the Python side's (tools/writesafety.py): an explicit output
# argument, a refusal when the target is tracked by git, and a timestamped
# fallback under the lane's work/ where a default is unavoidable. Shell writers
# in this tree are few (tools/c2/ablation/e2lds/run_census.sh,
# tools/c2/ablation/sconvt16/compile_gate_sc16.sh); they source this rather than
# re-spelling the git probe, so the two sides cannot drift on the refusal rule.
#
# Exit status on refusal: 2 (WS_REFUSAL_EXIT), matching the Python side.
set -euo pipefail

WS_REFUSAL_EXIT=2
WS_ENV_OUT=${WS_ENV_OUT:-WRITESAFETY_OUT}
WS_ENV_FORCE=${WS_ENV_FORCE:-WRITESAFETY_FORCE}

ws_repo_root() {  # $1 = path; prints repo root or nothing
  local d
  d=$(cd "$(dirname "$1")" 2>/dev/null && pwd) || return 0
  while [ -n "$d" ] && [ "$d" != "/" ]; do
    if git -C "$d" rev-parse --show-toplevel >/dev/null 2>&1; then
      git -C "$d" rev-parse --show-toplevel
      return 0
    fi
    d=$(dirname "$d")
  done
  return 0
}

ws_is_tracked() {  # $1 = path
  local ap root rel
  ap=$(readlink -f "$1" 2>/dev/null) || ap=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
  root=$(ws_repo_root "$ap") || true
  [ -n "${root:-}" ] || return 1
  rel=${ap#"$root"/}
  [ "$rel" != "$ap" ] || return 1
  git -C "$root" ls-files --error-unmatch -- "$rel" >/dev/null 2>&1
}

ws_tracked_reason() {  # $1 = path
  local ap root rel where
  ap=$(readlink -f "$1" 2>/dev/null) || ap="$1"
  root=$(ws_repo_root "$ap") || true
  if [ -z "${root:-}" ]; then echo "not under version control"; return 0; fi
  rel=${ap#"$root"/}
  if [ -e "$ap" ]; then where="committed in the worktree"; else where="tracked in the index but absent from the worktree"; fi
  echo "$where ($(basename "$root") @ $rel)"
}

ws_refuse_tracked() {  # $1 = path, $2 = what
  local ap what force
  ap=$(readlink -f "$1" 2>/dev/null) || ap="$1"
  what=${2:-output}
  force=${WS_FORCE:-${!WS_ENV_FORCE:-}}
  ws_is_tracked "$ap" || return 0
  case "$force" in ""|0|false|False) ;; *)
    echo "OVERRIDING: $ap is $(ws_tracked_reason "$ap"); --force accepted" >&2
    return 0 ;;
  esac
  echo "REFUSING: $ap is tracked by git -- $(ws_tracked_reason "$ap")." >&2
  echo "  $what would rewrite committed evidence. Pass --out <path under work/> for a fresh artifact, or --force to overwrite knowingly." >&2
  exit "$WS_REFUSAL_EXIT"
}

ws_timestamped() {  # $1 = lane work dir, $2 = stem, $3 = suffix
  local d stem suf
  d=$1; stem=$2; suf=${3:-.json}
  echo "$d/$stem-$(date -u +%Y%m%dT%H%M%SZ)$suf"
}

# ws_resolve_out DEFAULT WHAT LANE_WORK
#   honours $WRITESAFETY_OUT, then falls back to DEFAULT when untracked, then to
#   a timestamped path under LANE_WORK when DEFAULT is tracked.
ws_resolve_out() {
  local def what lane envout
  def=$1; what=${2:-output}; lane=${3:-}
  envout=${!WS_ENV_OUT:-}
  if [ -n "$envout" ]; then
    ws_refuse_tracked "$envout" "$what"
    readlink -f "$envout" 2>/dev/null || echo "$envout"
    return 0
  fi
  if ! ws_is_tracked "$def"; then
    readlink -f "$def" 2>/dev/null || echo "$def"
    return 0
  fi
  if [ -n "${WS_FORCE:-${!WS_ENV_FORCE:-}}" ]; then
    echo "OVERRIDING: default $def is $(ws_tracked_reason "$def"); --force accepted" >&2
    readlink -f "$def" 2>/dev/null || echo "$def"
    return 0
  fi
  if [ -z "$lane" ]; then
    echo "REFUSING: $def is tracked by git -- $(ws_tracked_reason "$def")." >&2
    echo "  This writer has no lane work/ for a timestamped fallback; pass --out <path>." >&2
    exit "$WS_REFUSAL_EXIT"
  fi
  local base stem suf out
  base=$(basename "$def"); stem=${base%.*}; suf=.json
  case "$base" in *.*) suf=.${base##*.} ;; esac
  out=$(ws_timestamped "$lane" "$stem" "$suf")
  echo "NOTICE: $def is $(ws_tracked_reason "$def"); writing $out instead. Commit the new artifact deliberately." >&2
  echo "$out"
}