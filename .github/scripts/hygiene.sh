#!/usr/bin/env bash
# Fails on what must never ship in this public repo: personal paths and names, AI attribution
# lines, and token-shaped literals (secret scanners and push protection would flag them).
# The patterns are written so this file never matches itself. Usage: hygiene.sh [repo dir]
cd "${1:-.}" || exit 1
tokens='gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{22,}|glpat-[A-Za-z0-9_-]{16,}|npm_[A-Za-z0-9]{30,}|AIza[0-9A-Za-z_-]{30,}|(AKIA|ASIA)[0-9A-Z]{16}|-----BEGI[N] [A-Z ]*PRIVATE KEY|[rs]k_(live|test)_[0-9A-Za-z]{8,}|sk-live-[0-9A-Za-z-]{4,}|sk-(ant|proj)-[A-Za-z0-9_-]{16,}|xox[abposre]-[0-9A-Za-z-]{8,}|xapp-[0-9]-[A-Za-z0-9-]{10,}|Token [0-9a-f]{40}|eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+'
words='/User[s]/|\bnat[i]\b|Co-Authored-B[y]|Generated wit[h]'
rc=0
if git ls-files -z | xargs -0 grep -nIE "$tokens" --; then echo "::error::token-shaped literal: build it by concatenation at runtime"; rc=1; fi
if git ls-files -z | xargs -0 grep -nIiE "$words" --; then echo "::error::personal path, name or attribution line"; rc=1; fi
if git log --format=%B | grep -nIiE "$words"; then echo "::error::personal name or attribution line in a commit message"; rc=1; fi
[ $rc -eq 0 ] && echo "hygiene ok"
exit $rc
