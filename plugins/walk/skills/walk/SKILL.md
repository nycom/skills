---
name: walk
description: Code walkthrough as an interactive stepper in chat, showing the real code at every step with Prev/Next, click-a-line-to-ask, and jump-into buttons. Use when the user says "walk me through this code", "code walkthrough of X", "step through how X works in the code", "tour of this module/diff", or sends a message starting with "walk:" (a click from a stepper).
argument-hint: "<path | symbol | flow question | git diff range> [--save]"
---

# Code walkthrough

A **tour** is ≤ 12 stops in reading order. Each stop shows a real range of code, highlights the lines that matter, and says in a caption why they matter. The user browses the tour locally and clicks to ask; you answer the clicks.

Build, render and fallback rules: [stepper.md](stepper.md). Read it once per session before the first tour.

## Steps

1. **Scope.** Resolve the argument to an entry point: a path, a symbol, a flow question ("how does checkout compute tax"), or a diff.
   - Diff: `git diff <range>` on the checked-out tree. A PR that is not checked out: offer `gh pr checkout <n>` and stop until the user agrees. The builder reads the working tree: if `git status --porcelain` lists a diffed file, say the tour shows the uncommitted version.
   - Done when you hold one entry `file:line` (or the diff's hunk list).
2. **Route.** Order the stops the way a reader should meet them: execution order for a flow, hunk order for a diff (one step per hunk, file by file, top to bottom; range = the hunk's new-side range; `focus` = the added or changed lines; removed lines are named in the caption, since the new side does not have them; a file deleted or renamed away has no new side: name it in a neighbouring step's caption or in chat, never as a step; a hunk with no new-side lines (`+b,0`): name it in a neighbouring step's caption the same way, or make it a step on line b, the line it sits after, with `start` = `end` = b (b = 0: use line 1, or name it in a neighbouring caption)), outline order for a module.
   - Find the path with a graphify graph if `graphify-out/` exists, else serena references if connected, else Grep and Read.
   - Aim for 3–8 stops. More than 30 candidate stops (functions or hunks the flow touches): offer a tour menu of 2–5 named tours (one line each) and wait for the pick.
   - Done when one tour has ≤ 12 ordered stops, each a `file` + `start..end` (≤ 24 rows, or elided) + `focus`.
3. **Spec.** Write the spec JSON (shape in stepper.md) to the session scratchpad. Captions say what to notice and why it matters; jumps name the calls worth diving into. Done when `build_stepper.py` exits 0. Exit 2 (`SPLIT:`): split or elide as it says.
4. **Render.** Pass the builder's stdout to `show_widget` byte for byte. In the reply: a 2–4 line overview and the step titles. No `show_widget` available: the `--markdown` fallback in stepper.md. `--save`: per stepper.md, then `check_widget.py --root`, which must print `OK`.
5. **Follow-ups**, one per message the user sends:
   - `walk: explain <file>:<line> (step k)`: re-read that line from disk. A secret-bearing file (stepper.md list, by name, symlink target or resolved path): never quote it; say it is skipped as secret-bearing. If it no longer matches the tour, say the file changed. Answer in chat with the line quoted and its role in the step, then the surrounding lines it depends on. No new widget.
   - `walk: go deeper on step k (<file>:<line>)`: a new tour (same steps 2–4) starting at that `file:line`, one level down. Go by `file:line`, not k: the click can come from an older tour or a live debug card.
   - A jump prompt (`walk: jump into <symbol>`): a new tour starting at that symbol.
