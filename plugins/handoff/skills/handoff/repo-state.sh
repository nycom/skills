#!/usr/bin/env bash
# Read-only git state per repo, shared by handoff Write (header) and Resume (drift check).
# Usage: repo-state.sh <absolute repo path>...
for r in "$@"; do
  echo "## $r"
  [ -d "$r" ] || { echo "missing: path does not exist"; continue; }
  git -C "$r" rev-parse --git-dir >/dev/null 2>&1 || { echo "not a repo"; continue; }
  b=$(git -C "$r" branch --show-current 2>/dev/null)  # empty, exit 0, on a detached HEAD
  echo "branch: ${b:-detached} | head: $(git -C "$r" log -1 --format='%h %s' 2>/dev/null)"
  # diff hash catches uncommitted work that was stashed or reverted while branch/sha stayed the same;
  # git hash-object, since shasum is missing on some distros (Fedora, Arch, Alpine)
  echo "dirty: $(git -C "$r" status --porcelain | wc -l | tr -d ' ') | diff: $(git -C "$r" diff HEAD 2>/dev/null | git hash-object --stdin | cut -c1-8) | stashes: $(git -C "$r" stash list | wc -l | tr -d ' ')"
  if git -C "$r" rev-parse -q --verify '@{u}' >/dev/null 2>&1; then
    echo "unpushed: $(git -C "$r" rev-list --count '@{u}..HEAD')"
    git -C "$r" log --oneline '@{u}..HEAD' | head -10
  else
    echo "unpushed: no-upstream"
  fi
  git -C "$r" status --short | head -30
  git -C "$r" worktree list | sed 1d
done
