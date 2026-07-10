# assetdeck Plan 5/6: Config Surgery + Embedded Kinds (MCP, Hooks)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** MCP servers and hooks become translatable: round-trip-safe insertion into `settings.json` / `.mcp.json` / `~/.claude.json` / `.kiro/settings/mcp.json` / `config.toml` / `hooks.json`, plus the adapter `dest_warnings()` hook (Codex trust-gate warnings) and CLI wiring.

**Architecture:** `surgery.py` computes new whole-file bytes for a config edit (parse → insert one owned key → re-emit; tomlkit preserves TOML comments/order; JSON re-emits `indent=2` preserving key order — a documented formatting-only limitation since JSON has no comments). Translation writers for embedded kinds return ordinary `WriteSet`s whose file bytes are surgery outputs, so Plan 4's journaled `execute_writes` provides rollback for free. Post-write provenance discovery (Plan 4 architecture) already handles fragment identities.

**Tech Stack:** tomlkit (already a dep), stdlib json.

## Global Constraints

- The tool NEVER regenerates a config file's *content* wholesale: surgery parses the existing file, inserts/replaces exactly one owned key, and re-emits. Unknown keys, sibling servers/hooks, and (for TOML) comments and ordering are preserved. Refuse to edit files that don't parse (`SurgeryError`).
- Missing target config file → created with a minimal skeleton containing only the owned key.
- Round-trip identity for embedded kinds = **fragment identity**: `from_ir(to_ir(x), same_framework)` inserts a fragment deep-equal to the source fragment (canonical `hash_json_fragment` equality). Same-framework writers insert the raw source fragment untouched.
- Every dropped/transformed field → TranslationNote; approval-semantics mismatches tagged LOSSY-5; codex-only hook events LOSSY-2; kiro task-lifecycle events LOSSY-3; kiro-cli embedded-hook write refusal LOSSY-8.
- Writers stamp `WriteSet.dest_kind`/`dest_name` (Plan 4 architecture); for hooks the dest name includes the appended index (`"settings.json:PreToolUse[2]"` when two entries already exist).
- No writes outside `tmp_path` in tests; scratch-only CLI smoke.
- Trigger-name canonical space = Claude's event names (Codex copied them). Kiro CLI camelCase triggers map by case (`preToolUse`→`PreToolUse`, `postToolUse`→`PostToolUse`, `userPromptSubmit`→`UserPromptSubmit`, `agentSpawn`→`SessionStart` (transformed note), `stop`→`Stop`). Kiro IDE current-format triggers are already PascalCase and pass through when in the claude set; `PreTaskExec`/`PostTaskExec` → refuse with LOSSY-3; legacy `.kiro.hook` `when.type` values (`fileEdited` etc.) have no claude equivalent → refuse with LOSSY-3. Codex `PreCompact`/`PostCompact`/`PermissionRequest`/`SubagentStart`/`PostCompact` outside claude's set → refuse with LOSSY-2 toward claude/kiro (claude DOES have SubagentStop/PreCompact — implementer: canonical set = claude's documented events {PreToolUse, PostToolUse, UserPromptSubmit, Stop, SubagentStop, SessionStart, SessionEnd, PreCompact, Notification}; anything outside it refuses toward that target with the right tag).

## Tasks

### Task 1: surgery module

**Files:** Create `assetdeck/core/surgery.py`; Test `tests/test_surgery.py`.

**Interfaces (binding):**

```python
class SurgeryError(ValueError): ...

def json_upsert(original: bytes | None, key_path: list[str], key: str,
                fragment: object) -> bytes
    # original None → skeleton {key_path...: {key: fragment}}
    # parse error → SurgeryError; non-dict at any path step → SurgeryError
    # preserves existing key order; new key appended; indent=2, trailing newline

def json_append(original: bytes | None, key_path: list[str],
                entry: object) -> tuple[bytes, int]
    # appends entry to the ARRAY at key_path (creating path/array as needed);
    # returns (new_bytes, index_of_appended_entry)

def toml_upsert(original: bytes | None, table_path: list[str], key: str,
                fragment: dict) -> bytes
    # tomlkit: preserves comments/order; creates [table_path.key] table
```

**Tests (write these, ~7):** upsert into existing json preserving sibling keys + order (byte-compare a hand-built expectation); skeleton creation when original None; SurgeryError on malformed json; json_append returns correct index on existing array (2 pre-existing entries → index 2); toml_upsert preserves a `# comment` line and unrelated tables byte-for-byte (assert comment survives in output); toml skeleton; SurgeryError on malformed toml.

Suite after: ~177. Commit: `feat: round-trip-safe config surgery primitives`.

### Task 2: McpServerIR + translators

**Files:** Create `assetdeck/core/translate/mcp.py`; modify `ir.py` (add McpServerIR), `translate/__init__.py` (register + `_ir_kind` entry); Test `tests/test_translate_mcp.py`.

**Interfaces (binding):**
- `McpServerIR`: `name: str`, `config: dict` (raw source fragment), `source_framework: str`.
- Readers: (CLAUDE, MCP_SERVER) — locate fragment: instance.path is the json file; fragment = `mcpServers[instance.name]`; missing → TranslationError. (KIRO_*, MCP_SERVER) — same shape from `.kiro/settings/mcp.json`. (CODEX, MCP_SERVER) — tomllib parse of config.toml, `mcp_servers[name]`.
- Writers produce surgery-computed file bytes for the target's config location (source of dest paths: adapter knowledge stays in translate/ + adapters — add adapter method `config_path(kind, container) -> Path | None` to the three adapters (claude: repo `.mcp.json` / global `~/.claude.json`; kiro shared: `.kiro/settings/mcp.json`; codex: `.codex/config.toml` repo / `~/.codex/config.toml` global) OR hardcode within translate/mcp.py — prefer the adapter method, one-liner each).
- Field mapping (cross-framework only; same-framework inserts raw fragment):
  - direct: `command`, `args`, `env`, `url`
  - claude/kiro `headers` ↔ codex `http_headers` (transformed note)
  - kiro `disabledTools` ↔ codex `disabled_tools` (transformed note)
  - kiro `disabled: true` ↔ codex `enabled: false` (transformed note)
  - everything else (`autoApprove`, `oauth*`, codex `*_timeout_sec`, `default_tools_approval_mode`, ...) → dropped notes, LOSSY-5.
- Writers stamp dest_kind=MCP_SERVER, dest_name=ir.name. Existing server id at target → fragment replaced (json_upsert/toml_upsert semantics) — WriteSet caller sees the file as overwrite (CLI already warns on existing dest file; ALSO add a transformed note "replaces existing server '<id>'" when the id pre-exists).
- Round-trip tests: same-framework fragment identity via `hash_json_fragment`; claude→codex→claude via mapping loses nothing for a direct-fields-only server; approval knobs produce LOSSY-5; toml comments preserved when inserting into a config.toml that has them.

Suite after: ~184. Commit: `feat: mcp server translators over config surgery`.

### Task 3: HookIR + readers

**Files:** Create `assetdeck/core/translate/hooks.py` (readers this task); modify `ir.py` (HookIR), `translate/__init__.py`; Test `tests/test_translate_hooks_read.py`.

**Interfaces (binding):**
- `HookIR`: `event: str` (canonical claude event name), `fragment: dict` (raw source matcher-group entry), `source_framework: str`, `source_name: str` (the instance name, e.g. `settings.json:PreToolUse[0]`).
- Readers:
  - (CLAUDE, HOOK): parse instance name `"{file}:{event}[{i}]"`, load fragment from the settings file's `hooks[event][i]`; event already canonical.
  - (CODEX, HOOK): same name grammar over hooks.json top-level `{event: [entries]}`; canonical set membership NOT required to read (IR keeps the codex event; refusal happens at write toward targets lacking it).
  - (KIRO_IDE, HOOK): legacy `.kiro.hook` file (name = instance name) → `when.type` mapped if mappable else keep raw (write-side refuses); aggregated `"{file}:{label-or-i}"` → entry's `trigger` mapped through the trigger table.
  - (KIRO_CLI, HOOK): `"{agent-file}:{trigger}[{i}]"` → entry from the agent JSON's hooks object; camelCase trigger mapped to canonical.
  - Unparseable name grammar or missing fragment → TranslationError.
- Trigger mapping table exported as `TRIGGER_TO_CANONICAL: dict[str, str]` and `CANONICAL_EVENTS: frozenset[str]` per Global Constraints (agentSpawn→SessionStart is `transformed`-note-worthy at write time; store original in fragment untouched).

**Tests (~5):** claude read round (event + fragment equality); codex read; kiro-cli camelCase mapping (preToolUse→PreToolUse); kiro-ide aggregated read; bad name grammar → TranslationError.

Suite after: ~189. Commit: `feat: hook readers with canonical event mapping`.

### Task 4: Hook writers

**Files:** Modify `assetdeck/core/translate/hooks.py`; Test `tests/test_translate_hooks_write.py`.

**Interfaces (binding):**
- → CLAUDE: `json_append` the fragment into `.claude/settings.json` `hooks[event]` (repo or global via ClaudeAdapter config location — settings.json for both scopes: repo `<repo>/.claude/settings.json`, global `<home>/.claude/settings.json`). dest_name = `"settings.json:{event}[{index}]"`. Event not in CANONICAL_EVENTS → TranslationError LOSSY-2/3 (pick tag by source framework: kiro events LOSSY-3, codex events LOSSY-2).
- → CODEX: `json_append` into `hooks.json` top-level `[event]` array (repo `.codex/hooks.json` / global `<home>/.codex/hooks.json`). Claude fragments pass through (schema deliberately compatible); kiro-mapped events likewise. dest_name = `"hooks.json:{event}[{index}]"`.
- → KIRO_IDE: create a NEW standalone aggregated file `.kiro/hooks/assetdeck-{slug}.json` (slug = source hook name sanitized `[^a-z0-9-]`→`-`, lowercased) containing `{"version": "v1", "hooks": [{"name": slug, "trigger": event, "action": {"type": "command", "command": <command>}}]}` where command extracted from the claude-style fragment's first `hooks[].command` (agent-prompt handlers → `action: {"type": "agent", "prompt": ...}`). Matcher passes through as `matcher` with a transformed note. Fragments with multiple handlers → one aggregated entry per handler. dest_name = `"assetdeck-{slug}.json:{slug}"`. Timeout seconds pass through.
- → KIRO_CLI: TranslationError — embedded in agent config, needs attachment; cite LOSSY-8.
- Same-framework: insert raw fragment (claude→claude, codex→codex byte-fragment identity; kiro-ide→kiro-ide re-emits the aggregated entry as-is in the new file).

**Tests (~6):** claude→codex fragment identity (hash_json_fragment equal); codex→claude same; codex PreCompact→kiro refused LOSSY-2... (careful: PreCompact IS canonical per our set — pick `PermissionRequest` as the codex-only refusal case); claude→kiro-ide aggregated file shape; kiro-cli write refused LOSSY-8; append index correctness when target already has an entry for the event.

Suite after: ~195. Commit: `feat: hook writers with cross-framework event mapping`.

### Task 5: dest_warnings adapter hook (Codex trust-gate)

**Files:** Modify `assetdeck/core/adapters/base.py` (default `dest_warnings(kind, dest_path, container) -> list[str]` returning `[]`), `assetdeck/core/adapters/codex.py` (override: any dest under a repo `.codex/` dir or any hooks.json → warning "codex trust-gates project .codex/ files and hash-trusts hooks — expect a re-trust prompt"), `assetdeck/core/transfer.py` (`build_plan` appends the source-matched adapter's dest_warnings), `assetdeck/cli.py` (`_cmd_translate` appends target-adapter dest_warnings; extract the shared non-git/overwrite warning text into `transfer.dest_container_warnings(dest_container)` used by both verbs — closes the duplication Minor).

**Tests (~3):** cp of a codex agent toml into a repo shows the trust warning; translate of a hook to codex shows it; claude targets don't.

Suite after: ~198. Commit: `feat: adapter dest_warnings with codex trust-gate notice`.

### Task 6: CLI wiring + smoke

**Files:** Modify `assetdeck/cli.py` only if gaps remain (translate verb should already handle mcp/hook kinds through the dispatcher — verify: `--to-framework` for a hook name containing `:` and `[` must survive argparse as a positional NAME; it does). Test `tests/test_cli_embedded.py`.

**Tests (~4):** end-to-end: seed a repo with a claude settings.json hook + a .mcp.json server; `translate hook "settings.json:PreToolUse[0]" --to-framework codex --yes` → hooks.json created at dest, `status` shows dest unchanged (post-write discovery works for fragments); `translate mcp_server github --to-framework kiro-ide --yes` → mcp.json at dest with fragment; sibling-preservation: dest config already has another server; translate adds without disturbing it (byte-check the sibling's lines survive).

**Scratch smoke (never real dirs):** seed a scratch home + root; translate a hook claude→codex and an mcp server claude→kiro; show reports.

Suite after: ~202. Commit: `feat: embedded kinds flow through translate cli`.

## Plan 5 exit criteria

- Full suite green (~202).
- MCP and hooks translate across frameworks with fragment-level round-trip identity, LOSSY-tagged drops, and config files that keep their unrelated content (TOML comments included) byte-intact.
- Codex trust-gate warnings appear on cp and translate plans targeting `.codex/` / hooks.
- kiro-cli hook writes refused with LOSSY-8; unmappable events refused with LOSSY-2/3.

## Plan errata & follow-ups (from execution)

- Fixed during execution: encoding errors wrapped as SurgeryError; same-fw kiro
  hook fragment identity (no name injection); legacy kiro hook round-trip emits
  a valid `.kiro.hook`; refusals surface cleanly (SurgeryError/ConvertError
  caught); non-UTF-8 JSON refused; dropped-field notes (LOSSY-11 for
  commandWindows); settings.local.json promotion note; slug trailing-dash trim;
  degenerate handlers skipped.
- **Plan 6 blockers:** verify-before-replace in execute_writes (stale-read
  clobber window on live configs widens with GUI plan→confirm latency); sqlite
  check_same_thread strategy; atomic save_settings; surface scan notices in the
  status/GUI views; Container.label basename collisions in UI.
- **Backlog:** assetdeck-{slug} collision uniquification; multi-handler kiro
  writes track only first entry's provenance; kiro-cli-sourced bare-handler
  fragments pass through raw toward claude/codex without dropped-key audit;
  claude-source non-canonical events mislabeled LOSSY-2.
