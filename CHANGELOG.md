# Changelog

What each plugin version changed, newest first.

## handoff 0.1.0 (2026-12-05)

- First release as a plugin. The skill is `/handoff:handoff`; its resume line is `/handoff:handoff resume <file>`.
- `repo-state.sh` is called from the skill's own directory instead of a fixed path under the user's config.
- The resume line goes to the clipboard with `pbcopy` on macOS, `clip.exe` on Windows and WSL, and is printed elsewhere.
- Hooks ship with the plugin: a pre-compaction git snapshot (PreCompact, re-printed on SessionStart after a compaction) and a one-line SessionStart rule that keeps handoff files out of repos.

## walk 0.1.0 (2026-12-05)

- First release as a plugin, with two skills: `/walk:walk` and `/walk:debug-walk`.
- `stepper.md` calls `build_stepper.py` and `check_widget.py` from the skill's own directory instead of a fixed path under the user's config.
- debug-walk keeps its `claude mcp add-json` install line for mcp-debugger; the plugin ships no MCP config.
- The evals moved to `evals/walk/` at the repo root, outside what ships. Token-shaped test values are built at runtime so the committed text holds none.
