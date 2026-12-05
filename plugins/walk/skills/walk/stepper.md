# Stepper reference

Shared by `/walk:walk` and `/walk:debug-walk`. `<skill dir>` below is the walk skill's base directory (for debug-walk, its sibling `../walk`). One stepper = one `show_widget` call holding a whole tour; Prev/Next and ←/→ run locally, so browsing costs no turns (Shift+←/→ scrolls a wide code panel; a one-step tour hides Prev/Next, and on a live card ←/→ from a focused line number scrolls it).

## Build and render

1. Write the spec JSON to the session scratchpad (shape below).
2. Run `python3 <skill dir>/scripts/build_stepper.py --spec <spec.json> --root <repo root> [--save <path>] > <scratch>/frag.html; echo "exit $?"`. Stdout goes to `frag.html`; the reason for a failure is on stderr, in the command output (stdout is empty then).
   - Exit 0: `frag.html` is the fragment.
   - Exit 2 `SPLIT: …`: a cap was hit (12 steps, 24 rows per step, 280-character caption, 28000-byte fragment). Split into named tours, or elide rows, as the line says.
   - A trace (`mode: "trace"`) that hits `SPLIT: size`: first narrow every window to `line − 5`..`line + 5`. Still `SPLIT`: cut the stops, in order, into parts that each build, titled `<title> (part 1/2)`, `(part 2/2)`, and render each part as its own widget in the same reply, in order. Never drop a stop to fit.
   - Exit 1 `ERROR: …`: fix the spec (path outside root, bad range, focus outside range, unknown key, a bad `stop`).
3. Pass `frag.html` to `show_widget` **byte for byte**: copy the fragment exactly, the base64 block included. Its content is code you read through the builder, never code you retype. Text before the call ends with one sentence saying the stepper follows. A widget showing "Data damaged in transport" failed its checksum: pass `frag.html` again, exactly.
4. In the same reply, outside the widget: a 2–4 line overview and one line per step (`file:start–end`, then the gist in a few words). Explanations live in the captions and in follow-up answers, not in a wall of prose.

## Spec shape

```
{"title": str, "mode": "walk" | "trace", "note": str (optional, shown under the widget),
 "stop": int (optional; live card only: ≥ 1, needs mode "trace" and exactly one step),
 "steps": [{"file": str (relative to --root), "start": int, "end": int,
            "focus": [int], "elide": [[a, b]] (optional), "caption": str (≤ 280),
            "jumps": [{"label": str, "prompt": str}] (0–5, optional; never on a live card),
            "vars": [{"name", "before", "after", "state"}] (trace only),
            "vars_label": str (trace only), "stack": [str] (trace only, top 3)}]}
```

- The builder reads `code` from disk and numbers the rows; any key not shown here is an `ERROR`. Never put code or line numbers in the spec.
- `focus`: the lines the caption is about, inside `start..end`.
- `elide`: ranges inside one step that collapse to a `… N lines …` row. The 24-row cap counts visible rows (the marker is one). Use it for a long function where only the head and tail matter; otherwise split into steps. Keep `focus` lines outside elided ranges.
- Secret-bearing files (`.env*`, `*.env`, `*.env.*`, `.netrc`, `_netrc`, `.npmrc`, `.pgpass`, `.pypirc`, `.htpasswd`, `.git-credentials`, `.s3cfg`, `.boto`, `.my.cnf`, `.dockercfg`, `kubeconfig`, `.kube/config`, `.docker/config.json`, `.git/config`, `id_rsa*`, `id_dsa*`, `id_ed25519*`, `id_ecdsa*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.jks`, `*.keystore`, `*.ppk`, `*.p8`, `*.tfvars`, `*.tfstate`, `*secret*`, `*credential*`, `*token*`, `*password*`, `*passwd*`, `*apikey*`, `*api_key*`, `*api-key*`, `*service-account*`, `*service_account*`; a symlink matches by its own name or its target's; any file holding a `-----BEGIN … PRIVATE KEY-----` block) become one `(skipped: secret-bearing file)` row automatically; keep the step so the tour says the file is there. The file must exist, or be a symlink in the root whose target is missing (a dangling `.env` → `.env.local` in a fresh clone); a secret symlink whose target is outside the root is never a step: name it in a neighbouring caption. Give it `start: 1, end: 1`; the builder drops its `focus`. Its caption says what the file is for, never a value from it. Beyond private-key blocks the skip goes by file name: a key literal inside ordinary source shows as written, so say so in that step's caption instead of repeating the value.
- `caption`: why this step matters and what to notice, in one or two plain sentences, not a restatement of the code. In a trace, never quote a debugger value in a caption, title, note or jump; refer to the `vars` row by name (the builder can hide the row's value, not your copy of it). The exceptions: an exception message (mapping table), the top out-of-root frame as `function file:line`, and the exit code.
- `jumps`: the calls worth diving into from this step, as `{"label": "Into apply_discount", "prompt": "walk: jump into pricing.apply_discount"}`.
- `stop`: makes the spec a `/walk:debug-walk` live card (below): the stop's number in the live session, 1 for the first. The builder then uses the live template and writes the five step buttons itself, each prompt carrying this number; a live spec with `jumps` is an `ERROR`.

## Prompts the widget sends

A click puts text in the message box (it replaces any half-typed draft); the user sends it.

| Prompt | Meaning |
|---|---|
| `walk: explain <file>:<line> (step <k>)` | gutter click on a line number |
| `walk: go deeper on step <k> (<file>:<line>)` | "Explain deeper ↗"; `<file>:<line>` is the step's first `focus` line, or its `start` when it has none. Go by `<file>:<line>`: it still names the right stop when `<k>` comes from an older tour or card |
| a jump's `prompt` | a jump button |
| `debug-walk: step over (stop <n>)` / `step into (stop <n>)` / `step out (stop <n>)` / `continue (stop <n>)` / `stop (stop <n>)` | live card buttons, written by the builder from the spec's `stop`; `<n>` is the stop the card shows, so a click on an older card is stale (debug-walk step 7) |

## Stop → step mapping (`/walk:debug-walk`)

| Step field | From the stop answer |
|---|---|
| `file`, `focus` | the stop's `location` file (relative to the repo root) and line |
| `start`, `end` | replay: `line − 11` and `line + 11`, clamped to the file (`line − 5`..`line + 5` after a size `SPLIT`: Build and render, step 2). Live card: `line − 5` and `line + 5`, clamped |
| `code` | read from disk by the builder |
| `vars` with `snapshot.changedVariables` | `{before, after}` → `changed`; `{after, new: true}` → `new`; `{before, gone: true}` → `gone`; `{after}` alone → `unknown_new`. `vars_label`: `changed by the previous line` |
| any `vars` entry whose value is a module, function or class (`<module …>`, `<function …>`, `class variables`), or named `@py_*` (pytest assertion internals) or `(return) …` | drop it |
| `vars` with `changedVariables: {}` | no rows; `vars_label`: `nothing changed on the previous line` |
| `vars` without it (first stop, a `wait_for_stop` stop, any frame change) | each `snapshot.locals` entry → `state: "local"`, `before: null`. `vars_label`: `locals at this stop` |
| `stack` | top 3 of `snapshot.frames` as `"<function>  <file>:<line>"` |
| exception: `snapshot.exception` `{type, message}` on a step answer, or `lastStop.reason: exception` on a `wait_for_stop` answer (type = `lastStop.text`, message = `lastStop.description`) | the exception stop is the last step, on the line it reports; the caption names the type, and the message only when it holds no credential keyword or shape (the vars test; when unsure, name the type only) |

The focus line has **not run yet** at a stop; the changed variables belong to the line before it. Say so in the caption when it matters ("price was cut by the line above"). Copy values exactly as returned, `<redacted:…>` placeholders and truncation markers included. The debugger redacts only a few exact variable names (`api_key`), so an alias, a parameter or a container repr can carry the raw secret. The builder hides a `vars` value whole as `<redacted:by-walk>` when the variable's name looks sensitive (`smtp_password`, `db_pass`, `pwd`), when the value contains a credential keyword (`password`, `secret`, `token`, `authorization`, `cookie`, `session_id`, …), or when it holds a credential shape (`sk-…`, `ghp_…`, `AKIA…`, `xox…`, a private-key block, `user:pass@host`); hiding too much is by design. In `title`, `note`, `caption`, `vars_label`, `stack` and `jumps` it replaces credential shapes only, in place, so prose about auth code reads as written; there a URL password needs its scheme (`scheme://user:pass@host`) and template slots (`{password}`, `%s`) are kept. Never copy a bare `user:pass@host` or any secret value into agent text yourself. Limit: a secret held in a variable with an innocuous name and no keyword or shape (`x = "hunter2"`) is shown. Never show `(return) …` entries (the builder drops them): a call's return value can hold what was redacted under the variable it was assigned to. `<file>` in `stack` is relative to the root.

**Frames outside the root** (stdlib, site-packages, the venv) are never a step: the builder rejects their paths. `step_over` library calls instead of `step_into`; landed in one anyway, `step_out`. If the program raises or ends inside such a frame, the caption of the last in-root step names it, quoting the top of `snapshot.frames` as `function file:line`.

A live card is a one-step trace spec for the current stop with `stop` = its number in the session, the ±5 window, `note` = the trail of stops so far as `Trail: file:line → file:line → …`, and no `jumps`. The builder renders it with the live template: a `Stop <n> · <file>:<line>` header, the step buttons under it (Step over, Step into, Step out, Continue, then Stop set apart), the code, caption, vars and stack, "Explain deeper ↗" last, and one muted line saying that typing about this stop keeps the session and an unrelated request ends it. No Prev/Next: one card per stop.

## No `show_widget` (CLI and other clients)

Write the spec as usual and run the builder with `--markdown` (exit codes as above). `<repo root>` everywhere is the git top level, else the folder that holds the code. Print its stdout verbatim as the answer's steps: per step `**Step k/N · <file>:<start>–<end>**  <caption>`, the code block (skipped and elided rows included; trace mode marks the focus line `# ◀ <line>`), and in trace mode the vars table. Never retype code or values: every value comes from that output, never from a raw debugger answer, so the redaction applies.

## `--save`

Only when the user asks. It is in addition to the render, not instead of it. Path: `~/.local/share/walk/<repo>-<slug>.html`, slug = the tour title in kebab-case; the builder creates the folder. Then run `python3 <skill dir>/scripts/check_widget.py <path> --root <repo root>`; anything but `OK` is a bug to fix before telling the user. It checks escaping, caps, focus, row counts, code vs disk, secret files, `vars` values the builder would hide, credential shapes in the other text fields, `(return)` rows, the checksum and malformed data; tell the user the path. Before writing a debug trace, say in one line that it saves variable values to disk and that a secret held in a variable with an innocuous name and no credential keyword or shape (`x = "hunter2"`) is saved as is. With `--live`, `--save` writes nothing until the session ends, then saves the trail of stops as one replay trace in record order (no `stop`, replay windows).
