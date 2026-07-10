# assetdeck Plan 2/5: Kiro & Codex Read-Side Adapters

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `assetdeck ls` inventories Kiro IDE, Kiro CLI, and Codex assets alongside Claude — every asset kind, repo and global scope, read-only.

**Architecture:** Four new adapter classes in `assetdeck/core/adapters/`: `KiroSharedAdapter` (files both Kiros consume — one instance tagged with BOTH frameworks), `KiroIdeAdapter`, `KiroCliAdapter`, `CodexAdapter`. All registered in `scanner.ADAPTERS` and declaring `repo_markers`. Pattern reference is the IMPLEMENTED `assetdeck/core/adapters/claude.py` (per Plan 1 errata): per-entry `try/except OSError → notice`, explicit string sort keys, `_read_json`-style tolerant parsing.

**Tech Stack:** stdlib `tomllib` for read-only TOML (Codex config.toml). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-07-09-assetdeck-design.md` §5 native-homes table. CLAUDE.md invariants binding.

## Global Constraints

- Read-only: no adapter writes anything, anywhere.
- Adapters own ALL framework knowledge; nothing outside `adapters/` hardcodes paths/formats.
- Malformed input → notice, never an exception out of `discover()`. Per-entry granularity: one bad asset never sinks its siblings.
- Explicit string sort keys on every directory iteration.
- Shared Kiro files (`.kiro/skills/`, `.kiro/steering/`, `.kiro/settings/mcp.json`) emit ONE instance with `frameworks == frozenset({Framework.KIRO_IDE, Framework.KIRO_CLI})`. Never two instances for one file.
- Adapter constructor signature: `__init__(self, home: Path | None = None)`; `home` overrides `Path.home()`.
- Naming rules in each task are BINDING (Plan 3 provenance and Plan 4 IR depend on them).
- v1 simplifications (each gets a carry-forward note, not silent omission): Codex skills scanned at repo-root `.agents/skills/` only (not every parent dir); repo `AGENTS.md` claimed by Codex only (Kiro also reads it — Plan 4 concern); Codex `[hooks]`-in-config.toml and `KIRO_HOME`/`CODEX_HOME` env overrides not read yet.

---

### Task 1: KiroSharedAdapter (skills, steering→context, mcp.json)

**Files:**
- Create: `assetdeck/core/adapters/kiro_shared.py`
- Test: `tests/test_kiro_shared_adapter.py`

**Interfaces:**
- Consumes: `base.Adapter/DiscoveryResult`, `hashing.hash_dir/hash_file/hash_json_fragment`, model types.
- Produces: `KiroSharedAdapter` — `framework = Framework.KIRO_IDE` (registry slot; tag is what matters), `repo_markers = (".kiro",)`, emits `frameworks = frozenset({KIRO_IDE, KIRO_CLI})`.
- Binding naming: skill = folder name under `.kiro/skills/` (must contain `SKILL.md`, else notice); context = `steering/<filename>` for each `.kiro/steering/*.md` (e.g. `steering/product.md`); mcp_server = server id key from `mcpServers` in `.kiro/settings/mcp.json`.
- Paths: repo `<repo>/.kiro/...`; global `<home>/.kiro/...` (same layout).

- [ ] **Step 1: Write the failing tests**

`tests/test_kiro_shared_adapter.py`:

```python
import json

from assetdeck.core.adapters.kiro_shared import KiroSharedAdapter
from assetdeck.core.model import AssetKind, Container, Framework

BOTH = frozenset({Framework.KIRO_IDE, Framework.KIRO_CLI})


def make_kiro(tmp_path):
    skill = tmp_path / ".kiro" / "skills" / "my-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: my-skill\ndescription: d\n---\nX.\n")
    steering = tmp_path / ".kiro" / "steering"
    steering.mkdir(parents=True)
    (steering / "product.md").write_text("---\ninclusion: always\n---\nProduct notes.\n")
    settings = tmp_path / ".kiro" / "settings"
    settings.mkdir(parents=True)
    (settings / "mcp.json").write_text(json.dumps(
        {"mcpServers": {"github": {"command": "npx", "args": ["server-github"]}}}))
    return tmp_path


def test_shared_kinds_tagged_with_both_frameworks(tmp_path):
    make_kiro(tmp_path)
    result = KiroSharedAdapter().discover(Container.repo(tmp_path))
    kinds = {(i.kind, i.name): i for i in result.instances}
    assert set(kinds) == {
        (AssetKind.SKILL, "my-skill"),
        (AssetKind.CONTEXT, "steering/product.md"),
        (AssetKind.MCP_SERVER, "github"),
    }
    assert all(i.frameworks == BOTH for i in result.instances)


def test_global_scope_uses_home(tmp_path):
    home = tmp_path / "home"
    make_kiro(home / "fake")  # build the tree, then move .kiro under home
    (home / "fake" / ".kiro").rename(home / ".kiro")
    result = KiroSharedAdapter(home=home).discover(Container.global_scope())
    assert (AssetKind.SKILL, "my-skill") in {(i.kind, i.name) for i in result.instances}


def test_skill_without_skill_md_is_a_notice(tmp_path):
    bad = tmp_path / ".kiro" / "skills" / "broken"
    bad.mkdir(parents=True)
    result = KiroSharedAdapter().discover(Container.repo(tmp_path))
    assert result.instances == []
    assert any("broken" in n for n in result.notices)


def test_malformed_mcp_json_is_a_notice(tmp_path):
    settings = tmp_path / ".kiro" / "settings"
    settings.mkdir(parents=True)
    (settings / "mcp.json").write_text("{nope")
    result = KiroSharedAdapter().discover(Container.repo(tmp_path))
    assert result.instances == []
    assert any("mcp.json" in n for n in result.notices)


def test_empty_repo_is_silent(tmp_path):
    result = KiroSharedAdapter().discover(Container.repo(tmp_path))
    assert result.instances == [] and result.notices == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_kiro_shared_adapter.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Implement**

`assetdeck/core/adapters/kiro_shared.py`:

```python
"""Files consumed by BOTH Kiro IDE and Kiro CLI (spec §4): one instance,
tagged with both frameworks. Dialect-specific assets live in kiro_ide.py /
kiro_cli.py."""
from __future__ import annotations

import json
from pathlib import Path

from assetdeck.core.adapters.base import Adapter, DiscoveryResult
from assetdeck.core.hashing import hash_dir, hash_file, hash_json_fragment
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework

_FRAMEWORKS = frozenset({Framework.KIRO_IDE, Framework.KIRO_CLI})


def read_json_object(path: Path, result: DiscoveryResult) -> dict | None:
    """Shared tolerant JSON reader for adapter modules."""
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as e:
        result.notices.append(f"{path}: unreadable ({e}) — skipped")
        return None
    if not isinstance(data, dict):
        result.notices.append(f"{path}: expected a JSON object — skipped")
        return None
    return data


class KiroSharedAdapter(Adapter):
    framework = Framework.KIRO_IDE  # registry slot; instances carry both tags
    repo_markers = (".kiro",)

    def __init__(self, home: Path | None = None) -> None:
        self._home = home or Path.home()

    def _base_dir(self, container: Container) -> Path:
        root = self._home if container.is_global else container.repo_path
        return root / ".kiro"

    def _instance(self, kind: AssetKind, name: str, container: Container,
                  path: Path, content_hash: str) -> AssetInstance:
        return AssetInstance(kind=kind, name=name, container=container,
                             frameworks=_FRAMEWORKS, path=path,
                             content_hash=content_hash)

    def discover(self, container: Container) -> DiscoveryResult:
        result = DiscoveryResult()
        base = self._base_dir(container)
        self._discover_skills(base / "skills", container, result)
        self._discover_steering(base / "steering", container, result)
        self._discover_mcp(base / "settings" / "mcp.json", container, result)
        return result

    def _discover_skills(self, skills_dir: Path, container: Container,
                         result: DiscoveryResult) -> None:
        if not skills_dir.is_dir():
            return
        try:
            entries = sorted(skills_dir.iterdir(), key=lambda p: p.name)
        except OSError as e:
            result.notices.append(f"{skills_dir}: unreadable ({e}) — skipped")
            return
        for entry in entries:
            try:
                if not entry.is_dir():
                    continue
                if not (entry / "SKILL.md").is_file():
                    result.notices.append(
                        f"{entry}: skill folder without SKILL.md — skipped")
                    continue
                result.instances.append(self._instance(
                    AssetKind.SKILL, entry.name, container, entry,
                    hash_dir(entry)))
            except OSError as e:
                result.notices.append(f"{entry}: unreadable ({e}) — skipped")

    def _discover_steering(self, steering_dir: Path, container: Container,
                           result: DiscoveryResult) -> None:
        if not steering_dir.is_dir():
            return
        try:
            files = sorted(steering_dir.glob("*.md"), key=lambda p: p.name)
        except OSError as e:
            result.notices.append(f"{steering_dir}: unreadable ({e}) — skipped")
            return
        for f in files:
            try:
                result.instances.append(self._instance(
                    AssetKind.CONTEXT, f"steering/{f.name}", container, f,
                    hash_file(f)))
            except OSError as e:
                result.notices.append(f"{f}: unreadable ({e}) — skipped")

    def _discover_mcp(self, mcp_path: Path, container: Container,
                      result: DiscoveryResult) -> None:
        data = read_json_object(mcp_path, result)
        if data is None:
            return
        servers = data.get("mcpServers")
        if not isinstance(servers, dict):
            return
        for server_id, cfg in sorted(servers.items()):
            result.instances.append(self._instance(
                AssetKind.MCP_SERVER, server_id, container, mcp_path,
                hash_json_fragment(cfg)))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_kiro_shared_adapter.py -v` → PASS (5), then `python -m pytest` (58 expected).

- [ ] **Step 5: Commit**

```bash
git add assetdeck/core/adapters/kiro_shared.py tests/test_kiro_shared_adapter.py
git commit -m "feat: kiro shared adapter (skills, steering, mcp) tagged with both kiros"
```

---

### Task 2: KiroIdeAdapter (md subagents, hook files — both on-disk formats)

**Files:**
- Create: `assetdeck/core/adapters/kiro_ide.py`
- Test: `tests/test_kiro_ide_adapter.py`

**Interfaces:**
- Consumes: `base`, `hashing.hash_file/hash_json_fragment`, `kiro_shared.read_json_object`.
- Produces: `KiroIdeAdapter` — `framework = Framework.KIRO_IDE`, `repo_markers = (".kiro",)`, `frameworks = frozenset({KIRO_IDE})`.
- Binding naming: agent = filename stem of `.kiro/agents/*.md` (IDE dialect is md; `.json` files there belong to kiro-cli and are IGNORED here); hook (legacy single-file) = filename stem of `.kiro/hooks/*.kiro.hook`, hash of whole parsed JSON object; hook (aggregated) = `"{filename}:{hooks[i].name or i}"` for `.kiro/hooks/*.json` with top-level `{"version": ..., "hooks": [...]}`, hash of the per-hook fragment.

- [ ] **Step 1: Write the failing tests**

`tests/test_kiro_ide_adapter.py`:

```python
import json

from assetdeck.core.adapters.kiro_ide import KiroIdeAdapter
from assetdeck.core.model import AssetKind, Container, Framework


def test_discovers_md_agents_only(tmp_path):
    agents = tmp_path / ".kiro" / "agents"
    agents.mkdir(parents=True)
    (agents / "reviewer.md").write_text("---\nname: reviewer\ndescription: r\n---\nReview.\n")
    (agents / "cli-agent.json").write_text('{"name": "cli-agent"}')
    result = KiroIdeAdapter().discover(Container.repo(tmp_path))
    (agent,) = [i for i in result.instances if i.kind is AssetKind.AGENT]
    assert agent.name == "reviewer"
    assert agent.frameworks == frozenset({Framework.KIRO_IDE})


def test_discovers_legacy_kiro_hook_files(tmp_path):
    hooks = tmp_path / ".kiro" / "hooks"
    hooks.mkdir(parents=True)
    (hooks / "on-save.kiro.hook").write_text(json.dumps(
        {"enabled": True, "name": "on-save",
         "when": {"type": "fileEdited", "patterns": ["**/*.py"]},
         "then": {"type": "askAgent", "prompt": "lint it"}}))
    result = KiroIdeAdapter().discover(Container.repo(tmp_path))
    (hook,) = [i for i in result.instances if i.kind is AssetKind.HOOK]
    assert hook.name == "on-save"


def test_discovers_aggregated_hook_files(tmp_path):
    hooks = tmp_path / ".kiro" / "hooks"
    hooks.mkdir(parents=True)
    (hooks / "quality.json").write_text(json.dumps({"version": "v1", "hooks": [
        {"name": "fmt", "trigger": "PostFileSave",
         "action": {"type": "command", "command": "ruff format"}},
        {"trigger": "Stop", "action": {"type": "agent", "prompt": "summarize"}},
    ]}))
    result = KiroIdeAdapter().discover(Container.repo(tmp_path))
    names = sorted(i.name for i in result.instances if i.kind is AssetKind.HOOK)
    assert names == ["quality.json:1", "quality.json:fmt"]


def test_malformed_hook_file_is_a_notice(tmp_path):
    hooks = tmp_path / ".kiro" / "hooks"
    hooks.mkdir(parents=True)
    (hooks / "bad.kiro.hook").write_text("{broken")
    result = KiroIdeAdapter().discover(Container.repo(tmp_path))
    assert result.instances == []
    assert any("bad.kiro.hook" in n for n in result.notices)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_kiro_ide_adapter.py -v` → FAIL (ModuleNotFoundError)

- [ ] **Step 3: Implement**

`assetdeck/core/adapters/kiro_ide.py`:

```python
"""Kiro IDE-only assets: markdown subagents and hook files. Two hook formats
exist in the wild (legacy *.kiro.hook single-file; current aggregated
{version, hooks[]} JSON) — read both, per spec §10."""
from __future__ import annotations

from pathlib import Path

from assetdeck.core.adapters.base import Adapter, DiscoveryResult
from assetdeck.core.adapters.kiro_shared import read_json_object
from assetdeck.core.hashing import hash_file, hash_json_fragment
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework

_FRAMEWORKS = frozenset({Framework.KIRO_IDE})


class KiroIdeAdapter(Adapter):
    framework = Framework.KIRO_IDE
    repo_markers = (".kiro",)

    def __init__(self, home: Path | None = None) -> None:
        self._home = home or Path.home()

    def _base_dir(self, container: Container) -> Path:
        root = self._home if container.is_global else container.repo_path
        return root / ".kiro"

    def _instance(self, kind: AssetKind, name: str, container: Container,
                  path: Path, content_hash: str) -> AssetInstance:
        return AssetInstance(kind=kind, name=name, container=container,
                             frameworks=_FRAMEWORKS, path=path,
                             content_hash=content_hash)

    def discover(self, container: Container) -> DiscoveryResult:
        result = DiscoveryResult()
        base = self._base_dir(container)
        self._discover_agents(base / "agents", container, result)
        self._discover_hooks(base / "hooks", container, result)
        return result

    def _discover_agents(self, agents_dir: Path, container: Container,
                         result: DiscoveryResult) -> None:
        if not agents_dir.is_dir():
            return
        try:
            files = sorted(agents_dir.glob("*.md"), key=lambda p: p.name)
        except OSError as e:
            result.notices.append(f"{agents_dir}: unreadable ({e}) — skipped")
            return
        for f in files:
            try:
                result.instances.append(self._instance(
                    AssetKind.AGENT, f.stem, container, f, hash_file(f)))
            except OSError as e:
                result.notices.append(f"{f}: unreadable ({e}) — skipped")

    def _discover_hooks(self, hooks_dir: Path, container: Container,
                        result: DiscoveryResult) -> None:
        if not hooks_dir.is_dir():
            return
        try:
            files = sorted(
                (p for p in hooks_dir.iterdir() if p.is_file()),
                key=lambda p: p.name)
        except OSError as e:
            result.notices.append(f"{hooks_dir}: unreadable ({e}) — skipped")
            return
        for f in files:
            if f.name.endswith(".kiro.hook"):
                self._legacy_hook(f, container, result)
            elif f.suffix == ".json":
                self._aggregated_hooks(f, container, result)

    def _legacy_hook(self, f: Path, container: Container,
                     result: DiscoveryResult) -> None:
        data = read_json_object(f, result)
        if data is None:
            return
        name = data.get("name") if isinstance(data.get("name"), str) else None
        stem = f.name[: -len(".kiro.hook")]
        result.instances.append(self._instance(
            AssetKind.HOOK, name or stem, container, f, hash_json_fragment(data)))

    def _aggregated_hooks(self, f: Path, container: Container,
                          result: DiscoveryResult) -> None:
        data = read_json_object(f, result)
        if data is None:
            return
        hooks = data.get("hooks")
        if not isinstance(hooks, list):
            return
        for i, hook in enumerate(hooks):
            label = hook.get("name") if isinstance(hook, dict) else None
            result.instances.append(self._instance(
                AssetKind.HOOK, f"{f.name}:{label or i}", container, f,
                hash_json_fragment(hook)))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_kiro_ide_adapter.py -v` → PASS (4), then full suite (62 expected).

- [ ] **Step 5: Commit**

```bash
git add assetdeck/core/adapters/kiro_ide.py tests/test_kiro_ide_adapter.py
git commit -m "feat: kiro ide adapter (md subagents, legacy and aggregated hook files)"
```

---

### Task 3: KiroCliAdapter (json agents, prompts→command, embedded hooks)

**Files:**
- Create: `assetdeck/core/adapters/kiro_cli.py`
- Test: `tests/test_kiro_cli_adapter.py`

**Interfaces:**
- Consumes: `base`, `hashing`, `kiro_shared.read_json_object`.
- Produces: `KiroCliAdapter` — `framework = Framework.KIRO_CLI`, `repo_markers = (".kiro",)`, `frameworks = frozenset({KIRO_CLI})`.
- Binding naming: agent = filename stem of `.kiro/agents/*.json` (hash of parsed JSON); command = filename stem of `.kiro/prompts/*.md` (hash of file); hook = `"{agent-file}:{trigger}[{i}]"` for each entry in an agent JSON's `hooks` object (`{"trigger": [hookobj, ...]}` or `{"trigger": hookobj}` — normalize single object to index 0), path = the agent file, hash of the hook fragment.

- [ ] **Step 1: Write the failing tests**

`tests/test_kiro_cli_adapter.py`:

```python
import json

from assetdeck.core.adapters.kiro_cli import KiroCliAdapter
from assetdeck.core.model import AssetKind, Container, Framework


def test_discovers_json_agents_and_embedded_hooks(tmp_path):
    agents = tmp_path / ".kiro" / "agents"
    agents.mkdir(parents=True)
    (agents / "deploy.json").write_text(json.dumps({
        "name": "deploy", "description": "deploys",
        "prompt": "You deploy things.",
        "hooks": {
            "preToolUse": [{"command": "check.sh", "matcher": "@git"}],
            "agentSpawn": {"command": "hello.sh"},
        },
    }))
    (agents / "ide-agent.md").write_text("---\nname: ide\n---\nIgnore me.\n")
    result = KiroCliAdapter().discover(Container.repo(tmp_path))
    (agent,) = [i for i in result.instances if i.kind is AssetKind.AGENT]
    assert agent.name == "deploy"
    assert agent.frameworks == frozenset({Framework.KIRO_CLI})
    hook_names = sorted(i.name for i in result.instances if i.kind is AssetKind.HOOK)
    assert hook_names == ["deploy.json:agentSpawn[0]", "deploy.json:preToolUse[0]"]


def test_discovers_prompts_as_commands(tmp_path):
    prompts = tmp_path / ".kiro" / "prompts"
    prompts.mkdir(parents=True)
    (prompts / "standup.md").write_text("Summarize my day.\n")
    result = KiroCliAdapter().discover(Container.repo(tmp_path))
    (cmd,) = [i for i in result.instances if i.kind is AssetKind.COMMAND]
    assert cmd.name == "standup"


def test_malformed_agent_json_is_a_notice(tmp_path):
    agents = tmp_path / ".kiro" / "agents"
    agents.mkdir(parents=True)
    (agents / "bad.json").write_text("{broken")
    result = KiroCliAdapter().discover(Container.repo(tmp_path))
    assert result.instances == []
    assert any("bad.json" in n for n in result.notices)


def test_global_scope(tmp_path):
    home = tmp_path / "home"
    prompts = home / ".kiro" / "prompts"
    prompts.mkdir(parents=True)
    (prompts / "g.md").write_text("global prompt\n")
    result = KiroCliAdapter(home=home).discover(Container.global_scope())
    assert [(i.kind, i.name) for i in result.instances] == [(AssetKind.COMMAND, "g")]
```

- [ ] **Step 2: Run tests to verify they fail** — `python -m pytest tests/test_kiro_cli_adapter.py -v` → FAIL

- [ ] **Step 3: Implement**

`assetdeck/core/adapters/kiro_cli.py`:

```python
"""Kiro CLI-only assets: JSON agent configs (a different dialect from the
IDE's markdown subagents), saved prompts, and hooks embedded in agent JSON."""
from __future__ import annotations

from pathlib import Path

from assetdeck.core.adapters.base import Adapter, DiscoveryResult
from assetdeck.core.adapters.kiro_shared import read_json_object
from assetdeck.core.hashing import hash_file, hash_json_fragment
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework

_FRAMEWORKS = frozenset({Framework.KIRO_CLI})


class KiroCliAdapter(Adapter):
    framework = Framework.KIRO_CLI
    repo_markers = (".kiro",)

    def __init__(self, home: Path | None = None) -> None:
        self._home = home or Path.home()

    def _base_dir(self, container: Container) -> Path:
        root = self._home if container.is_global else container.repo_path
        return root / ".kiro"

    def _instance(self, kind: AssetKind, name: str, container: Container,
                  path: Path, content_hash: str) -> AssetInstance:
        return AssetInstance(kind=kind, name=name, container=container,
                             frameworks=_FRAMEWORKS, path=path,
                             content_hash=content_hash)

    def discover(self, container: Container) -> DiscoveryResult:
        result = DiscoveryResult()
        base = self._base_dir(container)
        self._discover_agents(base / "agents", container, result)
        self._discover_prompts(base / "prompts", container, result)
        return result

    def _discover_agents(self, agents_dir: Path, container: Container,
                         result: DiscoveryResult) -> None:
        if not agents_dir.is_dir():
            return
        try:
            files = sorted(agents_dir.glob("*.json"), key=lambda p: p.name)
        except OSError as e:
            result.notices.append(f"{agents_dir}: unreadable ({e}) — skipped")
            return
        for f in files:
            data = read_json_object(f, result)
            if data is None:
                continue
            result.instances.append(self._instance(
                AssetKind.AGENT, f.stem, container, f, hash_json_fragment(data)))
            self._embedded_hooks(f, data, container, result)

    def _embedded_hooks(self, f: Path, data: dict, container: Container,
                        result: DiscoveryResult) -> None:
        hooks = data.get("hooks")
        if not isinstance(hooks, dict):
            return
        for trigger, entries in sorted(hooks.items()):
            if isinstance(entries, dict):
                entries = [entries]
            if not isinstance(entries, list):
                continue
            for i, entry in enumerate(entries):
                result.instances.append(self._instance(
                    AssetKind.HOOK, f"{f.name}:{trigger}[{i}]", container, f,
                    hash_json_fragment(entry)))

    def _discover_prompts(self, prompts_dir: Path, container: Container,
                          result: DiscoveryResult) -> None:
        if not prompts_dir.is_dir():
            return
        try:
            files = sorted(prompts_dir.glob("*.md"), key=lambda p: p.name)
        except OSError as e:
            result.notices.append(f"{prompts_dir}: unreadable ({e}) — skipped")
            return
        for f in files:
            try:
                result.instances.append(self._instance(
                    AssetKind.COMMAND, f.stem, container, f, hash_file(f)))
            except OSError as e:
                result.notices.append(f"{f}: unreadable ({e}) — skipped")
```

- [ ] **Step 4: Run tests to verify they pass** — 4 new; full suite 66 expected.

- [ ] **Step 5: Commit**

```bash
git add assetdeck/core/adapters/kiro_cli.py tests/test_kiro_cli_adapter.py
git commit -m "feat: kiro cli adapter (json agents, prompts, embedded hooks)"
```

---

### Task 4: CodexAdapter — file-shaped kinds (skills, prompts, context)

**Files:**
- Create: `assetdeck/core/adapters/codex.py`
- Test: `tests/test_codex_adapter.py`

**Interfaces:**
- Consumes: `base`, `hashing`, `kiro_shared.read_json_object` (Task 5 uses it).
- Produces: `CodexAdapter` — `framework = Framework.CODEX`, `repo_markers = (".codex", ".agents", "AGENTS.md")`, `frameworks = frozenset({CODEX})`.
- Binding naming:
  - skill = folder name; repo: `<repo>/.agents/skills/<n>/` (must contain SKILL.md); global: `<home>/.agents/skills/<n>/` PLUS legacy `<home>/.codex/skills/<n>/` (read-only; if the same name exists in both, `.agents` wins and a notice records the shadowed legacy copy).
  - command = filename stem of `<home>/.codex/prompts/*.md` — GLOBAL ONLY (repo containers yield no commands).
  - context = literal filename for `<repo>/AGENTS.md` and `<repo>/AGENTS.override.md`; global: `<home>/.codex/AGENTS.md` / `AGENTS.override.md`.

- [ ] **Step 1: Write the failing tests**

`tests/test_codex_adapter.py`:

```python
from assetdeck.core.adapters.codex import CodexAdapter
from assetdeck.core.model import AssetKind, Container, Framework


def make_skill(base, name):
    d = base / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: d\n---\nX.\n")


def test_repo_skills_and_context(tmp_path):
    make_skill(tmp_path / ".agents" / "skills", "repo-skill")
    (tmp_path / "AGENTS.md").write_text("# instructions\n")
    (tmp_path / "AGENTS.override.md").write_text("# override\n")
    result = CodexAdapter().discover(Container.repo(tmp_path))
    got = {(i.kind, i.name) for i in result.instances}
    assert got == {
        (AssetKind.SKILL, "repo-skill"),
        (AssetKind.CONTEXT, "AGENTS.md"),
        (AssetKind.CONTEXT, "AGENTS.override.md"),
    }
    assert all(i.frameworks == frozenset({Framework.CODEX}) for i in result.instances)


def test_repo_scope_has_no_commands(tmp_path):
    result = CodexAdapter().discover(Container.repo(tmp_path))
    assert [i for i in result.instances if i.kind is AssetKind.COMMAND] == []


def test_global_skills_agents_dir_wins_over_legacy(tmp_path):
    home = tmp_path / "home"
    make_skill(home / ".agents" / "skills", "dup-skill")
    make_skill(home / ".codex" / "skills", "dup-skill")
    make_skill(home / ".codex" / "skills", "legacy-only")
    result = CodexAdapter(home=home).discover(Container.global_scope())
    skills = {i.name: i for i in result.instances if i.kind is AssetKind.SKILL}
    assert set(skills) == {"dup-skill", "legacy-only"}
    assert ".agents" in str(skills["dup-skill"].path)
    assert any("dup-skill" in n and "legacy" in n.lower() for n in result.notices)


def test_global_prompts_and_context(tmp_path):
    home = tmp_path / "home"
    prompts = home / ".codex" / "prompts"
    prompts.mkdir(parents=True)
    (prompts / "review.md").write_text("---\ndescription: review\n---\nReview $1.\n")
    (home / ".codex" / "AGENTS.md").write_text("global instructions\n")
    result = CodexAdapter(home=home).discover(Container.global_scope())
    got = {(i.kind, i.name) for i in result.instances}
    assert (AssetKind.COMMAND, "review") in got
    assert (AssetKind.CONTEXT, "AGENTS.md") in got
```

- [ ] **Step 2: Run tests to verify they fail** — FAIL (ModuleNotFoundError)

- [ ] **Step 3: Implement**

`assetdeck/core/adapters/codex.py`:

```python
"""OpenAI Codex adapter. Skills live under .agents/skills (cross-tool standard
location) with legacy ~/.codex/skills read-only; prompts are global-only and
deprecated upstream; context is AGENTS.md / AGENTS.override.md.
v1 carry-forwards (spec plan 2 constraints): repo-root .agents/skills only
(no parent-dir walk); no CODEX_HOME override; [hooks]-in-config.toml unread."""
from __future__ import annotations

from pathlib import Path

from assetdeck.core.adapters.base import Adapter, DiscoveryResult
from assetdeck.core.hashing import hash_dir, hash_file
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework

_FRAMEWORKS = frozenset({Framework.CODEX})

_CONTEXT_NAMES = ("AGENTS.md", "AGENTS.override.md")


class CodexAdapter(Adapter):
    framework = Framework.CODEX
    repo_markers = (".codex", ".agents", "AGENTS.md")

    def __init__(self, home: Path | None = None) -> None:
        self._home = home or Path.home()

    def _instance(self, kind: AssetKind, name: str, container: Container,
                  path: Path, content_hash: str) -> AssetInstance:
        return AssetInstance(kind=kind, name=name, container=container,
                             frameworks=_FRAMEWORKS, path=path,
                             content_hash=content_hash)

    def discover(self, container: Container) -> DiscoveryResult:
        result = DiscoveryResult()
        if container.is_global:
            seen = self._discover_skill_dir(
                self._home / ".agents" / "skills", container, result, seen=set())
            self._discover_skill_dir(
                self._home / ".codex" / "skills", container, result,
                seen=seen, legacy=True)
            self._discover_md_files(
                self._home / ".codex" / "prompts", AssetKind.COMMAND,
                container, result)
            self._discover_context(self._home / ".codex", container, result)
        else:
            self._discover_skill_dir(
                container.repo_path / ".agents" / "skills", container, result,
                seen=set())
            self._discover_context(container.repo_path, container, result)
        return result

    def _discover_skill_dir(self, skills_dir: Path, container: Container,
                            result: DiscoveryResult, seen: set[str],
                            legacy: bool = False) -> set[str]:
        if not skills_dir.is_dir():
            return seen
        try:
            entries = sorted(skills_dir.iterdir(), key=lambda p: p.name)
        except OSError as e:
            result.notices.append(f"{skills_dir}: unreadable ({e}) — skipped")
            return seen
        for entry in entries:
            try:
                if not entry.is_dir():
                    continue
                if not (entry / "SKILL.md").is_file():
                    result.notices.append(
                        f"{entry}: skill folder without SKILL.md — skipped")
                    continue
                if entry.name in seen:
                    result.notices.append(
                        f"{entry}: legacy copy shadowed by .agents/skills — skipped")
                    continue
                seen.add(entry.name)
                result.instances.append(self._instance(
                    AssetKind.SKILL, entry.name, container, entry,
                    hash_dir(entry)))
            except OSError as e:
                result.notices.append(f"{entry}: unreadable ({e}) — skipped")
        return seen

    def _discover_md_files(self, root: Path, kind: AssetKind,
                           container: Container, result: DiscoveryResult) -> None:
        if not root.is_dir():
            return
        try:
            files = sorted(root.glob("*.md"), key=lambda p: p.name)
        except OSError as e:
            result.notices.append(f"{root}: unreadable ({e}) — skipped")
            return
        for f in files:
            try:
                result.instances.append(self._instance(
                    kind, f.stem, container, f, hash_file(f)))
            except OSError as e:
                result.notices.append(f"{f}: unreadable ({e}) — skipped")

    def _discover_context(self, root: Path, container: Container,
                          result: DiscoveryResult) -> None:
        for name in _CONTEXT_NAMES:
            path = root / name
            try:
                if path.is_file():
                    result.instances.append(self._instance(
                        AssetKind.CONTEXT, name, container, path,
                        hash_file(path)))
            except OSError as e:
                result.notices.append(f"{path}: unreadable ({e}) — skipped")
```

- [ ] **Step 4: Run tests to verify they pass** — 4 new; full suite 70 expected.

- [ ] **Step 5: Commit**

```bash
git add assetdeck/core/adapters/codex.py tests/test_codex_adapter.py
git commit -m "feat: codex adapter file-shaped kinds (skills incl legacy, prompts, agents.md)"
```

---

### Task 5: CodexAdapter — config-embedded kinds (config.toml MCP, agents TOML, hooks.json)

**Files:**
- Modify: `assetdeck/core/adapters/codex.py`
- Test: `tests/test_codex_adapter_embedded.py`

**Interfaces:**
- Consumes: stdlib `tomllib` (read-only TOML), `hash_json_fragment`, `read_json_object` from kiro_shared.
- Produces — binding naming:
  - mcp_server = table key from `[mcp_servers.<id>]` in `<repo>/.codex/config.toml` or `<home>/.codex/config.toml`; path = the config.toml; hash = `hash_json_fragment` of the table's dict.
  - agent = filename stem of `.codex/agents/*.toml` (repo and global `<home>/.codex/agents/`); hash = `hash_json_fragment` of parsed TOML dict.
  - hook = `"{filename}:{event}[{i}]"` per matcher-group entry in `hooks.json` (repo `.codex/hooks.json`, global `<home>/.codex/hooks.json`) — same shape convention as the Claude adapter.
  - Malformed TOML → notice.

- [ ] **Step 1: Write the failing tests**

`tests/test_codex_adapter_embedded.py`:

```python
import json

from assetdeck.core.adapters.codex import CodexAdapter
from assetdeck.core.hashing import hash_json_fragment
from assetdeck.core.model import AssetKind, Container


def test_discovers_mcp_from_config_toml(tmp_path):
    codex = tmp_path / ".codex"
    codex.mkdir()
    (codex / "config.toml").write_text(
        'model = "gpt-5"\n'
        '[mcp_servers.github]\ncommand = "npx"\nargs = ["server-github"]\n'
        '[mcp_servers.docs]\nurl = "https://example.com/mcp"\n')
    result = CodexAdapter().discover(Container.repo(tmp_path))
    mcp = {i.name: i for i in result.instances if i.kind is AssetKind.MCP_SERVER}
    assert set(mcp) == {"github", "docs"}
    assert mcp["github"].content_hash == hash_json_fragment(
        {"command": "npx", "args": ["server-github"]})


def test_discovers_toml_agents(tmp_path):
    agents = tmp_path / ".codex" / "agents"
    agents.mkdir(parents=True)
    (agents / "researcher.toml").write_text(
        'name = "researcher"\ndescription = "digs"\n'
        'developer_instructions = "You research."\n')
    result = CodexAdapter().discover(Container.repo(tmp_path))
    (agent,) = [i for i in result.instances if i.kind is AssetKind.AGENT]
    assert agent.name == "researcher"


def test_discovers_hooks_json(tmp_path):
    codex = tmp_path / ".codex"
    codex.mkdir()
    (codex / "hooks.json").write_text(json.dumps({
        "PreToolUse": [{"matcher": "shell",
                        "hooks": [{"type": "command", "command": "guard.sh"}]}],
        "Stop": [{"hooks": [{"type": "command", "command": "bye.sh"}]}],
    }))
    result = CodexAdapter().discover(Container.repo(tmp_path))
    names = sorted(i.name for i in result.instances if i.kind is AssetKind.HOOK)
    assert names == ["hooks.json:PreToolUse[0]", "hooks.json:Stop[0]"]


def test_malformed_toml_is_a_notice(tmp_path):
    codex = tmp_path / ".codex"
    codex.mkdir()
    (codex / "config.toml").write_text("[unclosed\n")
    result = CodexAdapter().discover(Container.repo(tmp_path))
    assert [i for i in result.instances if i.kind is AssetKind.MCP_SERVER] == []
    assert any("config.toml" in n for n in result.notices)


def test_global_embedded(tmp_path):
    home = tmp_path / "home"
    codex = home / ".codex"
    agents = codex / "agents"
    agents.mkdir(parents=True)
    (codex / "config.toml").write_text('[mcp_servers.tools]\ncommand = "uvx"\n')
    (agents / "helper.toml").write_text('name = "helper"\n')
    result = CodexAdapter(home=home).discover(Container.global_scope())
    got = {(i.kind, i.name) for i in result.instances}
    assert (AssetKind.MCP_SERVER, "tools") in got
    assert (AssetKind.AGENT, "helper") in got
```

- [ ] **Step 2: Run tests to verify they fail** — FAIL (no MCP/agent/hook instances)

- [ ] **Step 3: Extend the adapter**

Add imports to `codex.py`: `import tomllib`, `from assetdeck.core.adapters.kiro_shared import read_json_object`, `from assetdeck.core.hashing import hash_json_fragment`.

Extend `discover` — global branch gains:

```python
            self._discover_mcp(self._home / ".codex" / "config.toml", container, result)
            self._discover_toml_agents(self._home / ".codex" / "agents", container, result)
            self._discover_hooks(self._home / ".codex" / "hooks.json", container, result)
```

repo branch gains:

```python
            self._discover_mcp(container.repo_path / ".codex" / "config.toml", container, result)
            self._discover_toml_agents(container.repo_path / ".codex" / "agents", container, result)
            self._discover_hooks(container.repo_path / ".codex" / "hooks.json", container, result)
```

New methods:

```python
    def _read_toml(self, path: Path, result: DiscoveryResult) -> dict | None:
        if not path.is_file():
            return None
        try:
            return tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
            result.notices.append(f"{path}: unreadable ({e}) — skipped")
            return None

    def _discover_mcp(self, config_path: Path, container: Container,
                      result: DiscoveryResult) -> None:
        data = self._read_toml(config_path, result)
        if data is None:
            return
        servers = data.get("mcp_servers")
        if not isinstance(servers, dict):
            return
        for server_id, cfg in sorted(servers.items()):
            result.instances.append(self._instance(
                AssetKind.MCP_SERVER, server_id, container, config_path,
                hash_json_fragment(cfg)))

    def _discover_toml_agents(self, agents_dir: Path, container: Container,
                              result: DiscoveryResult) -> None:
        if not agents_dir.is_dir():
            return
        try:
            files = sorted(agents_dir.glob("*.toml"), key=lambda p: p.name)
        except OSError as e:
            result.notices.append(f"{agents_dir}: unreadable ({e}) — skipped")
            return
        for f in files:
            data = self._read_toml(f, result)
            if data is None:
                continue
            result.instances.append(self._instance(
                AssetKind.AGENT, f.stem, container, f, hash_json_fragment(data)))

    def _discover_hooks(self, hooks_path: Path, container: Container,
                        result: DiscoveryResult) -> None:
        data = read_json_object(hooks_path, result)
        if data is None:
            return
        for event, entries in sorted(data.items()):
            if not isinstance(entries, list):
                continue
            for i, entry in enumerate(entries):
                result.instances.append(self._instance(
                    AssetKind.HOOK, f"{hooks_path.name}:{event}[{i}]", container,
                    hooks_path, hash_json_fragment(entry)))
```

- [ ] **Step 4: Run all tests** — 5 new; full suite 75 expected.

- [ ] **Step 5: Commit**

```bash
git add assetdeck/core/adapters/codex.py tests/test_codex_adapter_embedded.py
git commit -m "feat: codex adapter config-embedded kinds (toml mcp, toml agents, hooks.json)"
```

---

### Task 6: Registration + multi-framework integration + real-machine smoke

**Files:**
- Modify: `assetdeck/core/scanner.py` (ADAPTERS registry only)
- Test: `tests/test_scanner_multiframework.py`

**Interfaces:**
- `ADAPTERS = [ClaudeAdapter, KiroSharedAdapter, KiroIdeAdapter, KiroCliAdapter, CodexAdapter]`.
- Scanner code is otherwise UNTOUCHED — markers come from `repo_markers` automatically.

- [ ] **Step 1: Write the failing test**

`tests/test_scanner_multiframework.py`:

```python
import json

from assetdeck.core.model import AssetKind, Container, Framework
from assetdeck.core.scanner import ADAPTERS, scan


def test_all_five_adapters_registered():
    names = [a.__name__ for a in ADAPTERS]
    assert names == ["ClaudeAdapter", "KiroSharedAdapter", "KiroIdeAdapter",
                     "KiroCliAdapter", "CodexAdapter"]


def test_polyglot_repo_inventories_every_framework(tmp_path):
    root = tmp_path / "github"
    repo = root / "poly"
    # claude
    cs = repo / ".claude" / "skills" / "c-skill"
    cs.mkdir(parents=True)
    (cs / "SKILL.md").write_text("---\nname: c-skill\ndescription: d\n---\nC.\n")
    # kiro shared skill
    ks = repo / ".kiro" / "skills" / "k-skill"
    ks.mkdir(parents=True)
    (ks / "SKILL.md").write_text("---\nname: k-skill\ndescription: d\n---\nK.\n")
    # kiro cli agent
    ka = repo / ".kiro" / "agents"
    ka.mkdir(parents=True)
    (ka / "cli.json").write_text(json.dumps({"name": "cli"}))
    # codex
    (repo / "AGENTS.md").write_text("# poly\n")
    result = scan([root], home=tmp_path / "home")
    by_name = {i.name: i for i in result.instances}
    assert by_name["c-skill"].frameworks == frozenset({Framework.CLAUDE})
    assert by_name["k-skill"].frameworks == frozenset(
        {Framework.KIRO_IDE, Framework.KIRO_CLI})
    assert by_name["cli"].frameworks == frozenset({Framework.KIRO_CLI})
    assert by_name["AGENTS.md"].frameworks == frozenset({Framework.CODEX})


def test_kiro_only_repo_is_discovered(tmp_path):
    root = tmp_path / "github"
    ks = root / "kiro-repo" / ".kiro" / "skills" / "solo"
    ks.mkdir(parents=True)
    (ks / "SKILL.md").write_text("---\nname: solo\ndescription: d\n---\nS.\n")
    result = scan([root], home=tmp_path / "home")
    assert {i.name for i in result.instances if i.kind is AssetKind.SKILL} == {"solo"}


def test_shared_kiro_skill_is_one_instance_not_two(tmp_path):
    root = tmp_path / "github"
    ks = root / "r" / ".kiro" / "skills" / "once"
    ks.mkdir(parents=True)
    (ks / "SKILL.md").write_text("---\nname: once\ndescription: d\n---\nO.\n")
    result = scan([root], home=tmp_path / "home")
    assert len([i for i in result.instances if i.name == "once"]) == 1
```

- [ ] **Step 2: Run to verify failure** — registry test fails (only ClaudeAdapter).

- [ ] **Step 3: Implement** — in `assetdeck/core/scanner.py`, import the four new adapters and set:

```python
ADAPTERS: list[type[Adapter]] = [
    ClaudeAdapter,
    KiroSharedAdapter,
    KiroIdeAdapter,
    KiroCliAdapter,
    CodexAdapter,
]
```

- [ ] **Step 4: Run all tests** — 4 new; full suite 79 expected.

- [ ] **Step 5: Real-machine smoke** — `python -m assetdeck.cli ls | wc -l` (expect ≥155; global `~/.codex` rules/config may add entries), and `python -m assetdeck.cli ls 2>&1 >/dev/null` to check notices are sane. Record output sample in the report. READ-ONLY.

- [ ] **Step 6: Commit**

```bash
git add assetdeck/core/scanner.py tests/test_scanner_multiframework.py
git commit -m "feat: register kiro and codex adapters in the scanner"
```

---

## Plan 2 exit criteria

- Full suite green (79 expected).
- `assetdeck ls` on this machine shows Claude assets as before PLUS any real `~/.codex` global assets; polyglot fixture test proves all four frameworks inventory together.
- No writes to any framework directory.
- Carry-forwards recorded: nested `.agents/skills` walk; ~~`AGENTS.md` multi-framework tagging~~ (done post-v1: repo AGENTS.md tagged `codex+kiro-cli`); `CODEX_HOME`/`KIRO_HOME`; `[hooks]` in config.toml.
