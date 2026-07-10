# assetdeck — Cross-Framework AI Assistant Asset Manager

**Date:** 2026-07-09
**Status:** Approved design, pre-implementation
**Working name:** `assetdeck` (repo may be renamed on GitHub later)

## 1. Purpose

A local web GUI that inventories, copies, moves, and translates AI coding-assistant
assets — skills, agents, commands/prompts, hooks, MCP server configs, and context
files — across repositories, global directories, and frameworks.

Frameworks supported at launch (each a distinct framework with its own adapter):

- **claude** — Claude Code (`.claude/`, `~/.claude/`, `CLAUDE.md`, `.mcp.json`)
- **kiro-ide** — Kiro IDE (`.kiro/`, `~/.kiro/`)
- **kiro-cli** — Kiro CLI (`.kiro/`, `~/.kiro/` — same tree, different backend and
  partially different formats; treated as a separate framework because the IDE and
  CLI do not share a backend)
- **codex** — OpenAI Codex CLI/IDE (`.codex/`, `~/.codex/`, `.agents/skills/`,
  `~/.agents/skills/`, `AGENTS.md`, `config.toml`)

Primary use cases, all first-class:

1. **Inventory** — see every asset across all repos and globals at a glance.
2. **Intra-framework transfer** — copy/move a Claude skill between repos or
   repo↔global (pure file operations, no reserialization).
3. **Cross-framework translation** — deterministic, best-effort conversion with a
   per-field report; user reviews before anything is written.

Deployment constraint: must run on both the home Windows machine and a potentially
locked-down work machine. Hence: pure-Python dependencies only, pip/pipx
installable, no Node toolchain, no build step.

## 2. Decisions of Record

| Decision | Choice |
| --- | --- |
| Form factor | Local web app: Python backend + browser UI, localhost only |
| Stack | FastAPI + uvicorn, PyYAML, tomlkit, SQLite (stdlib), vanilla-JS frontend |
| Copy model | Versioned copies: independent copies plus provenance tracking (when copied, edited since); overwrite is first-class |
| Asset scope | Full: dot-dirs + `.agents/skills` + context files (CLAUDE.md / AGENTS.md / steering) |
| Repo discovery | Scan configured root directories on each launch. A root is either a parent-of-repos (e.g. `~/github` — marker-bearing children become repos) or itself a repo (any marker at the root, incl. `.git`/`CLAUDE.md`/`AGENTS.md`/`.mcp.json`). Git repos are additionally walked for nested asset roots (see §4) |
| Safety net | Git + confirm dialogs with diff preview; explicit warning when target is not under git |
| Translation contract | Best-effort + per-field report; user reviews before write |
| Translation engine | Purely deterministic code; no LLM anywhere |
| Translation topology | Canonical per-kind IR (hub-and-spoke): `to_ir()`/`from_ir()` per framework — 2n converters, not n-choose-2 |
| Kiro | IDE and CLI are distinct frameworks; shared files surface as one asset tagged with both |
| Lossy edges | Each known lossy translation direction is filed as a GitHub issue; translation reports link to the matching issue |

## 3. Architecture

Single Python package, two layers. The core is pure Python with no web imports and
is fully unit-testable; the web layer is deliberately dumb.

```
assetdeck/
├── core/
│   ├── model.py             # Asset, AssetKind, Location, Framework
│   ├── scanner.py           # walks configured roots + globals → inventory
│   ├── ir.py                # SkillIR, AgentIR, HookIR, McpServerIR, ContextIR, CommandIR
│   ├── adapters/            # claude.py, kiro_ide.py, kiro_cli.py, codex.py
│   │                        #   discover/read/write/delete per asset kind
│   ├── translate/           # claude.py, kiro_ide.py, kiro_cli.py, codex.py
│   │                        #   to_ir()/from_ir() per asset kind per framework
│   ├── transfer.py          # copy/move/overwrite engine; plan-then-execute
│   └── provenance.py        # SQLite: operations log + deployment records
├── web/
│   ├── api.py               # FastAPI routes; serialization only, no logic
│   └── static/              # index.html, app.js, style.css — no build step
└── cli.py                   # `assetdeck serve`; bonus `assetdeck ls/copy`
```

Invariants:

- **Adapters own all framework knowledge.** Paths (repo + global, Windows-aware),
  file formats, quirks. Nothing outside `adapters/` hardcodes a path or format.
- **Every mutation is plan-then-execute.** Operations produce a `Plan` (files to
  create/overwrite/delete, config edits as before/after snippets, translation
  warnings). The GUI renders the Plan as the confirm dialog; execution is a
  separate call. Dry-run comes free.
- **Config surgery is round-trip-safe.** tomlkit for TOML (preserves comments and
  ordering), targeted JSON edits for JSON. The tool never regenerates a config
  file wholesale; it inserts/removes only keys it owns.
- **Intra-framework copies bypass the IR.** Same-framework transfer is a pure file
  copy — no reserialization risk.
- Server binds to `127.0.0.1` on a configurable port; launched via
  `assetdeck serve`, which opens the browser.

## 4. Data Model

### Identity

An asset instance is identified by `(location, kind, name)`:

- `Location = (container, framework)` where `container` is `Global` or
  `Repo(path)`. A repo hosting `.claude`, `.kiro`, and `.agents` yields multiple
  locations sharing one directory. Codex global spans `~/.codex` and
  `~/.agents/skills`; both belong to `(Global, codex)`.
- `kind ∈ {skill, agent, command, hook, mcp_server, context}` — designed to grow.
- `name` — framework-native name (skill folder name, agent name, hook name, MCP
  server id, context file identity).

**Kiro shared files:** `.kiro/skills/`, `.kiro/steering/`, and
`.kiro/settings/mcp.json` are consumed by both Kiro frameworks. The scanner emits
one instance per file, tagged with the set of consuming frameworks
(`{kiro-ide, kiro-cli}`), so shared assets are not double-listed. Agents, hooks,
and prompts are dialect-specific and tagged with exactly one framework.
Translation targets always name one concrete framework.

**Repo AGENTS.md is shared too:** Kiro CLI reads a repo's `AGENTS.md` alongside
Codex, so repo-scope `AGENTS.md` instances carry `{codex, kiro-cli}` under the
same one-instance-many-tags rule. `AGENTS.override.md` and the global
`~/.codex/AGENTS.md` stay Codex-only. (Kiro IDE is steering-only until a live
install proves otherwise.)

**Nested asset roots:** inside a git repo (`.git` present), subdirectories
carrying a framework marker — `REPO/frontend/AGENTS.md`, a nested `.claude/` —
belong to the enclosing repo, not to a container of their own. The scanner walks
the repo subtree (hidden dirs, `node_modules`, `__pycache__` pruned; a nested
`.git` starts a NEW repo container and is never attributed to the outer one),
discovers each such subdir with the normal adapters, and re-attributes the
instances to the repo container with the in-repo directory as a name prefix
(`frontend/AGENTS.md`) plus a `subpath` field so UIs can render the bare name
with the location alongside. Marker-only (non-git) repos are not walked — there
is no boundary to attribute nested files to.

### Inventory: never persisted

Every scan reads the filesystem fresh. Cross-location comparison is computed at
scan time: all instances of the same `(kind, name)` are content-hashed and grouped,
so manual copies show up immediately and are diffable with no database involvement.

Hashing is content-normalized per kind: a skill hashes all files in its folder; a
hook hashes its own JSON fragment (so unrelated edits to the surrounding
settings.json do not read as drift).

### Provenance: SQLite at `~/.assetdeck/assetdeck.db`

The database answers only one question disk cannot: *what did this tool write, and
when.* It decorates inventory; it is never trusted over disk.

- `operations` — append-only log: timestamp, action
  (`copy|move|translate|overwrite|delete|adopt`), source, destination, content
  hash written, warnings emitted.
- `deployments` — current belief per destination the tool has written: hash at
  write time, timestamp. Powers drift badges:
  - disk hash == deployment hash → *unchanged since copy*
  - differs → *edited since copied on \<date\>*
  - no record → *untracked* (no false claims about files the tool never wrote)
- **Reconciliation on scan:** deployment records pointing at files that no longer
  exist are marked defunct.
- **Adopt action:** mark an untracked instance as "deployed from X" — inserts a
  deployment record with today's hash. Brings hand-copied sprawl under tracking
  without re-copying.

### Tool settings

`~/.assetdeck/config.json`: scan roots (list of directories), port, UI preferences.

## 5. Canonical IR & Translation

One IR dataclass per asset kind — not a god-schema. Each IR is the *join* of the
frameworks' capabilities and carries a per-framework `extras` bag: fields only one
framework understands are preserved on import rather than dropped.

- **Round-trip identity property:** `from_ir(to_ir(x)) == x` for every framework ×
  kind. This is the core correctness test.
- Exporting to a *different* framework drops other frameworks' extras with a line
  in the report.
- Warnings arise at exactly two points: import ("field has no IR slot" — rare) and
  export ("IR field target cannot express").

### Native asset homes (repo-level; each has a global analogue)

| Kind | claude | kiro-ide | kiro-cli | codex |
| --- | --- | --- | --- | --- |
| Skill | `.claude/skills/<n>/SKILL.md` | `.kiro/skills/<n>/SKILL.md` (shared) | same file (shared) | `.agents/skills/<n>/SKILL.md` |
| Agent | `.claude/agents/*.md` | `.kiro/agents/*.md` | `.kiro/agents/*.json` | `.codex/agents/*.toml` |
| Command | `.claude/commands/*.md` | — (skills/steering surface as `/` commands) | `.kiro/prompts/*.md` | `~/.codex/prompts/*.md` (global-only, deprecated) |
| Hook | inside `settings.json` | `.kiro/hooks/*.json` | `hooks` object inside agent JSON | `.codex/hooks.json` / `[hooks]` in config.toml |
| MCP server | `.mcp.json` / settings | `.kiro/settings/mcp.json` (shared) | same file (shared) | `[mcp_servers.*]` in `config.toml` |
| Context | `CLAUDE.md` | `.kiro/steering/*.md` | same (shared) + repo `AGENTS.md` (one instance tagged `codex+kiro-cli`) | `AGENTS.md` (nested; `AGENTS.override.md`) |

Global analogues: `~/.claude/…`, `~/.kiro/…`, `~/.codex/…` + `~/.agents/skills/`.
Codex legacy `~/.codex/skills/` is read (never written). All paths Windows-aware
(`%USERPROFILE%` equivalents; `CODEX_HOME`/`KIRO_HOME` overrides are a recorded v1 carry-forward — not yet read).

### Fidelity tiers

- **Skills — near-lossless.** All frameworks implement the Agent Skills standard
  (agentskills.io). Translation ≈ copy folder to the right path. Extras: Codex's
  optional `agents/openai.yaml`, framework-specific frontmatter keys. Enforced on
  Kiro export: folder name == frontmatter `name`.
- **Context — lossless to Codex, structured to Kiro.** CLAUDE.md → AGENTS.md is a
  rename (Codex and Kiro both read AGENTS.md). CLAUDE.md → steering wraps as
  `inclusion: always`. Steering → CLAUDE.md is lossy: `fileMatch`/`manual`/`auto`
  inclusion modes are concatenated with warnings.
- **Hooks — high fidelity claude↔codex; mapped for the Kiros.** Codex deliberately
  copied Claude's hook schema (events, matchers, stdin JSON, exit-2 semantics).
  Kiro trigger names and matcher categories map via table; unmappable events are
  flagged. Kiro CLI hooks live inside agent JSON, so a standalone hook exported to
  kiro-cli must attach to an agent (plan prompts for which).
- **MCP — mechanical field mapping.** command/args/env and url/headers map
  directly; approval knobs (`autoApprove` vs `default_tools_approval_mode` vs
  Claude permissions) translate where equivalent, warn where not. JSON↔TOML via
  tomlkit.
- **Agents — real translation.** claude md ↔ kiro-ide md is near-identical
  frontmatter. Body → Codex `developer_instructions`. Tool-grammar differences map
  best-effort with warnings. kiro-cli agent JSON is its own dialect (read and
  write).
- **Commands — good to kiro-cli, wrapped for codex.** Placeholder syntaxes map
  (`$ARGUMENTS`, `$1`–`$9`, named args). Codex export defaults to skill-wrapping
  (deprecated legacy prompt available as an option). kiro-ide has no native
  command kind; nearest expressible form is a manual-inclusion steering file or a
  skill — plan offers the choice.

### Known lossy edges → GitHub issues

Filed as issues at repo creation; translation reports cite the matching issue
number when dropping a field:

1. Kiro steering inclusion modes (`fileMatch`/`manual`/`auto`) → CLAUDE.md /
   AGENTS.md (no inclusion semantics).
2. Codex `PermissionRequest`/`PostCompact` hook events → claude / kiro-* (no
   equivalent).
3. Kiro `PreTaskExec`/`PostTaskExec` hook events (spec task lifecycle) → others.
4. Agent `tools:` grammar mismatches (Claude tool names vs Kiro categories
   `read/write/shell/web/spec` vs Codex per-agent config keys).
5. MCP approval semantics (`autoApprove` lists vs Codex approval modes vs Claude
   permission rules).
6. Command → codex: no non-deprecated native command form (skill-wrap
   convention).
7. Command → kiro-ide: no native command kind at all.
8. kiro-cli agent fields with no counterpart anywhere: `resources`
   (`file://`/`skill://`/knowledge bases), `toolAliases`, `keyboardShortcut`,
   `welcomeMessage`; also: hook attachment — kiro-cli hooks live inside agent
   JSON, so standalone hook writes to kiro-cli are refused (tagged LOSSY-8).
9. Codex agent per-agent config keys (`model_reasoning_effort`, `sandbox_mode`,
   embedded `mcp_servers`) → claude / kiro-ide frontmatter.
10. Codex `AGENTS.override.md` and nested-directory AGENTS.md semantics → claude
    (single CLAUDE.md convention; Claude's own nested-memory support differs).
11. Hook `commandWindows` (Codex) → frameworks with a single `command` field
    (implemented: dropped with note, tagged LOSSY-11).
12. Claude `settings.json` non-hook content (permissions, env) — visible in
    inventory as context for hook surgery but has translation targets only where
    equivalents exist (tracked for a future `permissions` kind).

## 6. GUI

Functional skeleton first; a dedicated visual-design pass (frontend-design /
"Claude Design") is an explicit later step and expected to change the look, not
the structure.

**Implementation status (Plan 6):** transfer view, inventory/status view, and
detail drawer are implemented (`assetdeck serve`) — plan-confirm dialogs,
warnings, and LOSSY notes are wired end-to-end. The visual-design pass has
since landed: four selectable themes (terminal, utility, commander, workbench)
driven by `body[data-theme]`, persisted in localStorage with a "system"
default that follows the OS scheme (dark → terminal, light → utility), plus a
read-only demo-data fallback when the server is unreachable. The pass changed
the look only — DOM structure, API contract, and the plan-then-execute flow
are unchanged.

**Transfer view (primary):**

- Left rail: location picker — one entry per framework's global scope
  (`global · claude → ~/.claude`, `global · codex → ~/.codex, ~/.agents`, …)
  plus discovered repos, each shown with its on-disk path and badged with the
  frameworks it contains. The per-framework global split is selection-level
  only (§4's `Location = (container, framework)`): container identity — and
  therefore provenance keys — stays the undivided global container. Picking a
  framework's global slice as a copy/move destination refuses sources not
  tagged with that framework (copy never converts; translate does).
- Two panes, each showing any chosen location's assets as a tree grouped by kind.
  Repo↔repo, repo↔global, global↔global all valid.
- Drag between panes (native HTML5 drag-and-drop) or select + toolbar buttons.
  Same framework target → plain copy/move. Different framework → translation; the
  drop menu shows the kind mapping (e.g. "command → skill" onto codex).
- **Confirm dialog = rendered Plan:** files created/overwritten (diffs on
  overwrite), config edits as before/after snippets, translation warnings with
  issue links, non-git-target warnings. Nothing touches disk until approved.

**Inventory view:**

- Matrix of asset name × location for a chosen kind. Drift badges: identical /
  differs / untracked / tracked ("copied 2026-06-30, edited since"). Click a cell
  pair → server-rendered diff. Adopt action lives here.

**Detail drawer:** any asset → rendered content (SKILL.md, frontmatter, JSON),
provenance history, per-framework export preview.

**Scan folders:** a header "Folders" dialog lists, adds, and removes scan roots
without leaving the GUI (`POST /api/roots`, `POST /api/roots/remove` — settings
mutations only, so exempt from plan-then-execute like adopt). GUI adds are
validated as existing directories; the CLI's `roots --add` keeps its historical
tolerance for not-yet-created paths.

## 7. Error Handling

- **Plan-then-execute everywhere.** Execution journals each step; on mid-plan
  failure, completed steps roll back from the journal (moves reversed, created
  files removed, overwrites restored from captured pre-images). Worst case the
  journal reports exactly what state disk is in.
- **Never edit what we can't parse.** Malformed `settings.json`/`config.toml` at a
  surgery site → refuse with a clear message. Only keys the tool owns are touched.
- **Honest side-effect warnings in the plan:** Codex hash-trusts hooks (it will
  prompt to re-trust after we write); Codex project-level assets require the
  project be trusted; "target not under git — no undo beyond this dialog."
- **Scan resilience:** unreadable directories and malformed assets are skipped and
  reported in a scan-notices panel; the inventory never crashes on bad input.

## 8. Testing

pytest, aimed at the core; the web layer gets a thin API smoke test.

- **Round-trip identity (workhorse):** `from_ir(to_ir(x)) == x` per framework ×
  kind, against synthetic fixtures **plus a snapshot of real assets from
  ~/github's 20 .claude-bearing repos** — production weirdness beats invented
  fixtures.
- **Golden-file translation tests:** input → expected output + expected warnings
  for every translation direction; each lossy-edge issue gets a pinned golden
  test documenting current behavior.
- **Plan/execute tests** in temp dirs: plan correctness, execute-matches-plan,
  injected mid-plan failure rolls back clean.
- **Config surgery tests:** TOML comments/ordering preserved; unknown keys
  untouched; JSON edits are minimal.
- **Scanner tests:** fixture trees covering all four frameworks, shared-Kiro-file
  tagging, Windows path handling.

## 9. Out of Scope (v1)

- LLM-assisted translation (decided against — purely deterministic).
- Canonical "library + sync" model (versioned independent copies instead; the
  provenance schema does not preclude adding a library layer later).
- Kiro Powers / Claude plugins / Codex plugin authoring (packaging formats
  noted in research; inventory-only at best, no translation).
- Editing asset *content* in the GUI (it's a mover, not an editor — detail drawer
  is read-only plus export preview).
- Multi-user / remote operation (localhost, single user).
- Watching the filesystem live (scan on launch + manual refresh).

## 10. Reference Research

Framework layout research (July 2026, official docs) is summarized in §5's tables.
Low-confidence items to verify against live installs during implementation:

- Kiro IDE hook JSON exact field casing; one-file-per-hook (`*.kiro.hook`) vs
  aggregated `{version, hooks[]}` format (both exist in the wild — adapter must
  read both, write the current documented format).
- Existence/behavior of `~/.kiro/hooks/` (community-reported, not in official docs).
- Codex profiles: post-0.134.0 separate `<name>.config.toml` files only; legacy
  `[profiles.*]` tables are dead — adapter reads both, writes new format.
- Codex skills: official location is the `.agents/skills` hierarchy; legacy
  `~/.codex/skills` read-only support.
- Kiro CLI prompts: file extension and frontmatter support not formally
  documented (assumed plain `.md`).
