# assetdeck

A local web GUI and CLI for managing AI coding-assistant assets across repos,
global config directories, and frameworks.

If you use more than one AI coding tool — Claude Code, Kiro (IDE or CLI), OpenAI
Codex — you accumulate skills, subagent definitions, slash commands, hooks, MCP
server configs, and context files (`CLAUDE.md` / `AGENTS.md` / steering) scattered
across every repo and every tool's global directory. assetdeck shows you all of it
in one place and lets you move things around:

- **Inventory** — every asset, every location, at a glance, with drift badges
  showing which copies are identical, which have diverged, and what you copied
  where and when.
- **Copy / move within a framework** — copy a Claude skill from one repo to
  another, or promote it to `~/.claude`. Plain file operations, previewed before
  anything is written.
- **Translate between frameworks** — deterministic, best-effort conversion
  (Claude ↔ Kiro IDE ↔ Kiro CLI ↔ Codex) with a per-field report of what mapped,
  what was preserved, and what was dropped. You review the plan before it writes.

## Quick start

Requires Python ≥ 3.11.

```
pip install -e .            # or pipx install -e .
assetdeck roots --add C:\Users\you\github
assetdeck ls                # inventory everything
assetdeck serve             # open the GUI
```

Scan folders can also be managed from the GUI itself — the **Folders** button
in the header adds and removes roots without touching the CLI.

## CLI

| Verb | What it does |
| --- | --- |
| `assetdeck roots [--add PATH]` | Show or add scan roots (directories containing your repos) |
| `assetdeck ls [--kind KIND]` | Fresh inventory of every asset across roots + global dirs |
| `assetdeck status [--kind KIND]` | Drift overview: which copies are identical, edited, or untracked |
| `assetdeck cp KIND NAME --from LOC --to LOC [--move] [--yes]` | Copy/move a file-shaped asset (dry-run by default) |
| `assetdeck translate KIND NAME --from LOC --to LOC --to-framework FW [--yes]` | Cross-framework translation with a per-field report |
| `assetdeck adopt KIND NAME --at LOC` | Start tracking an existing hand-made copy as deployed |
| `assetdeck serve [--port N] [--no-browser]` | Launch the localhost GUI |

`LOC` is a repo path or the literal `global`. Every mutating verb prints its
plan — files to be written, warnings, translation notes — and only writes with
`--yes`.

## The GUI

`assetdeck serve` binds to 127.0.0.1 only and opens a two-pane transfer view:
pick a source location and asset, pick a destination, and Copy/Move/Translate.
Every action shows a confirm dialog with the exact file operations, warnings
(overwrites, non-git destinations, Codex trust-gate re-prompts), and
lossy-translation notes before anything touches disk. The Inventory tab shows
the drift matrix with per-instance badges, a detail drawer (content, provenance
history, per-framework export preview), and one-click adopt for untracked
copies.

The GUI is currently a functional skeleton — everything works end-to-end; a
dedicated visual-design pass is planned.

## How translation works

Each asset kind has a canonical intermediate representation (IR); every
framework has readers and writers to/from it (2n converters instead of
n-choose-2). Same-framework round trips are byte-identical. Cross-framework
writes report every field as mapped, transformed, or dropped — drops that match
a known lossy edge carry a `LOSSY-n` tag (the numbered list lives in the spec
§5; each becomes a GitHub issue once this repo is public).

Config-embedded assets (hooks inside `settings.json`, MCP servers inside
`config.toml` / `.mcp.json`) are written by minimal config surgery: parse,
insert exactly one owned key, re-emit. Sibling keys, ordering, and TOML
comments survive byte-for-byte; files that don't parse are refused, never
"fixed".

## Safety model

- **Plan-then-execute everywhere.** Nothing writes without a rendered plan and
  explicit confirmation (`--yes` / the GUI confirm dialog with a token-bound
  two-step API).
- **Verify-before-replace.** Every plan records content hashes of its
  destinations; execution refuses if anything changed since you saw the plan.
- **Journaled rollback.** Overwrites are backed up first; any mid-execution
  failure restores the pre-state (and says so honestly if it can't).
- Git is the undo story for repos; the tool warns when a destination isn't
  under version control.
- The provenance database (`~/.assetdeck/assetdeck.db`) only records what this
  tool wrote — it decorates the inventory and is never trusted over disk.

## Development

```
py -3.14 -m pytest -q      # 255 tests; bare `python` may be an older conda
```

Design spec: [`docs/superpowers/specs/2026-07-09-assetdeck-design.md`](docs/superpowers/specs/2026-07-09-assetdeck-design.md).
Implementation history: the six plan documents under
[`docs/superpowers/plans/`](docs/superpowers/plans/), each ending with an
errata/follow-ups section that doubles as the backlog. Contributor guidance
for AI agents: [`CLAUDE.md`](CLAUDE.md).

## Why "llm-converter" in the URL?

The repo predates the name. It'll be renamed `assetdeck` (or whatever sticks).
