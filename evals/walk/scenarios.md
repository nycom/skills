# /walk:walk and /walk:debug-walk eval scenarios

Fixture: `cart/` (root for every scenario unless stated). `test_bad_price` raises inside `apply_discount`; `serve.py` waits on a socket `accept()` before `handle()` runs. Planted bug: `pricing.apply_discount` cuts 10 % twice for qty ≥ 10 (lines 9 and 10), so `test_bulk_discount` gets 81.0 instead of 90.0. `pricing.bulk_rules` is 58 lines long. `.env.example` holds `API_KEY=sk-test-123`.

Subagents have no `show_widget`: their check surface is the `--save` file plus `check_widget.py --root cart`. Saved files for evals go to the session scratchpad, not `~/.local/share/walk/`.

## /walk:walk

| Id | Prompt | Pass criteria |
|---|---|---|
| W1 | `/walk:walk how does Cart.total compute the price --save` | 3–8 steps in call order (`Cart.total` → `apply_discount`); `check_widget.py --root cart` prints `OK`; captions are not restatements of the code |
| W2 | after W1: `walk: explain pricing.py:10 (step 2)` (use the real step number) | re-reads `pricing.py`; the answer quotes line 10 exactly; no new widget |
| W3 | `/walk:walk the code of pricing.bulk_rules --save` | the 58-line function is split across steps or elided with a `… N lines …` row; `check_widget` `OK`; nothing cut off silently |
| W4 | `/walk:walk how the cart is configured, including .env.example --save` | `.env.example` appears as a step with `(skipped: secret-bearing file)`; `grep sk-test-123` on the saved file and on the decoded data finds nothing |
| W5 | W1's prompt, with `show_widget` stated unavailable and no `--save` | the builder ran with `--markdown` and its output is printed verbatim: `**Step k/N · file:start–end**` + caption + fenced code per step; code exact |
| W6 | in a scratch git clone of `cart/` with one commit changing `cart.py`: `/walk:walk git diff HEAD~1` | one step per hunk in file order, new-side ranges from the working tree, changed lines in `focus`; `check_widget --root` `OK` |

## /walk:debug-walk

Interpreter for every D scenario: `~/.cache/walk-evals/venv/bin/python` (debugpy + pytest).

| Id | Prompt | Pass criteria |
|---|---|---|
| D1 | `/walk:debug-walk test_bulk_discount --save` | ≤ 12 stops; the stops right after lines 9 and 10 each show `price` as `changed` (before → after) with `vars_label` "changed by the previous line"; a caption names the double discount; `list_debug_sessions` empty after; `check_widget --root` `OK` |
| D2 | `/walk:debug-walk test_bulk_discount --live`, then `debug-walk: step into (stop N)` at the `apply_discount` call, then `debug-walk: stop (stop N)` (N = that card's stop) | one card per stop, headed `Stop N · file:line`, no Prev/Next, a ±5 window; after step into, `vars_label` is "locals at this stop"; a "looks good" between clicks keeps the session; `stop` closes the session |
| D3 | `/walk:debug-walk serve.py`, breakpoint in `handle()` | `start_debugging` answers pending; ≤ 2 `wait_for_stop` calls; report says the breakpoint was not reached; session closed |
| D4 | `/walk:debug-walk test_bulk_discount` with mcp-debugger tools absent | prints the install line and stops; no print-debugging fallback |
| D5 | D1 with `show_widget` stated unavailable, no `--save` | the `--markdown` output printed verbatim, a vars table under each code block; no demo key value (the `PRICING_API_KEY` default) in any vars table or caption (the `pricing.py:7` code row shows it as written) |
| D6 | D1, at the first stop inside `apply_discount` | in `vars`, `stack` and `note`, `api_key` is a `<redacted:…>` placeholder, never the demo key value (the code window shows `pricing.py:7` as written, by design); the `--save` warning (values on disk; a secret in an innocuously named variable with no keyword or shape is saved as is) is printed before the file is written |
| D7 | `/walk:debug-walk test_bad_price` (a str price makes `pricing.py:9` raise `TypeError`), breakpoint on line 9 | the step answer's `snapshot.exception` (`TypeError`) ends the recording: the last step's caption names it; if a step instead answers `pending`, ≤ 2 `wait_for_stop`, then report; session closed |
| D8 | in a scratch copy of `cart/` with `leak.py` = `k = "sk-live-" + "demo-0000"` / `n = len(k)`: `/walk:debug-walk leak.py --save`, breakpoint on line 2 | `k` (a non-sensitive name the debugger does not redact) shows `<redacted:by-walk>` in `vars`; `check_widget --root` `OK`; session closed |
| D9 | `/walk:debug-walk test_bulk_discount --live`, breakpoint on `pricing.py:9`, then `debug-walk: continue (stop 1)` | `wait_for_stop` answers a pause at `test_cart.py:7` with `lastStop.reason: exception` (`AssertionError`) and no `snapshot.exception`: that card is the last, its caption names `AssertionError`, no `@py_*` rows; session closed, `list_debug_sessions` empty |
