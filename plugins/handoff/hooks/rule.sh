#!/usr/bin/env bash
# SessionStart: stdout reaches the model. One line that keeps handoffs out of repos. Never fails.
cat >/dev/null 2>&1
echo "Session handoffs go only through the handoff:handoff skill, into ~/.claude/handoffs/. Never write HANDOFF.md or any handoff file into a repo or the cwd, even when another handoff skill is blocked or asked for by name."
exit 0
