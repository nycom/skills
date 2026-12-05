#!/usr/bin/env bash
# shellcheck disable=SC2015  # ok() never fails, so A && ok || no is safe here
# Tests the handoff skill's repo-state.sh and the claim snippet in its SKILL.md, in throwaway repos.
# Usage: bash evals/handoff/test_repo_state.sh   (from anywhere; exits non-zero on the first failure)
set -u
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
SKILL=$ROOT/plugins/handoff/skills/handoff
STATE=$SKILL/repo-state.sh
T=$(mktemp -d); trap 'chmod -R u+w "$T" 2>/dev/null; rm -rf "$T"' EXIT
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.com GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.com
fails=0
ok() { echo "ok   $1"; }
no() { echo "FAIL $1"; fails=$((fails+1)); }
has() { grep -qF -- "$2" <<<"$1" && ok "$3" || { no "$3 (want: $2)"; printf '%s\n' "$1" | sed 's/^/     | /'; }; }

# upstream with one unpushed commit
git init -q --bare "$T/remote.git"
git init -q -b main "$T/up"; git -C "$T/up" commit -q --allow-empty -m one
git -C "$T/up" remote add origin "$T/remote.git"; git -C "$T/up" push -q -u origin main 2>/dev/null
git -C "$T/up" commit -q --allow-empty -m two
out=$(bash "$STATE" "$T/up")
has "$out" "unpushed: 1" "upstream: 1 unpushed"
has "$out" "branch: main" "upstream: branch"
has "$out" "two" "upstream: unpushed commit listed"

# no upstream
git init -q -b main "$T/noup"; git -C "$T/noup" commit -q --allow-empty -m one
has "$(bash "$STATE" "$T/noup")" "unpushed: no-upstream" "no upstream"

# not a repo, missing path
mkdir "$T/plain"
has "$(bash "$STATE" "$T/plain")" "not a repo" "plain dir"
has "$(bash "$STATE" "$T/nope")" "missing: path does not exist" "missing path"

# a stash changes the diff hash while branch and sha stay equal
r=$T/stash; git init -q -b main "$r"; echo a > "$r/f"; git -C "$r" add f; git -C "$r" commit -q -m one
echo b >> "$r/f"
before=$(bash "$STATE" "$r"); git -C "$r" stash -q; after=$(bash "$STATE" "$r")
field() { grep -o "$1: [^|]*" <<<"$2" | head -1; }
[ "$(field branch "$before")" = "$(field branch "$after")" ] && ok "stash: branch equal" || no "stash: branch equal"
[ "$(field head "$before")" = "$(field head "$after")" ] && ok "stash: head equal" || no "stash: head equal"
[ "$(field diff "$before")" != "$(field diff "$after")" ] && ok "stash: diff hash changed" || no "stash: diff hash changed"
has "$after" "stashes: 1" "stash: counted"

# the diff hash is 8 hex chars on a dirty repo and follows the diff, not only the dirty count,
# with shasum absent (Fedora, Arch, Alpine ship none): a stub that fails like a missing command
mkdir "$T/bin"; printf '#!/bin/sh\nexit 127\n' > "$T/bin/shasum"; chmod +x "$T/bin/shasum"
echo c >> "$r/f"; one=$(field diff "$(PATH="$T/bin:$PATH" bash "$STATE" "$r")")
echo d >> "$r/f"; two=$(field diff "$(PATH="$T/bin:$PATH" bash "$STATE" "$r")")
grep -qE '^diff: [0-9a-f]{8} $' <<<"$one" && ok "diff hash: 8 hex chars ($one)" || no "diff hash: 8 hex chars, got '$one'"
[ "$one" != "$two" ] && ok "diff hash: changes with the diff at the same dirty count" || no "diff hash: unchanged ($one)"
git -C "$r" checkout -q -- f

# detached HEAD names itself instead of printing an empty branch
git -C "$r" checkout -q --detach
has "$(bash "$STATE" "$r")" "branch: detached |" "detached HEAD"

# the claim snippet from SKILL.md, step 1, pointed at a temp dir instead of ~/.claude/handoffs
snippet=$(awk '/\*\*Claim the file\*\*/{f=1;next} f&&/```bash/{g=1;next} g&&/```/{exit} g' "$SKILL/SKILL.md" | tr -d '\r')
[ -n "$snippet" ] && ok "snippet found in SKILL.md" || no "snippet found in SKILL.md"
claim() { # claim <dir> <slug>
  local s=${snippet//\~\/.claude\/handoffs/$1}; s=${s//<short slug>/$2}; bash -c "$s"
}
H=$T/handoffs
a=$(claim "$H" same); b=$(claim "$H" same); c=$(claim "$H" same)
n=$(printf '%s\n%s\n%s\n' "$a" "$b" "$c" | sort -u | grep -c .)
[ "$n" = 3 ] && ok "same name 3x: 3 distinct files" || no "same name 3x: got $n distinct ($a $b $c)"
for x in "$a" "$b" "$c"; do [ -f "$x" ] && [ ! -s "$x" ] || no "claimed file exists and is empty: $x"; done
p=$(claim "$H" 'Feat/Auth: fix!')
case "$p" in *-feat-auth-fix.md) ok "slug sanitized ($(basename "$p"))";; *) no "slug sanitized: $p";; esac
mkdir "$T/ro"; chmod 555 "$T/ro"
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) ro_skip="not enforced on Windows" ;; *) ro_skip="running as root" ;; esac
if [ -w "$T/ro" ] || [ "$ro_skip" = "not enforced on Windows" ]; then echo "skip unwritable dir ($ro_skip)"; else
  err=$(claim "$T/ro" x 2>&1 >/dev/null); rc=$?
  [ $rc -ne 0 ] && grep -q "cannot claim" <<<"$err" && ok "unwritable dir stops with 'cannot claim'" || no "unwritable dir: rc=$rc err=$err"
fi

[ $fails -eq 0 ] && echo "all passed" || { echo "$fails failed"; exit 1; }
