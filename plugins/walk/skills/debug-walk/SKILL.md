---
name: debug-walk
description: Debug walkthrough. Runs a failing test or script under a real debugger (mcp-debugger), records the stops around the bug, and shows them as a stepper with the code and the variables that changed at each stop. Optional live stepping.
argument-hint: "<failing test | script + args | symptom> [--live] [--save]"
disable-model-invocation: true
---

# Debug walkthrough

Record a short run of real debugger stops around a bug, then show it as a **trace stepper**: each stop is a step with the code, the line about to run, the variables the previous line changed, and the top of the stack. Default is replay (record, close, render). `--live` steps with the user, one card per stop.

Rendering, the stop → step mapping, prompt formats, the no-widget fallback and `--save`: [../walk/stepper.md](../walk/stepper.md). Read it once per session before the first trace.

Python with pytest is the tested path. Other languages: no test-runner preset; ask the user for the launch command.

## Steps

1. **Preflight.** Stop at the first failure and say why.
   - The `mcp__mcp-debugger__*` tools exist (load them with ToolSearch `select:mcp__mcp-debugger__list_debug_sessions` if they are deferred). If they are missing and `claude mcp list` shows `mcp-debugger` failing, say so and stop. If it is absent, print this and stop (no print-debugging fallback):
     `claude mcp add-json --scope user mcp-debugger '{"type":"stdio","command":"npx","args":["-y","@debugmcp/mcp-debugger@0.27.0","stdio"]}'`, then restart the session.
   - `list_debug_sessions`: close every session it lists (the stdio server belongs to this Claude session, so they are leftovers).
   - Interpreter: the project's `.venv/bin/python`, else `poetry env info -p`/bin/python, else `uv run which python`, else `python3`. `<interp> -c "import debugpy, pytest"` must exit 0; if not, print `<interp> -m pip install debugpy pytest` and stop.
   - Done when you hold an interpreter path and an empty session list.
2. **Hypothesis.** Read the failing test (or the script) and the code it calls. Post one sentence on where reality probably diverges from intent, and the line "recording up to 12 stops", before any breakpoint.
3. **Breakpoints.** At most 2: the last line you trust and the first line you suspect. `create_debug_session` with `language: "python"` and `executablePath: <interp>`, then `set_breakpoint` with absolute `file` paths.
4. **Record** (replay mode).
   - `start_debugging`: a test is `scriptPath: <abs test file>`, `testRunner: "pytest"`, `testTarget: "<abs test file>::<test>"`; a script is `scriptPath` plus `args`.
   - `step_*` answers, and `start_debugging` when it stops, carry `location` and `snapshot`: map them per stepper.md. `continue_execution` answers `state: running` with no stop, and any answer may carry `pending: true` (start, continue or a step): follow either with `wait_for_stop` (timeout ≤ 45000 ms), at most 2 in a row. Still pending: the code you are waiting on was not reached; say so and go to step 5. A server waiting for a request is this case: never send it one yourself; say how to reach it and offer to record again while the user sends it.
   - A step that lands on your second breakpoint answers `stopReason: breakpoint`; that is a normal stop. `verified: false` on a fresh breakpoint is normal before launch.
   - Prefer `step_over`; `step_into` only at the suspect call, never at a library call; `step_out` once the frame is done or when a stop lands outside the repo root (never a step: stepper.md). Stop at 12 stops or once the divergence is shown; reaching the failing assert is not needed.
   - An exception ends the recording: `snapshot.exception` (`{type, message}`) on a step answer, or `lastStop.reason: exception` on a `wait_for_stop` answer (type = `lastStop.text`, message = `lastStop.description`). The exception stop is the last step, on the line it reports (a step answer repeats the raising line); its caption names the type, and the message only when it holds no credential keyword or shape (the vars test; when unsure, name the type only). An ended state (`state: stopped`, `exitCode`) also ends it: the last step's caption names it (outside the root: stepper.md).
   - Each caption says what this stop proved, e.g. "`price` was cut again: the discount ran a second time". Name what changed by its `vars` row; never quote a debugger value (stepper.md, `caption`).
   - Done when you hold ≤ 12 mapped steps and a verdict.
5. **Close.** `close_debug_session` on every path, errors included, then `list_debug_sessions` shows none of yours.
6. **Render.** Build the trace spec (`mode: "trace"`) and render per stepper.md. `SPLIT: size`: narrow the windows to ±5; still `SPLIT`, cut into ordered parts that each build (stepper.md, Build and render step 2); never drop a stop. In chat: the hypothesis (confirmed or not), the verdict, and a suggested fix. Edit nothing unless the user asks.
7. **Live** (`--live` only, instead of 4–6 after the first stop).
   - Number the stops 1, 2, 3, … in the order they arrive. After each stop, render a live card (stepper.md): a one-step trace spec with `stop` = that number and a ±5-line window; the builder writes the step buttons.
   - Map the user's clicks: `debug-walk: step over (stop N)` → `step_over`, `step into (stop N)` → `step_into`, `step out (stop N)` → `step_out`, `continue (stop N)` → `continue_execution` then `wait_for_stop` (as in step 4), `stop (stop N)` → close (step 5). A typed command without `(stop N)` means the current stop.
   - A click whose N is not the current stop is stale (it came from an older card): say so in one line ("that was stop N's card; the session is at stop M"), do not step, and render the current card again.
   - The session ends on an exception (`snapshot.exception`, or `lastStop.reason: exception` after `wait_for_stop`), `state: stopped`/`exitCode`, or 2 pending answers in a row: close it (step 5), and say why under the last card.
   - A click that lands outside the root: `step_out` once; still outside (it left the test or script frame): `continue_execution` + `wait_for_stop`, or end the session as for `exitCode`.
   - The card's gutter and "Explain deeper ↗" buttons send `walk:` prompts: answer them (per /walk:walk step 5; a deeper prompt carries its `file:line`), then render the current card again. The session stays open.
   - Other messages keep the session too when they are about this session: an acknowledgement ("ok", "looks good") gets a one-line reply and no new card (the last card still carries the current stop); a question about the current stop or the code it shows gets an answer, then the current card again. Close the session (step 5) only for an unrelated task or an explicit stop ("stop", "end the session"): close it first, say so in one line, then answer. Unsure whether a message is related: keep the session and ask in one line.
   - A `debug-walk:` click with no live session (stopped, ended, or closed by another message): say the session ended and offer to go live from that step (step 8).
8. **Go live from step k** (after a replay, when the user asks): new session as in step 3, one breakpoint on step k's line (add a `condition` when that line runs in a loop, or it stops at the first pass), `start_debugging`, then step 7.
