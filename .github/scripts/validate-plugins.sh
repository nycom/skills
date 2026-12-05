#!/usr/bin/env bash
# Runs claude plugin validate on the marketplace and every plugin. It fails on errors and also on what
# validate reports but still exits 0 for: validator warnings (an unknown hook event is one), TypeScript
# errors, and plugin directory findings other than the allowlisted ones. Usage: validate-plugins.sh [repo dir]
cd "${1:-.}" || exit 1
# ICON_MISSING: no plugin ships an icon yet; it only matters for a plugin directory listing
allowed='ICON_MISSING'
rc=0
for p in . plugins/*/; do
  out=$(claude plugin validate "$p" 2>&1) || { echo "$out"; echo "::error::$p: claude plugin validate failed"; rc=1; continue; }
  echo "$out"
  bad=$(
    grep -E 'error TS|⚠ Found [0-9]+ warnings?:|✘|passed with warnings' <<<"$out"
    grep -oE '\([A-Z][A-Z0-9_]+\)' <<<"$out" | tr -d '()' | grep -vxE "$allowed"
  )
  if [ -n "$bad" ]; then
    echo "::error::$p: claude plugin validate reports: $(tr '\n' ' ' <<<"$bad")"
    rc=1
  fi
done
[ $rc -eq 0 ] && echo "validate ok"
exit $rc
