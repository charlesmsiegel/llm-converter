# assetdeck

A local web GUI for managing AI coding-assistant assets across repos, global
config directories, and frameworks.

If you use more than one AI coding tool — Claude Code, Kiro (IDE or CLI), OpenAI
Codex — you accumulate skills, subagent definitions, slash commands, hooks, MCP
server configs, and context files (`CLAUDE.md` / `AGENTS.md` / steering) scattered
across every repo and every tool's global directory. assetdeck shows you all of it
in one place and lets you move things around:

- **Inventory** — every asset, every location, at a glance, with drift badges
  showing which copies are identical, which have diverged, and what you copied
  where and when.
- **Copy / move within a framework** — drag a Claude skill from one repo to
  another, or promote it to `~/.claude`. Plain file operations, previewed before
  anything is written.
- **Translate between frameworks** — deterministic, best-effort conversion
  (Claude ↔ Kiro IDE ↔ Kiro CLI ↔ Codex) with a per-field report of what mapped,
  what was preserved, and what was dropped. You review the plan before it writes.

## Status

**Working.** The design lives at
[`docs/superpowers/specs/2026-07-09-assetdeck-design.md`](docs/superpowers/specs/2026-07-09-assetdeck-design.md).

Install:

```
pip install -e .
```

(or `pipx install -e .` for an isolated environment.)

CLI verbs: `assetdeck ls`, `roots`, `cp`, `status`, `adopt`, `translate` — see
`assetdeck <verb> --help` for options.

Web GUI: `assetdeck serve` starts a localhost-only server and opens the
transfer/inventory GUI in your browser (`--port` to override, `--no-browser`
to skip opening a tab). The GUI is a functional skeleton — plan-confirm
dialogs, warnings, and LOSSY notes are wired end-to-end; a dedicated
visual-design pass is deferred.

## Planned shape

- Python package, pip/pipx installable, no Node toolchain, no build step —
  designed to run on locked-down machines.
- `assetdeck serve` starts a localhost-only FastAPI server and opens the GUI in
  your browser.
- Pure-Python core (scanners, per-framework adapters, canonical-IR translators,
  plan-then-execute transfer engine) with the web layer as a thin shell — the
  core doubles as a CLI.
- Every destructive action shows a diff-preview confirm dialog first; git is the
  undo story, and the tool warns when a target isn't under version control.
- Known lossy translation directions are tracked as GitHub issues; translation
  reports link to them.

## Why "llm-converter" in the URL?

The repo predates the name. It'll be renamed `assetdeck` (or whatever sticks).
