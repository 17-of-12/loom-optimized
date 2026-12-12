#!/usr/bin/env bash
# Regenerate SHA256SUMS from the files git tracks, and only those.
#
# The manifest used to be built by walking the working tree, which is not the
# same set as the tree that ships: untracked caches (__pycache__/, .pytest_cache/)
# got entries that exist on one machine and nowhere else, so `sha256sum -c`
# failed in CI with "FAILED open or read" and main could not be merged into.
# Deriving from `git ls-files` makes that class of drift impossible.
set -euo pipefail
cd "$(dirname "$0")/.."
# Symlinks are excluded: `sha256sum` refuses a symlink to a directory (eleven
# `results/LATEST` pointers are exactly that) and follows one to a file, so a
# manifest line for a link either cannot be verified or silently describes the
# target under the link's name. The targets are ordinary tracked files and are
# hashed under their own names; a link's only content is its target string, which
# `git ls-files -s` already pins by object id. The checker applies the same rule
# (.github/check_manifest.py), so coverage and verification agree on the set.
# The NUL stage is GNU sed, not awk: the awk it replaced broke under mawk (this
# host's /usr/bin/awk), where `awk -v RS='\0'` + `printf "%s\0"` emitted ONE
# undelimited record, so xargs got a single >ARG_MAX argument ('argument line
# too long') and the redirect had already truncated SHA256SUMS to zero lines
# (observed 2026-12-12). sed -z is NUL-record native on GNU sed.
git ls-files -s -z \
  | sed -z '/^120000 /d; s/^[^\t]*\t//' \
  | grep -zv -e '^SHA256SUMS$' -e '__pycache__/' -e '^\.pytest_cache/' \
  | sort -z \
  | xargs -0 -n 400 sha256sum > SHA256SUMS
n=$(wc -l < SHA256SUMS)
echo "make-manifest: $n entries, all tracked"

# Completeness: every tracked file that is not SHA256SUMS must appear exactly once.
# The manifest is built from `git ls-files`, which reads the INDEX, so files that are
# untracked at the time of the run are invisible to it. Generating before `git add`
# therefore produces a manifest that verifies but does not cover the tree - coverage
# is the property that matters, so it is asserted rather than assumed.
tracked=$(git ls-files -s | awk '$1 != "120000" { sub(/^[^\t]*\t/, ""); print }' \
  | grep -v -e '^SHA256SUMS$' -e '__pycache__/' -e '^\.pytest_cache/' | LC_ALL=C sort)
listed=$(awk '{ $1=""; sub(/^ +/, ""); print }' SHA256SUMS | sed 's|^\./||' | LC_ALL=C sort)
missing=$(LC_ALL=C comm -23 <(printf '%s\n' "$tracked") <(printf '%s\n' "$listed"))
if [ -n "$missing" ]; then
  echo "make-manifest: NOT COVERING $(echo "$missing" | wc -l) tracked file(s) - stage them first:" >&2
  echo "$missing" | head -10 >&2
  exit 3
fi
if sha256sum -c --quiet SHA256SUMS 2>/dev/null; then
  echo "make-manifest: verification clean"
else
  echo "make-manifest: VERIFICATION FAILED" >&2; exit 1
fi
