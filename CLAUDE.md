# assetdeck — guidance for Claude

assetdeck is a local web GUI + CLI (Python/FastAPI backend, no-build vanilla-JS
frontend) that inventories, copies, moves, and deterministically translates AI
assistant assets (skills, agents, commands, hooks, MCP configs, context files)
across repos, globals, and four frameworks: `claude`, `kiro-ide`, `kiro-cli`,
`codex`. v1 is complete: all six implementation plans are merged and the full
suite passes.

**The design spec is the source of truth:**
`docs/superpowers/specs/2026-07-09-assetdeck-design.md`. Read it before
architectural work. If implementation needs to deviate, update the spec in the
same change. The six plan docs under `docs/superpowers/plans/` each end with an
**errata & follow-ups** section — that is the living backlog; check it before
proposing new work.

## Module map

```
assetdeck/
├── core/
│   ├── model.py        # Framework/AssetKind enums, Container, AssetInstance
│   ├── hashing.py      # content-normalized sha256 (CRLF→LF; POSIX-sorted dirs)
│   ├── frontmatter.py  # YAML frontmatter parse + span helper
│   ├── adapters/       # ONE module per framework knows its paths/formats;
│   │                   #   kiro_shared.py = files both Kiros consume (one
│   │                   #   instance, both tags); each adapter declares
│   │                   #   emits / repo_markers / dest_path / config_path /
│   │                   #   dest_warnings
│   ├── scanner.py      # walks roots+globals through ADAPTERS; a root may BE
│   │                   #   a repo; git repos walked for nested asset roots
│   │                   #   (subpath-prefixed names); never persisted
│   ├── ir.py           # per-kind IRs, TranslationReport (LOSSY tags), WriteSet
│   ├── translate/      # per-kind reader/writer registration; same-framework
│   │                   #   round trips emit raw bytes verbatim
│   ├── surgery.py      # json_upsert/json_append/toml_upsert — one owned key,
│   │                   #   siblings/comments byte-preserved, SurgeryError
│   ├── transfer.py     # plan-then-execute; preimage verification; journaled
│   │                   #   rollback that survives its own failures
│   ├── provenance.py   # SQLite: what THIS tool wrote; identity includes the
│   │                   #   frameworks set (kiro dialects collide on kind+name)
│   ├── status.py       # drift badges + defunct reconcile (resurrects)
│   ├── record.py       # post-write discovery → provenance (shared cli/api)
│   └── settings.py     # ~/.assetdeck/config.json (atomic writes)
├── web/
│   ├── api.py          # FastAPI; serialization ONLY; token-bound plan/execute
│   └── static/         # index.html, app.js, style.css — no build step
└── cli.py              # ls/roots/cp/status/adopt/translate/serve
```

## Non-negotiable invariants (all enforced by tests — keep them green)

- **Adapters own all framework knowledge.** No path, file format, or framework
  quirk outside `assetdeck/core/adapters/` and `assetdeck/core/translate/`.
- **Plan-then-execute.** Every mutation produces a plan/WriteSet first;
  execution is a separate, journaled, rollback-capable step that verifies
  preimages (content hashes recorded at plan time) before the first write.
- **Config surgery is minimal and round-trip-safe.** tomlkit for TOML, targeted
  edits for JSON. Never regenerate someone's config file wholesale; touch only
  keys the tool owns. Refuse files that don't parse or aren't plain UTF-8.
- **Inventory is never persisted** — always scanned fresh from disk. SQLite
  (`~/.assetdeck/`) records only what *this tool* wrote (provenance); it
  decorates inventory and is never trusted over disk.
- **Intra-framework copies bypass the IR** — pure file copy, no reserialization.
- **Round-trip identity:** same-framework `from_ir(to_ir(x))` is byte-identical
  (file-shaped) or fragment-identical via `hash_json_fragment` (embedded).
- **Every dropped/transformed field gets a TranslationNote**; known lossy edges
  carry `LOSSY-n` tags matching spec §5.
- **Purely deterministic translation.** No LLM calls in the translation path,
  ever. No `Date.now`-style environment dependence in outputs.
- **Web layer stays dumb.** FastAPI routes serialize core results; all logic in
  `assetdeck/core/`, which must import nothing from `assetdeck/web/`. Frontend
  renders scan-derived strings via `textContent` only (XSS rule).

## Conventions

- Python ≥3.11; pure-Python deps only (fastapi, uvicorn, PyYAML, tomlkit;
  httpx dev). No Node, no frontend build step.
- **On this dev machine bare `python` is Anaconda 3.10 and fails collection**
  (`StrEnum`, `tomllib`). Run tests with a ≥3.11 interpreter, e.g.
  `py -3.14 -m pytest -q`. CI must eventually cover POSIX too.
- Sort directory iterations with explicit string keys
  (`key=lambda p: p.name` / `.as_posix()`) — bare `sorted(paths)` is
  case-insensitive on Windows and breaks cross-platform determinism.
- Scan resilience: malformed/unreadable input → notice, never an exception out
  of `discover()`; per-entry granularity (one bad asset never sinks siblings).
- Kiro IDE and Kiro CLI are **distinct frameworks** that share some files
  (`.kiro/skills/`, `.kiro/steering/`, `.kiro/settings/mcp.json`). The scanner
  emits one instance per shared file, tagged with both frameworks — never two.
  Provenance identities therefore include the frameworks set.
- Tests: pytest, focused on core. Golden tests pin every translation direction
  and every lossy edge. LOSSY-n tags reference spec §5's numbered list; GitHub
  issues get filed (and cross-referenced in tests) once the repo is public.
- Execution history of the six plans lives in `.superpowers/sdd/progress.md`
  (git-ignored ledger) and each plan doc's errata section.

## Gotchas from research (verify against live installs before relying on them)

- Kiro IDE hooks: two on-disk formats exist (`*.kiro.hook` single-file legacy vs
  `{version, hooks[]}` aggregated). Read both; same-framework writes preserve
  the source format verbatim.
- Codex profiles: post-0.134.0 they are separate `<name>.config.toml` files;
  `[profiles.*]` tables in config.toml are dead.
- Codex skills: official home is the `.agents/skills` hierarchy (repo dirs up to
  root, `~/.agents/skills` global); `~/.codex/skills` is legacy — read-only,
  shadowed by `.agents` on name collisions.
- Codex hash-trusts hooks and trust-gates project-level `.codex/`; writing these
  files causes Codex to re-prompt the user. `CodexAdapter.dest_warnings()`
  surfaces this in plans — keep it wired into any new mutation surface.
- v1 carry-forwards recorded in adapter docstrings: no `KIRO_HOME`/`CODEX_HOME`
  env overrides; no parent-dir `.agents/skills` walk. (Resolved post-v1: repo
  `AGENTS.md` is now one instance tagged `codex+kiro-cli`; Kiro IDE stays
  steering-only until a live install proves it reads AGENTS.md too.)
