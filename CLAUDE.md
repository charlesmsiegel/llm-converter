# assetdeck — guidance for Claude

assetdeck is a local web GUI (Python/FastAPI backend, no-build vanilla-JS
frontend) that inventories, copies, moves, and deterministically translates AI
assistant assets (skills, agents, commands, hooks, MCP configs, context files)
across repos, globals, and four frameworks: `claude`, `kiro-ide`, `kiro-cli`,
`codex`.

**The design spec is the source of truth:**
`docs/superpowers/specs/2026-07-09-assetdeck-design.md`. Read it before
architectural work. If implementation needs to deviate, update the spec in the
same change.

## Non-negotiable invariants

- **Adapters own all framework knowledge.** No path, file format, or framework
  quirk outside `assetdeck/core/adapters/`.
- **Plan-then-execute.** Every mutation produces a `Plan` object first; execution
  is a separate, journaled, rollback-capable step. No write without a plan.
- **Config surgery is minimal and round-trip-safe.** tomlkit for TOML, targeted
  edits for JSON. Never regenerate someone's config file wholesale; touch only
  keys the tool owns. Refuse to edit files that don't parse.
- **Inventory is never persisted** — always scanned fresh from disk. SQLite
  (`~/.assetdeck/`) records only what *this tool* wrote (provenance); it
  decorates inventory and is never trusted over disk.
- **Intra-framework copies bypass the IR** — pure file copy, no reserialization.
- **Round-trip identity:** `from_ir(to_ir(x)) == x` must hold per framework ×
  kind. Add/keep tests proving it.
- **Purely deterministic translation.** No LLM calls in the translation path,
  ever.
- **Web layer stays dumb.** FastAPI routes serialize core results; all logic in
  `assetdeck/core/`, which must import nothing from `assetdeck/web/`.

## Conventions

- Python ≥3.11; pure-Python dependencies only (FastAPI, uvicorn, PyYAML,
  tomlkit). No Node, no frontend build step.
- Tests: pytest, focused on core. Golden-file tests per translation direction;
  every known lossy edge has a pinned golden test and a corresponding GitHub
  issue — reference the issue number in the test.
- This is a Windows-first dev environment (paths, CI later must cover POSIX
  too). Normalize paths inside `core/model.py`, nowhere else.
- Kiro IDE and Kiro CLI are **distinct frameworks** that happen to share some
  files (`.kiro/skills/`, `.kiro/steering/`, `.kiro/settings/mcp.json`). The
  scanner emits one instance per shared file, tagged with both frameworks —
  never two.

## Gotchas from research (verify against live installs before relying on them)

- Kiro IDE hooks: two on-disk formats exist (`*.kiro.hook` single-file legacy vs
  `{version, hooks[]}` aggregated). Read both, write the documented current one.
- Codex profiles: post-0.134.0 they are separate `<name>.config.toml` files;
  `[profiles.*]` tables in config.toml are dead.
- Codex skills: official home is the `.agents/skills` hierarchy (repo dirs up to
  root, `~/.agents/skills` global); `~/.codex/skills` is legacy — read-only.
- Codex hash-trusts hooks and trust-gates project-level `.codex/`; writing these
  files causes Codex to re-prompt the user. Plans must warn about this.
