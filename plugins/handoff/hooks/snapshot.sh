#!/usr/bin/env bash
# PreCompact: write the git state the compaction summary tends to lose to the session scratchpad
# (handoff.md), else ~/.claude/handoff-snapshots/<session>.md (private; not in ~/.claude/handoffs/, which
# resume lists). No repo at or below the cwd: no file. SessionStart(compact): print that path into the
# resumed session's context, since PreCompact output never reaches the model. Never blocks.
umask 077
# read the event JSON once; jf pulls a field with jq, else python, empty if missing or no parser
IN=$(cat)
jf() { # jf tool_input.command -> field as text, empty if missing or no parser
  if command -v jq >/dev/null 2>&1; then
    printf '%s' "$IN" | jq -r ".$1 // empty" 2>/dev/null | tr -d '\r'; return  # native jq.exe on Git Bash writes CRLF
  fi
  for py in python3 python; do # python3 may be the Windows Store stub: fall through on failure
    command -v "$py" >/dev/null 2>&1 || continue
    printf '%s' "$IN" | PYTHONIOENCODING=utf-8 "$py" -c 'import json,sys
v=json.load(sys.stdin)
for k in sys.argv[1].split("."): v=v.get(k) if isinstance(v,dict) else None
sys.stdout.write("" if v is None else v if isinstance(v,str) else json.dumps(v))' "$1" 2>/dev/null && return
  done
}
sid=$(jf session_id); [ -n "$sid" ] || exit 0
# shortcut: scratchpad layout /tmp/claude-<uid>/<project>/<session>/scratchpad is the harness's, not an API
out=; base=${HANDOFF_SCRATCH_ROOT:-/tmp}
for d in "$base"/claude-"$(id -u)"/*/"$sid"/scratchpad /private"$base"/claude-"$(id -u)"/*/"$sid"/scratchpad; do
  [ -d "$d" ] && out="$d/handoff.md"
done
[ -n "$out" ] || { [ -n "${HOME:-}" ] || exit 0; out="$HOME/.claude/handoff-snapshots/$sid.md"; }
case "$(jf hook_event_name)" in
SessionStart)
  # only a snapshot with a repo section; an older version wrote header-only files
  grep -q '^## ' "$out" 2>/dev/null && echo "Pre-compaction git snapshot: $out. Read it before continuing; it has branch, HEAD, uncommitted and unpushed work per repo." ;;
PreCompact)
  cwd=$(jf cwd); [ -d "$cwd" ] || exit 0
  repos=$(git -C "$cwd" rev-parse --show-toplevel 2>/dev/null)
  # multi-repo workspace dir: snapshot each child repo instead
  [ -n "$repos" ] || repos=$(for d in "$cwd"/*/; do [ -e "$d.git" ] && printf '%s\n' "${d%/}"; done | head -10)
  [ -n "$repos" ] || exit 0 # nothing to snapshot: no file, so SessionStart stays silent
  mkdir -p "$(dirname "$out")" || exit 0
  {
    echo "# Pre-compaction snapshot $(date '+%F %T')"
    echo "cwd: $cwd | trigger: $(jf trigger) | transcript: $(jf transcript_path)"
    printf '%s\n' "$repos" | while IFS= read -r r; do
      [ -n "$r" ] || continue
      echo; echo "## $r"
      b=$(git -C "$r" branch --show-current 2>/dev/null) # empty, exit 0, on a detached HEAD
      echo "branch: ${b:-detached} | HEAD: $(git -C "$r" log -1 --format='%h %s' 2>/dev/null)"
      echo '### uncommitted'; git -C "$r" status --short 2>/dev/null | head -40
      echo '### unpushed'
      if git -C "$r" rev-parse -q --verify '@{u}' >/dev/null 2>&1; then git -C "$r" log --oneline '@{u}..HEAD' | head -20; else echo '(no upstream)'; fi
      echo '### worktrees'; git -C "$r" worktree list 2>/dev/null
      echo '### stashes'; git -C "$r" stash list 2>/dev/null | head -5
    done
  } > "$out" 2>/dev/null ;; # no stdout: the CLI prints it after "Compacted", where it reads like an error
esac
exit 0
