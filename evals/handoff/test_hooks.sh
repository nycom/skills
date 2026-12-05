#!/usr/bin/env bash
# shellcheck disable=SC2015  # ok() never fails, so A && ok || no is safe here
# shellcheck disable=SC2012  # ls -l for permission bits: stat flags differ between GNU and BSD
# Tests the handoff plugin's hooks: pipes event JSON through hooks/snapshot.sh and hooks/rule.sh the way
# Claude Code does, with HOME, TMPDIR and the scratchpad root pointed at a throwaway directory.
# Usage: bash evals/handoff/test_hooks.sh   (from anywhere; exits non-zero if anything failed)
set -u
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
SNAP=$ROOT/plugins/handoff/hooks/snapshot.sh
RULE=$ROOT/plugins/handoff/hooks/rule.sh
BASH_BIN=$(command -v bash)
T=$(mktemp -d); trap 'chmod -R u+w "$T" 2>/dev/null; rm -rf "$T"' EXIT
mkdir "$T/home" "$T/tmp" "$T/scratch"
export HOME=$T/home TMPDIR=$T/tmp HANDOFF_SCRATCH_ROOT=$T/scratch
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.com GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.com
FALLBACK=$HOME/.claude/handoff-snapshots
fails=0
ok() { echo "ok   $1"; }
no() { echo "FAIL $1"; fails=$((fails+1)); }
has() { grep -qF -- "$2" <<<"$1" && ok "$3" || { no "$3 (want: $2)"; printf '%s\n' "$1" | sed 's/^/     | /'; }; }
event() { # event <name> <session> [cwd]: the hook input JSON (test paths hold no quotes or backslashes)
  printf '{"session_id":"%s","hook_event_name":"%s","cwd":"%s","trigger":"manual","source":"compact","transcript_path":"%s/t.jsonl"}' \
    "$2" "$1" "${3:-}" "$T"
}
snap() { "$BASH_BIN" "$SNAP"; } # stdin: event JSON; stdout: what reaches the model
# native Windows tools may end lines with CRLF; compare text without it
nocr() { tr -d '\r'; }

git init -q -b main "$T/repo"; git -C "$T/repo" commit -q --allow-empty -m first
echo x > "$T/repo/dirty.txt"

# PreCompact in a repo, no scratchpad: snapshot in the private fallback dir, nothing on stdout
out=$(event PreCompact s1 "$T/repo" | snap)
[ -z "$out" ] && ok "PreCompact prints nothing" || no "PreCompact prints nothing, got: $out"
f=$FALLBACK/s1.md
if [ -s "$f" ]; then
  ok "PreCompact writes $f"
  body=$(nocr <"$f")
  has "$body" "branch: main | HEAD:" "snapshot: branch line"
  has "$body" "dirty.txt" "snapshot: uncommitted file"
  grep -q '^## ' <<<"$body" && ok "snapshot: repo section" || no "snapshot: repo section"
else
  no "PreCompact writes $f"
fi
case "$(uname -s)" in
MINGW*|MSYS*|CYGWIN*) echo "skip permission bits (not enforced on Windows)" ;;
*)
  [ "$(ls -ld "$FALLBACK" | cut -c1-10)" = drwx------ ] && ok "fallback dir is private" || no "fallback dir is private: $(ls -ld "$FALLBACK")"
  [ "$(ls -l "$f" | cut -c1-10)" = -rw------- ] && ok "snapshot file is private" || no "snapshot file is private: $(ls -l "$f")"
  ;;
esac
[ -z "$(ls -A "$TMPDIR")" ] && ok "nothing written under TMPDIR" || no "nothing written under TMPDIR: $(ls -A "$TMPDIR")"

# SessionStart after the compaction prints the path into the model's context
has "$(event SessionStart s1 "$T/repo" | snap | nocr)" "Pre-compaction git snapshot: $f." "SessionStart prints the snapshot path"

# a scratchpad for the session wins over the fallback
pad=$HANDOFF_SCRATCH_ROOT/claude-$(id -u)/proj/s2/scratchpad; mkdir -p "$pad"
event PreCompact s2 "$T/repo" | snap >/dev/null
[ -s "$pad/handoff.md" ] && ok "scratchpad: snapshot written there" || no "scratchpad: snapshot written there"
[ ! -e "$FALLBACK/s2.md" ] && ok "scratchpad: no fallback file" || no "scratchpad: no fallback file"
has "$(event SessionStart s2 "$T/repo" | snap | nocr)" "/s2/scratchpad/handoff.md." "scratchpad: SessionStart prints it"

# detached HEAD names itself
git -C "$T/repo" checkout -q --detach
event PreCompact s3 "$T/repo" | snap >/dev/null
has "$(nocr <"$FALLBACK/s3.md" 2>/dev/null)" "branch: detached | HEAD:" "detached HEAD"
git -C "$T/repo" checkout -q main

# a workspace dir that is not a repo: one section per child repo
mkdir "$T/ws"; git init -q -b main "$T/ws/a"; git init -q -b dev "$T/ws/b"
for r in a b; do git -C "$T/ws/$r" commit -q --allow-empty -m "init $r"; done
event PreCompact s4 "$T/ws" | snap >/dev/null
body=$(nocr <"$FALLBACK/s4.md" 2>/dev/null)
has "$body" "branch: main | HEAD:" "workspace: child repo a"
has "$body" "branch: dev | HEAD:" "workspace: child repo b"

# a plain dir with no child repos: no file at all, and SessionStart stays silent
mkdir "$T/plain"
event PreCompact s5 "$T/plain" | snap >/dev/null
[ ! -e "$FALLBACK/s5.md" ] && ok "no repos: no snapshot file" || no "no repos: no snapshot file"
out=$(event SessionStart s5 "$T/plain" | snap)
[ -z "$out" ] && ok "no repos: SessionStart silent" || no "no repos: SessionStart silent, got: $out"

# a stale file with no repo section (left by an older version) is not announced
mkdir -p "$FALLBACK"; printf '# Pre-compaction snapshot\ncwd: %s\n' "$T/plain" > "$FALLBACK/s6.md"
out=$(event SessionStart s6 "$T/plain" | snap)
[ -z "$out" ] && ok "stale header-only file: SessionStart silent" || no "stale header-only file: SessionStart silent, got: $out"

# jq missing from PATH: the python fallback reads the event. PATH keeps only directories without jq, plus
# wrappers for the commands the hook needs that lived next to jq.
mkdir "$T/shim"
for tool in cat tr id mkdir dirname date head grep git python3 python; do
  p=$(command -v "$tool") || continue
  printf '#!/bin/sh\nexec "%s" "$@"\n' "$p" > "$T/shim/$tool"; chmod +x "$T/shim/$tool"
done
nojq=$T/shim
IFS=: read -ra dirs <<<"$PATH"
for d in "${dirs[@]}"; do
  [ -n "$d" ] && [ ! -e "$d/jq" ] && [ ! -e "$d/jq.exe" ] && nojq=$nojq:$d
done
if PATH=$nojq command -v jq >/dev/null 2>&1; then no "jq hidden from PATH"; else
  event PreCompact s7 "$T/repo" | PATH=$nojq snap >/dev/null
  has "$(nocr <"$FALLBACK/s7.md" 2>/dev/null)" "branch: main | HEAD:" "no jq: PreCompact snapshot via python"
  has "$(event SessionStart s7 "$T/repo" | PATH=$nojq snap | nocr)" "$FALLBACK/s7.md." "no jq: SessionStart via python"
fi

# empty or broken input never fails and prints nothing
for input in '' 'not json' '{}'; do
  out=$(printf '%s' "$input" | snap); rc=$?
  [ $rc -eq 0 ] && [ -z "$out" ] && ok "input '$input': exit 0, silent" || no "input '$input': rc=$rc out=$out"
done

# rule.sh prints its one rule line, whatever the input
for input in '' "$(event SessionStart s1 "$T/repo")"; do
  out=$(printf '%s' "$input" | "$BASH_BIN" "$RULE" | nocr); rc=$?
  [ $rc -eq 0 ] && [ "$(grep -c . <<<"$out")" = 1 ] && grep -qF '/.claude/handoffs/' <<<"$out" \
    && ok "rule.sh: one line (input ${#input} bytes)" || no "rule.sh: rc=$rc out=$out"
done

[ $fails -eq 0 ] && echo "all passed" || { echo "$fails failed"; exit 1; }
