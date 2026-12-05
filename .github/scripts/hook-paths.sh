#!/usr/bin/env bash
# Checks every plugins/*/hooks/hooks.json for what claude plugin validate lets through: an unknown event name
# (a warning, exit 0, the hook never runs) and a ${CLAUDE_PLUGIN_ROOT}/... script that is missing, or neither
# executable nor run via bash/sh. Needs jq. Usage: hook-paths.sh [repo dir]
cd "${1:-.}" || exit 1
# Claude Code hook events, all accepted by the pinned CLI's validator
events=' PreToolUse PostToolUse PostToolUseFailure PermissionRequest Notification UserPromptSubmit Stop SubagentStart SubagentStop PreCompact PostCompact SessionStart SessionEnd '
rc=0
n=0
for f in plugins/*/hooks/hooks.json; do
  [ -f "$f" ] || continue
  root=${f%/hooks/hooks.json}
  n=$((n+1))
  keys=$(jq -r '.hooks | keys[]' "$f") || { echo "::error file=$f::cannot read the hooks object"; rc=1; continue; }
  keys=$(tr -d '\r' <<<"$keys")
  for e in $keys; do
    case "$events" in *" $e "*) ;; *) echo "::error file=$f::unknown hook event: $e"; rc=1 ;; esac
  done
  while IFS= read -r cmd; do
    [ -n "$cmd" ] || continue
    paths=$(grep -oE '\$\{?CLAUDE_PLUGIN_ROOT\}?/[^" ]+' <<<"$cmd" | sed -E 's/^\$\{?CLAUDE_PLUGIN_ROOT\}?\///')
    for p in $paths; do
      if [ ! -f "$root/$p" ]; then
        echo "::error file=$f::missing hook script: $root/$p (in: $cmd)"; rc=1
      elif [ ! -x "$root/$p" ] && ! grep -qE '^(bash|sh) ' <<<"$cmd"; then
        echo "::error file=$f::hook script is not executable and not run via bash: $root/$p"; rc=1
      fi
    done
  done < <(jq -r '.hooks[][] | .hooks[]? | .command // empty' "$f" | tr -d '\r')
done
[ $n -gt 0 ] || { echo "::error::no plugins/*/hooks/hooks.json found"; exit 1; }
[ $rc -eq 0 ] && echo "hook paths ok ($n hooks.json)"
exit $rc
