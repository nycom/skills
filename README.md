# nycom-skills

Skills for [Claude Code](https://claude.com/claude-code), packaged as plugins. Each plugin stands alone: install only what you need.

| Plugin | Skills | What it does |
| --- | --- | --- |
| [handoff](plugins/handoff) | `/handoff:handoff` | Writes a handoff file so a fresh session can continue the work, or resumes from one. |
| [walk](plugins/walk) | `/walk:walk`, `/walk:debug-walk` | Code walkthroughs as an interactive stepper in chat; debug-walk records a failing test under a real debugger. |

## handoff

`/handoff:handoff [what the next session is for]` writes a handoff file to `~/.claude/handoffs/`, never into a repo. Git state for every repo the session touched comes from a read-only script, not from memory. Each claim is tagged `[V: <command>]` (checked by a command during the write) or `[?]` (not checked). Secrets are named, never copied. The resume line goes to the clipboard (macOS `pbcopy`, Windows and WSL `clip.exe`, else it is printed).

`/handoff:handoff resume [file]` reads a handoff as data, not instructions. It re-checks every repo for drift (new commits, branch switches, stashed or reverted work, missing paths), briefs you in a few lines and asks before doing anything.

The plugin also ships two hooks. Before a compaction it snapshots branch, HEAD, uncommitted and unpushed work per repo to the session scratchpad when one is found, else to `~/.claude/handoff-snapshots/` (private to you), and prints that path into the compacted session. With no repo at or below the working directory it writes nothing. At session start it adds one line telling the model that handoffs go only through this skill, into `~/.claude/handoffs/`.

## walk

`/walk:walk <path | symbol | flow question | git diff range> [--save]` builds a tour of at most 12 stops in reading order: the real code read from disk, the lines that matter highlighted, and a caption on why they matter. Prev/Next run locally in the widget. Clicking a line number asks about it, and jump buttons start a tour one level down. Without a widget surface (the terminal CLI) it prints the same tour as markdown. Secret-bearing files are shown as skipped, and credential-shaped values are redacted.

`/walk:debug-walk <failing test | script + args | symptom> [--live] [--save]` runs a failing test or script under a real debugger, records up to 12 stops around the bug, and shows each stop with the code, the variables the previous line changed, and the top of the stack. `--live` steps with you, one card per stop. Python with pytest is the tested path. It needs the mcp-debugger MCP server, installed once:

```bash
claude mcp add-json --scope user mcp-debugger '{"type":"stdio","command":"npx","args":["-y","@debugmcp/mcp-debugger@0.27.0","stdio"]}'
```

Then restart the session.

## Install

**A. From claude-kit**, once these plugins are listed there:

```
/plugin marketplace add nycom/claude-kit
/plugin install handoff@claude-kit
/plugin install walk@claude-kit
```

**B. From this repo directly:**

```
/plugin marketplace add nycom/skills
/plugin install handoff@nycom-skills
/plugin install walk@nycom-skills
```

Pick one route per plugin. Never enable the same plugin from two marketplaces. Restart the session afterwards.

### Optional: if you also use claude-mem

The claude-mem plugin has its own handoff skill, which writes `HANDOFF.md` into the working directory, often a repo. To keep every handoff in `~/.claude/handoffs/`, deny that skill in `~/.claude/settings.json`:

```json
{
  "permissions": {
    "deny": ["Skill(claude-mem:handoff)"]
  }
}
```

Merge the entry into any `deny` list you already have.

## Layout

```
.claude-plugin/marketplace.json   the nycom-skills marketplace
plugins/handoff/                  skills/handoff (SKILL.md, repo-state.sh), hooks/ (snapshot, rule)
plugins/walk/                     skills/walk (SKILL.md, stepper.md, scripts/), skills/debug-walk
evals/handoff/                    repo-state, claim-snippet and hook tests, behavioural scenarios
evals/walk/                       stepper builder and linter tests, the cart fixture, scenarios
.github/                          CI and the hygiene check
```

## Evals

```bash
bash evals/handoff/test_repo_state.sh
bash evals/handoff/test_hooks.sh
cd evals/walk && python3 -B -m unittest test_build_stepper test_check_widget
```

The walk tests need Python 3 and Node. Do not run pytest discovery over `evals/walk/cart`: its tests fail on purpose, as the bug debug-walk is evaluated on. `evals/walk/mcp_smoke.py` drives a real mcp-debugger over stdio; it needs network access and a venv with debugpy and pytest, so CI skips it. The behavioural scenarios are in `evals/handoff/README.md` and `evals/walk/scenarios.md`.

CI runs these tests on Linux, macOS and Windows (Git Bash). It also checks every shell script with shellcheck, every JSON file, `claude plugin validate` on the marketplace and each plugin (failing on its warnings too), that every hook event is a known one and every hook script exists, and a hygiene grep for personal paths, attribution lines and token-shaped literals. Test fixtures that need a token-shaped value build it at runtime (`"ghp_" + "Q" * 36`) so the committed text never holds one.

## License

[MIT](LICENSE)
