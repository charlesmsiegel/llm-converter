# assetdeck Plan 1/5: Core Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A pip-installable `assetdeck` package that scans configured roots plus the Claude global directory and prints a full inventory of Claude Code assets via `assetdeck ls`.

**Architecture:** Pure-Python core (`assetdeck/core/`) with no web imports: a frozen-dataclass asset model, content-normalized hashing, a Claude adapter that owns all Claude path/format knowledge, and a scanner that walks roots and emits asset instances. A thin argparse CLI sits on top. Later plans add the other three framework adapters, transfer/provenance, IR translation, and the web GUI — nothing in this plan may block those (see spec §3 invariants).

**Tech Stack:** Python ≥3.11, PyYAML (only runtime dep this plan), pytest, hatchling build backend.

**Spec:** `docs/superpowers/specs/2026-07-09-assetdeck-design.md` — the invariants in §3 and CLAUDE.md are binding.

## Global Constraints

- Python ≥3.11; pure-Python dependencies only. This plan: `pyyaml` runtime, `pytest` dev.
- Adapters own ALL framework knowledge — no framework path or format outside `assetdeck/core/adapters/`.
- Inventory is never persisted; every scan reads disk fresh.
- Paths are normalized inside `core/model.py` only. Windows-first dev machine; all code must also be POSIX-correct (use `pathlib`, never string paths; use `as_posix()` for display/names).
- Hashing is content-normalized: CRLF→LF before hashing text so line-ending churn never reads as drift.
- Read-only plan: nothing in this plan writes to any framework directory. `~/.assetdeck/config.json` is the only file written, and only by explicit `save_settings`.
- Frequent commits; every task ends committed with tests passing.

---

### Task 1: Package skeleton + core model

**Files:**
- Create: `pyproject.toml`
- Create: `.gitignore`
- Create: `assetdeck/__init__.py`
- Create: `assetdeck/core/__init__.py`
- Create: `assetdeck/core/model.py`
- Test: `tests/test_model.py`

**Interfaces:**
- Consumes: nothing (first task).
- Produces (used by every later task):
  - `Framework(StrEnum)`: `CLAUDE="claude"`, `KIRO_IDE="kiro-ide"`, `KIRO_CLI="kiro-cli"`, `CODEX="codex"`
  - `AssetKind(StrEnum)`: `SKILL="skill"`, `AGENT="agent"`, `COMMAND="command"`, `HOOK="hook"`, `MCP_SERVER="mcp_server"`, `CONTEXT="context"`
  - `Container` frozen dataclass: `repo_path: Path | None` (None ⇒ global scope); properties `is_global: bool`, `label: str`; classmethods `global_scope()`, `repo(path)`. Constructor resolves `repo_path` via `Path.resolve()`.
  - `AssetInstance` frozen dataclass: `kind: AssetKind`, `name: str`, `container: Container`, `frameworks: frozenset[Framework]`, `path: Path`, `content_hash: str`

- [ ] **Step 1: Write project scaffolding**

`pyproject.toml`:

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "assetdeck"
version = "0.1.0"
description = "Inventory, move, and translate AI coding-assistant assets across repos and frameworks"
requires-python = ">=3.11"
dependencies = ["pyyaml>=6.0"]

[project.optional-dependencies]
dev = ["pytest>=8.0"]

[project.scripts]
assetdeck = "assetdeck.cli:main"

[tool.hatch.build.targets.wheel]
packages = ["assetdeck"]

[tool.pytest.ini_options]
testpaths = ["tests"]
```

`.gitignore`:

```
__pycache__/
*.egg-info/
.venv/
dist/
.pytest_cache/
```

`assetdeck/__init__.py` and `assetdeck/core/__init__.py`: empty files.

- [ ] **Step 2: Write the failing test**

`tests/test_model.py`:

```python
from pathlib import Path

from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework


def test_framework_values():
    assert Framework.CLAUDE == "claude"
    assert Framework.KIRO_IDE == "kiro-ide"
    assert Framework.KIRO_CLI == "kiro-cli"
    assert Framework.CODEX == "codex"


def test_global_container():
    c = Container.global_scope()
    assert c.is_global
    assert c.repo_path is None
    assert c.label == "global"


def test_repo_container_resolves_path(tmp_path):
    c = Container.repo(tmp_path)
    assert not c.is_global
    assert c.repo_path == tmp_path.resolve()
    assert c.label == tmp_path.name


def test_containers_are_hashable_and_equal(tmp_path):
    assert Container.repo(tmp_path) == Container.repo(tmp_path)
    assert len({Container.repo(tmp_path), Container.global_scope()}) == 2


def test_asset_instance_is_frozen_and_hashable(tmp_path):
    inst = AssetInstance(
        kind=AssetKind.SKILL,
        name="my-skill",
        container=Container.repo(tmp_path),
        frameworks=frozenset({Framework.CLAUDE}),
        path=tmp_path / ".claude" / "skills" / "my-skill",
        content_hash="abc123",
    )
    assert inst.kind is AssetKind.SKILL
    assert Framework.CLAUDE in inst.frameworks
    assert hash(inst)
```

- [ ] **Step 3: Run test to verify it fails**

Run: `python -m pytest tests/test_model.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'assetdeck.core.model'`

(First install the package: `python -m pip install -e .[dev]`)

- [ ] **Step 4: Write minimal implementation**

`assetdeck/core/model.py`:

```python
"""Framework-neutral asset model. The ONLY module that normalizes paths."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class Framework(StrEnum):
    CLAUDE = "claude"
    KIRO_IDE = "kiro-ide"
    KIRO_CLI = "kiro-cli"
    CODEX = "codex"


class AssetKind(StrEnum):
    SKILL = "skill"
    AGENT = "agent"
    COMMAND = "command"
    HOOK = "hook"
    MCP_SERVER = "mcp_server"
    CONTEXT = "context"


@dataclass(frozen=True)
class Container:
    """Where assets live: a repo directory, or the user's global scope."""

    repo_path: Path | None

    @classmethod
    def global_scope(cls) -> Container:
        return cls(repo_path=None)

    @classmethod
    def repo(cls, path: Path) -> Container:
        return cls(repo_path=Path(path).resolve())

    @property
    def is_global(self) -> bool:
        return self.repo_path is None

    @property
    def label(self) -> str:
        return "global" if self.repo_path is None else self.repo_path.name


@dataclass(frozen=True)
class AssetInstance:
    """One asset at one location. frameworks is a set because the two Kiros
    share some files on disk (spec §4); such files yield ONE instance."""

    kind: AssetKind
    name: str
    container: Container
    frameworks: frozenset[Framework]
    path: Path
    content_hash: str
```

- [ ] **Step 5: Run test to verify it passes**

Run: `python -m pytest tests/test_model.py -v`
Expected: PASS (6 tests)

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml .gitignore assetdeck/ tests/
git commit -m "feat: package skeleton and core asset model"
```

---

### Task 2: Content-normalized hashing

**Files:**
- Create: `assetdeck/core/hashing.py`
- Test: `tests/test_hashing.py`

**Interfaces:**
- Consumes: nothing from other modules.
- Produces (used by adapters in Task 4/5 and all later adapter plans):
  - `hash_bytes(data: bytes) -> str` — sha256 hex of data with CRLF normalized to LF
  - `hash_file(path: Path) -> str` — `hash_bytes` of file contents
  - `hash_dir(path: Path) -> str` — deterministic hash of all files under a directory (sorted relative POSIX paths + each file's normalized contents)
  - `hash_json_fragment(obj: object) -> str` — sha256 hex of `json.dumps(obj, sort_keys=True, separators=(",", ":"))` — for config-embedded assets (hooks, MCP servers)

- [ ] **Step 1: Write the failing test**

`tests/test_hashing.py`:

```python
from assetdeck.core.hashing import hash_bytes, hash_dir, hash_file, hash_json_fragment


def test_crlf_and_lf_hash_identically():
    assert hash_bytes(b"a\r\nb\r\n") == hash_bytes(b"a\nb\n")


def test_different_content_differs():
    assert hash_bytes(b"a") != hash_bytes(b"b")


def test_hash_file(tmp_path):
    f = tmp_path / "x.md"
    f.write_bytes(b"hello\r\n")
    g = tmp_path / "y.md"
    g.write_bytes(b"hello\n")
    assert hash_file(f) == hash_file(g)


def test_hash_dir_ignores_line_endings_and_orders_deterministically(tmp_path):
    d1 = tmp_path / "d1"
    d2 = tmp_path / "d2"
    for d, ending in ((d1, b"\r\n"), (d2, b"\n")):
        (d / "sub").mkdir(parents=True)
        (d / "SKILL.md").write_bytes(b"skill" + ending)
        (d / "sub" / "ref.md").write_bytes(b"ref" + ending)
    assert hash_dir(d1) == hash_dir(d2)


def test_hash_dir_sensitive_to_filenames(tmp_path):
    d1 = tmp_path / "d1"
    d2 = tmp_path / "d2"
    d1.mkdir()
    d2.mkdir()
    (d1 / "a.md").write_bytes(b"x")
    (d2 / "b.md").write_bytes(b"x")
    assert hash_dir(d1) != hash_dir(d2)


def test_hash_json_fragment_is_key_order_independent():
    assert hash_json_fragment({"a": 1, "b": [2]}) == hash_json_fragment({"b": [2], "a": 1})
    assert hash_json_fragment({"a": 1}) != hash_json_fragment({"a": 2})
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_hashing.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'assetdeck.core.hashing'`

- [ ] **Step 3: Write minimal implementation**

`assetdeck/core/hashing.py`:

```python
"""Content-normalized hashing (spec §4): CRLF never reads as drift."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


def hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def hash_file(path: Path) -> str:
    return hash_bytes(path.read_bytes())


def hash_dir(path: Path) -> str:
    h = hashlib.sha256()
    files = (p for p in path.rglob("*") if p.is_file())
    # sort by POSIX relative path string, NOT Path objects — Path ordering is
    # case-insensitive on Windows, which would make hashes platform-dependent
    for f in sorted(files, key=lambda p: p.relative_to(path).as_posix()):
        rel = f.relative_to(path).as_posix()
        h.update(rel.encode())
        h.update(b"\0")
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
        h.update(b"\0")
    return h.hexdigest()


def hash_json_fragment(obj: object) -> str:
    canonical = json.dumps(obj, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_hashing.py -v`
Expected: PASS (6 tests)

- [ ] **Step 5: Commit**

```bash
git add assetdeck/core/hashing.py tests/test_hashing.py
git commit -m "feat: content-normalized hashing for files, dirs, and json fragments"
```

---

### Task 3: Markdown frontmatter parsing

**Files:**
- Create: `assetdeck/core/frontmatter.py`
- Test: `tests/test_frontmatter.py`

**Interfaces:**
- Consumes: nothing from other modules (PyYAML external).
- Produces (used by adapters and, in Plan 4, translators):
  - `parse_frontmatter(text: str) -> tuple[dict, str]` — returns `(metadata, body)`. Files without frontmatter return `({}, text)`. Malformed YAML raises `FrontmatterError`.
  - `FrontmatterError(ValueError)`

- [ ] **Step 1: Write the failing test**

`tests/test_frontmatter.py`:

```python
import pytest

from assetdeck.core.frontmatter import FrontmatterError, parse_frontmatter


def test_parses_frontmatter_and_body():
    meta, body = parse_frontmatter("---\nname: x\ndescription: y\n---\nBody here.\n")
    assert meta == {"name": "x", "description": "y"}
    assert body == "Body here.\n"


def test_no_frontmatter_returns_empty_meta():
    meta, body = parse_frontmatter("Just a document.\n")
    assert meta == {}
    assert body == "Just a document.\n"


def test_crlf_frontmatter():
    meta, body = parse_frontmatter("---\r\nname: x\r\n---\r\nBody.\r\n")
    assert meta == {"name": "x"}
    assert body == "Body.\r\n"


def test_unclosed_frontmatter_raises():
    with pytest.raises(FrontmatterError):
        parse_frontmatter("---\nname: x\nBody with no closing fence.\n")


def test_non_mapping_frontmatter_raises():
    with pytest.raises(FrontmatterError):
        parse_frontmatter("---\n- just\n- a list\n---\nBody.\n")


def test_malformed_yaml_raises():
    with pytest.raises(FrontmatterError):
        parse_frontmatter("---\nname: [unclosed\n---\nBody.\n")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_frontmatter.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'assetdeck.core.frontmatter'`

- [ ] **Step 3: Write minimal implementation**

`assetdeck/core/frontmatter.py`:

```python
"""YAML frontmatter parsing for skills, agents, commands, steering."""
from __future__ import annotations

import re

import yaml

_FENCE = re.compile(r"^---\r?\n(.*?)^---\r?\n", re.DOTALL | re.MULTILINE)


class FrontmatterError(ValueError):
    pass


def parse_frontmatter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    m = _FENCE.match(text)
    if m is None:
        raise FrontmatterError("frontmatter fence opened but never closed")
    try:
        meta = yaml.safe_load(m.group(1))
    except yaml.YAMLError as e:
        raise FrontmatterError(f"invalid YAML in frontmatter: {e}") from e
    if meta is None:
        meta = {}
    if not isinstance(meta, dict):
        raise FrontmatterError("frontmatter must be a YAML mapping")
    return meta, text[m.end():]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_frontmatter.py -v`
Expected: PASS (6 tests)

- [ ] **Step 5: Commit**

```bash
git add assetdeck/core/frontmatter.py tests/test_frontmatter.py
git commit -m "feat: yaml frontmatter parser with strict error handling"
```

---

### Task 4: Claude adapter — file-shaped kinds (skills, agents, commands, context)

**Files:**
- Create: `assetdeck/core/adapters/__init__.py`
- Create: `assetdeck/core/adapters/base.py`
- Create: `assetdeck/core/adapters/claude.py`
- Test: `tests/test_claude_adapter.py`
- Test fixture helper: `tests/conftest.py`

**Interfaces:**
- Consumes: `model.py` (all types), `hashing.hash_file/hash_dir`, `frontmatter.parse_frontmatter`.
- Produces:
  - `base.Adapter` — abstract base: attribute `framework: Framework`; method `discover(container: Container) -> DiscoveryResult`
  - `base.DiscoveryResult` dataclass: `instances: list[AssetInstance]`, `notices: list[str]` (malformed assets become notices, never exceptions — spec §7 scan resilience)
  - `claude.ClaudeAdapter(home: Path | None = None)` — `home` overrides `Path.home()` for tests. After Task 5 it discovers all six kinds; this task: SKILL, AGENT, COMMAND, CONTEXT.
- Naming rules (these become the IR `name` later — exact):
  - skill: skill folder name (`.claude/skills/<name>/` containing `SKILL.md`)
  - agent/command: relative POSIX path under `agents/`/`commands/` without `.md` (e.g. `summarizers/brief`)
  - context: literal name `"CLAUDE.md"` (repo: `<repo>/CLAUDE.md`; global: `~/.claude/CLAUDE.md`)

- [ ] **Step 1: Write conftest fixture builder**

`tests/conftest.py`:

```python
from pathlib import Path

import pytest


@pytest.fixture
def claude_repo(tmp_path: Path) -> Path:
    """A repo with one asset of every file-shaped Claude kind."""
    repo = tmp_path / "myrepo"
    skill = repo / ".claude" / "skills" / "my-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: my-skill\ndescription: does things\n---\nInstructions.\n"
    )
    (skill / "references").mkdir()
    (skill / "references" / "ref.md").write_text("extra\n")

    agents = repo / ".claude" / "agents" / "summarizers"
    agents.mkdir(parents=True)
    (agents / "brief.md").write_text("---\nname: brief\ndescription: summarize\n---\nYou summarize.\n")

    commands = repo / ".claude" / "commands"
    commands.mkdir(parents=True)
    (commands / "fix-issue.md").write_text("Fix issue $ARGUMENTS\n")

    (repo / "CLAUDE.md").write_text("# Project notes\n")
    return repo
```

- [ ] **Step 2: Write the failing test**

`tests/test_claude_adapter.py`:

```python
from pathlib import Path

from assetdeck.core.adapters.claude import ClaudeAdapter
from assetdeck.core.model import AssetKind, Container, Framework


def by_kind(result, kind):
    return [i for i in result.instances if i.kind is kind]


def test_discovers_skill(claude_repo):
    result = ClaudeAdapter().discover(Container.repo(claude_repo))
    (skill,) = by_kind(result, AssetKind.SKILL)
    assert skill.name == "my-skill"
    assert skill.frameworks == frozenset({Framework.CLAUDE})
    assert skill.path == claude_repo.resolve() / ".claude" / "skills" / "my-skill"
    assert len(skill.content_hash) == 64


def test_discovers_nested_agent_with_posix_name(claude_repo):
    result = ClaudeAdapter().discover(Container.repo(claude_repo))
    (agent,) = by_kind(result, AssetKind.AGENT)
    assert agent.name == "summarizers/brief"


def test_discovers_command_and_context(claude_repo):
    result = ClaudeAdapter().discover(Container.repo(claude_repo))
    (cmd,) = by_kind(result, AssetKind.COMMAND)
    (ctx,) = by_kind(result, AssetKind.CONTEXT)
    assert cmd.name == "fix-issue"
    assert ctx.name == "CLAUDE.md"
    assert ctx.path == claude_repo.resolve() / "CLAUDE.md"


def test_empty_repo_yields_nothing(tmp_path):
    result = ClaudeAdapter().discover(Container.repo(tmp_path))
    assert result.instances == []
    assert result.notices == []


def test_skill_dir_without_skill_md_is_a_notice(tmp_path):
    bad = tmp_path / ".claude" / "skills" / "broken"
    bad.mkdir(parents=True)
    (bad / "notes.txt").write_text("no SKILL.md here")
    result = ClaudeAdapter().discover(Container.repo(tmp_path))
    assert result.instances == []
    assert any("broken" in n for n in result.notices)


def test_global_discovery_uses_home(tmp_path):
    home = tmp_path / "home"
    skill = home / ".claude" / "skills" / "global-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: global-skill\ndescription: g\n---\nG.\n")
    (home / ".claude" / "CLAUDE.md").write_text("global context\n")
    result = ClaudeAdapter(home=home).discover(Container.global_scope())
    names = {(i.kind, i.name) for i in result.instances}
    assert (AssetKind.SKILL, "global-skill") in names
    assert (AssetKind.CONTEXT, "CLAUDE.md") in names
```

- [ ] **Step 3: Run test to verify it fails**

Run: `python -m pytest tests/test_claude_adapter.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'assetdeck.core.adapters'`

- [ ] **Step 4: Write the adapter base**

`assetdeck/core/adapters/__init__.py`: empty file.

`assetdeck/core/adapters/base.py`:

```python
"""Adapter contract. Adapters own ALL framework knowledge (spec §3)."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from assetdeck.core.model import AssetInstance, Container, Framework


@dataclass
class DiscoveryResult:
    instances: list[AssetInstance] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)


class Adapter(ABC):
    framework: Framework

    @abstractmethod
    def discover(self, container: Container) -> DiscoveryResult:
        """Read-only scan of one container. Malformed assets become notices,
        never exceptions (spec §7)."""
```

- [ ] **Step 5: Write the Claude adapter (file-shaped kinds)**

`assetdeck/core/adapters/claude.py`:

```python
"""Claude Code adapter. Owns every Claude path and format quirk."""
from __future__ import annotations

from pathlib import Path

from assetdeck.core.adapters.base import Adapter, DiscoveryResult
from assetdeck.core.hashing import hash_dir, hash_file
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework

_FRAMEWORKS = frozenset({Framework.CLAUDE})


class ClaudeAdapter(Adapter):
    framework = Framework.CLAUDE

    def __init__(self, home: Path | None = None) -> None:
        self._home = home or Path.home()

    def discover(self, container: Container) -> DiscoveryResult:
        result = DiscoveryResult()
        base = self._base_dir(container)
        self._discover_skills(base, container, result)
        self._discover_md_tree(base / "agents", AssetKind.AGENT, container, result)
        self._discover_md_tree(base / "commands", AssetKind.COMMAND, container, result)
        self._discover_context(base, container, result)
        return result

    def _base_dir(self, container: Container) -> Path:
        if container.is_global:
            return self._home / ".claude"
        return container.repo_path / ".claude"

    def _instance(self, kind: AssetKind, name: str, container: Container,
                  path: Path, content_hash: str) -> AssetInstance:
        return AssetInstance(kind=kind, name=name, container=container,
                             frameworks=_FRAMEWORKS, path=path, content_hash=content_hash)

    def _discover_skills(self, base: Path, container: Container,
                         result: DiscoveryResult) -> None:
        skills_dir = base / "skills"
        if not skills_dir.is_dir():
            return
        for entry in sorted(skills_dir.iterdir()):
            if not entry.is_dir():
                continue
            if not (entry / "SKILL.md").is_file():
                result.notices.append(f"{entry}: skill folder without SKILL.md — skipped")
                continue
            result.instances.append(self._instance(
                AssetKind.SKILL, entry.name, container, entry, hash_dir(entry)))

    def _discover_md_tree(self, root: Path, kind: AssetKind, container: Container,
                          result: DiscoveryResult) -> None:
        if not root.is_dir():
            return
        for f in sorted(root.rglob("*.md")):
            name = f.relative_to(root).with_suffix("").as_posix()
            result.instances.append(self._instance(
                kind, name, container, f, hash_file(f)))

    def _discover_context(self, base: Path, container: Container,
                          result: DiscoveryResult) -> None:
        path = (base if container.is_global else container.repo_path) / "CLAUDE.md"
        if path.is_file():
            result.instances.append(self._instance(
                AssetKind.CONTEXT, "CLAUDE.md", container, path, hash_file(path)))
```

- [ ] **Step 6: Run test to verify it passes**

Run: `python -m pytest tests/test_claude_adapter.py -v`
Expected: PASS (6 tests)

- [ ] **Step 7: Commit**

```bash
git add assetdeck/core/adapters/ tests/test_claude_adapter.py tests/conftest.py
git commit -m "feat: claude adapter discovers skills, agents, commands, context"
```

---

### Task 5: Claude adapter — config-embedded kinds (hooks, MCP servers)

**Files:**
- Modify: `assetdeck/core/adapters/claude.py` (extend `discover`)
- Test: `tests/test_claude_adapter_embedded.py`

**Interfaces:**
- Consumes: `hashing.hash_json_fragment`.
- Produces — naming rules for config-embedded instances (binding for Plan 3 provenance and Plan 4 IR):
  - hook: `"{settings_filename}:{event}[{index}]"` e.g. `"settings.local.json:PreToolUse[0]"` — one instance per matcher-group entry in the event array. `path` = the settings file. Hash = `hash_json_fragment(entry)`.
  - mcp_server: the server id key. Repo source: `<repo>/.mcp.json` under `mcpServers`. Global source: `~/.claude.json` under `mcpServers`. `path` = the JSON file. Hash = `hash_json_fragment(server_config)`.
  - Unparseable JSON files become notices, never exceptions.

- [ ] **Step 1: Write the failing test**

`tests/test_claude_adapter_embedded.py`:

```python
import json

from assetdeck.core.adapters.claude import ClaudeAdapter
from assetdeck.core.hashing import hash_json_fragment
from assetdeck.core.model import AssetKind, Container


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj))


def test_discovers_hooks_from_both_settings_files(tmp_path):
    entry = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo hi"}]}
    write_json(tmp_path / ".claude" / "settings.json", {"hooks": {"PreToolUse": [entry]}})
    write_json(tmp_path / ".claude" / "settings.local.json",
               {"hooks": {"Stop": [entry, entry]}})
    result = ClaudeAdapter().discover(Container.repo(tmp_path))
    hooks = [i for i in result.instances if i.kind is AssetKind.HOOK]
    names = {h.name for h in hooks}
    assert names == {
        "settings.json:PreToolUse[0]",
        "settings.local.json:Stop[0]",
        "settings.local.json:Stop[1]",
    }
    assert all(h.content_hash == hash_json_fragment(entry) for h in hooks)


def test_discovers_repo_mcp_servers(tmp_path):
    cfg = {"command": "npx", "args": ["-y", "server-github"]}
    write_json(tmp_path / ".mcp.json", {"mcpServers": {"github": cfg}})
    result = ClaudeAdapter().discover(Container.repo(tmp_path))
    (mcp,) = [i for i in result.instances if i.kind is AssetKind.MCP_SERVER]
    assert mcp.name == "github"
    assert mcp.path == tmp_path.resolve() / ".mcp.json"
    assert mcp.content_hash == hash_json_fragment(cfg)


def test_discovers_global_mcp_from_claude_json(tmp_path):
    home = tmp_path / "home"
    cfg = {"command": "uvx", "args": ["some-server"]}
    write_json(home / ".claude.json", {"mcpServers": {"tools": cfg}})
    result = ClaudeAdapter(home=home).discover(Container.global_scope())
    (mcp,) = [i for i in result.instances if i.kind is AssetKind.MCP_SERVER]
    assert mcp.name == "tools"


def test_malformed_settings_json_is_a_notice(tmp_path):
    p = tmp_path / ".claude" / "settings.json"
    p.parent.mkdir(parents=True)
    p.write_text("{not json")
    result = ClaudeAdapter().discover(Container.repo(tmp_path))
    assert result.instances == []
    assert any("settings.json" in n for n in result.notices)


def test_settings_without_hooks_key_is_fine(tmp_path):
    write_json(tmp_path / ".claude" / "settings.json", {"permissions": {}})
    result = ClaudeAdapter().discover(Container.repo(tmp_path))
    assert result.instances == []
    assert result.notices == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_claude_adapter_embedded.py -v`
Expected: FAIL — assertions find no HOOK/MCP_SERVER instances.

- [ ] **Step 3: Extend the adapter**

Add to `assetdeck/core/adapters/claude.py` — imports gain `json` and `hash_json_fragment`; `discover` gains two calls before `return result`:

```python
        self._discover_hooks(base, container, result)
        self._discover_mcp(container, result)
```

New methods on `ClaudeAdapter`:

```python
    def _read_json(self, path: Path, result: DiscoveryResult) -> dict | None:
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            result.notices.append(f"{path}: unreadable JSON ({e}) — skipped")
            return None
        if not isinstance(data, dict):
            result.notices.append(f"{path}: expected a JSON object — skipped")
            return None
        return data

    def _discover_hooks(self, base: Path, container: Container,
                        result: DiscoveryResult) -> None:
        for filename in ("settings.json", "settings.local.json"):
            path = base / filename
            data = self._read_json(path, result)
            if data is None:
                continue
            hooks = data.get("hooks")
            if not isinstance(hooks, dict):
                continue
            for event, entries in sorted(hooks.items()):
                if not isinstance(entries, list):
                    continue
                for i, entry in enumerate(entries):
                    result.instances.append(self._instance(
                        AssetKind.HOOK, f"{filename}:{event}[{i}]", container,
                        path, hash_json_fragment(entry)))

    def _discover_mcp(self, container: Container, result: DiscoveryResult) -> None:
        if container.is_global:
            path = self._home / ".claude.json"
        else:
            path = container.repo_path / ".mcp.json"
        data = self._read_json(path, result)
        if data is None:
            return
        servers = data.get("mcpServers")
        if not isinstance(servers, dict):
            return
        for server_id, cfg in sorted(servers.items()):
            result.instances.append(self._instance(
                AssetKind.MCP_SERVER, server_id, container,
                path, hash_json_fragment(cfg)))
```

- [ ] **Step 4: Run all tests to verify they pass**

Run: `python -m pytest -v`
Expected: PASS (all tests, including prior tasks')

- [ ] **Step 5: Commit**

```bash
git add assetdeck/core/adapters/claude.py tests/test_claude_adapter_embedded.py
git commit -m "feat: claude adapter discovers hooks and mcp servers from config files"
```

---

### Task 6: Tool settings (~/.assetdeck/config.json)

**Files:**
- Create: `assetdeck/core/settings.py`
- Test: `tests/test_settings.py`

**Interfaces:**
- Consumes: nothing from other modules.
- Produces (used by scanner CLI now, web server in Plan 5):
  - `Settings` dataclass: `roots: list[Path]` (default `[]`), `port: int` (default `8437`)
  - `settings_path(home: Path | None = None) -> Path` — `<home>/.assetdeck/config.json`
  - `load_settings(home: Path | None = None) -> Settings` — missing file ⇒ defaults; malformed file raises `SettingsError`
  - `save_settings(settings: Settings, home: Path | None = None) -> None` — creates parent dir, writes pretty JSON
  - `SettingsError(ValueError)`

- [ ] **Step 1: Write the failing test**

`tests/test_settings.py`:

```python
import pytest

from assetdeck.core.settings import Settings, SettingsError, load_settings, save_settings, settings_path


def test_missing_file_gives_defaults(tmp_path):
    s = load_settings(home=tmp_path)
    assert s.roots == []
    assert s.port == 8437


def test_round_trip(tmp_path):
    save_settings(Settings(roots=[tmp_path / "github"], port=9000), home=tmp_path)
    s = load_settings(home=tmp_path)
    assert s.roots == [tmp_path / "github"]
    assert s.port == 9000
    assert settings_path(home=tmp_path).is_file()


def test_malformed_file_raises(tmp_path):
    p = settings_path(home=tmp_path)
    p.parent.mkdir(parents=True)
    p.write_text("{broken")
    with pytest.raises(SettingsError):
        load_settings(home=tmp_path)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_settings.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'assetdeck.core.settings'`

- [ ] **Step 3: Write minimal implementation**

`assetdeck/core/settings.py`:

```python
"""assetdeck's own config: scan roots and UI preferences."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


class SettingsError(ValueError):
    pass


@dataclass
class Settings:
    roots: list[Path] = field(default_factory=list)
    port: int = 8437


def settings_path(home: Path | None = None) -> Path:
    return (home or Path.home()) / ".assetdeck" / "config.json"


def load_settings(home: Path | None = None) -> Settings:
    path = settings_path(home)
    if not path.is_file():
        return Settings()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return Settings(
            roots=[Path(r) for r in data.get("roots", [])],
            port=int(data.get("port", 8437)),
        )
    except (json.JSONDecodeError, TypeError, ValueError) as e:
        raise SettingsError(f"{path}: {e}") from e


def save_settings(settings: Settings, home: Path | None = None) -> None:
    path = settings_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"roots": [str(r) for r in settings.roots], "port": settings.port}
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_settings.py -v`
Expected: PASS (3 tests)

- [ ] **Step 5: Commit**

```bash
git add assetdeck/core/settings.py tests/test_settings.py
git commit -m "feat: assetdeck settings file with roots and port"
```

---

### Task 7: Scanner

**Files:**
- Create: `assetdeck/core/scanner.py`
- Test: `tests/test_scanner.py`

**Interfaces:**
- Consumes: `ClaudeAdapter`, `model.py`, `base.DiscoveryResult`.
- Produces (Plan 2 adds adapters to `ADAPTERS`; Plan 5's API calls `scan`):
  - `ScanResult` dataclass: `instances: list[AssetInstance]`, `notices: list[str]`
  - `scan(roots: list[Path], home: Path | None = None) -> ScanResult` — discovers repos (immediate children of each root that contain `.git` or any framework marker dir), runs every registered adapter over every repo container plus the global container, merges results. Nonexistent roots become notices.
  - `ADAPTERS: list[type]` module-level registry (this plan: `[ClaudeAdapter]`)
  - Repo markers this plan (grows in Plan 2): `.git`, `.claude`, `CLAUDE.md`

- [ ] **Step 1: Write the failing test**

`tests/test_scanner.py`:

```python
from assetdeck.core.model import AssetKind, Container
from assetdeck.core.scanner import scan


def make_repo_with_skill(root, repo_name, skill_name):
    skill = root / repo_name / ".claude" / "skills" / skill_name
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(f"---\nname: {skill_name}\ndescription: d\n---\nX.\n")


def test_scans_repos_under_root_plus_global(tmp_path):
    root = tmp_path / "github"
    home = tmp_path / "home"
    make_repo_with_skill(root, "repo-a", "skill-a")
    make_repo_with_skill(root, "repo-b", "skill-b")
    gskill = home / ".claude" / "skills" / "gskill"
    gskill.mkdir(parents=True)
    (gskill / "SKILL.md").write_text("---\nname: gskill\ndescription: d\n---\nG.\n")

    result = scan([root], home=home)
    skills = {(i.container.label, i.name) for i in result.instances
              if i.kind is AssetKind.SKILL}
    assert skills == {("repo-a", "skill-a"), ("repo-b", "skill-b"), ("global", "gskill")}


def test_dirs_without_markers_are_not_repos(tmp_path):
    root = tmp_path / "github"
    (root / "random-folder").mkdir(parents=True)
    result = scan([root], home=tmp_path / "home")
    assert result.instances == []


def test_git_marker_alone_makes_a_repo_but_yields_no_assets(tmp_path):
    root = tmp_path / "github"
    (root / "plain" / ".git").mkdir(parents=True)
    result = scan([root], home=tmp_path / "home")
    assert result.instances == []
    assert result.notices == []


def test_missing_root_is_a_notice(tmp_path):
    result = scan([tmp_path / "nope"], home=tmp_path / "home")
    assert result.instances == []
    assert any("nope" in n for n in result.notices)


def test_same_content_hashes_identically_across_repos(tmp_path):
    root = tmp_path / "github"
    make_repo_with_skill(root, "repo-a", "same-skill")
    make_repo_with_skill(root, "repo-b", "same-skill")
    # identical name+description content written by helper differs only per skill name,
    # so write identical bodies explicitly:
    for r in ("repo-a", "repo-b"):
        (root / r / ".claude" / "skills" / "same-skill" / "SKILL.md").write_text(
            "---\nname: same-skill\ndescription: d\n---\nSame.\n")
    result = scan([root], home=tmp_path / "home")
    hashes = {i.content_hash for i in result.instances if i.name == "same-skill"}
    assert len(hashes) == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_scanner.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'assetdeck.core.scanner'`

- [ ] **Step 3: Write minimal implementation**

`assetdeck/core/scanner.py`:

```python
"""Walks configured roots + globals. Inventory is NEVER persisted (spec §4)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from assetdeck.core.adapters.claude import ClaudeAdapter
from assetdeck.core.model import AssetInstance, Container

ADAPTERS: list[type] = [ClaudeAdapter]

_REPO_MARKERS = (".git", ".claude", "CLAUDE.md")


@dataclass
class ScanResult:
    instances: list[AssetInstance] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)


def _is_repo(path: Path) -> bool:
    return any((path / marker).exists() for marker in _REPO_MARKERS)


def scan(roots: list[Path], home: Path | None = None) -> ScanResult:
    result = ScanResult()
    containers = [Container.global_scope()]
    for root in roots:
        if not root.is_dir():
            result.notices.append(f"{root}: scan root does not exist — skipped")
            continue
        for child in sorted(p for p in root.iterdir() if p.is_dir()):
            if _is_repo(child):
                containers.append(Container.repo(child))
    for adapter_cls in ADAPTERS:
        adapter = adapter_cls(home=home)
        for container in containers:
            discovered = adapter.discover(container)
            result.instances.extend(discovered.instances)
            result.notices.extend(discovered.notices)
    return result
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_scanner.py -v`
Expected: PASS (5 tests)

- [ ] **Step 5: Commit**

```bash
git add assetdeck/core/scanner.py tests/test_scanner.py
git commit -m "feat: scanner walks roots and globals through registered adapters"
```

---

### Task 8: CLI — `assetdeck ls` and `assetdeck roots`

**Files:**
- Create: `assetdeck/cli.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `scan`, `load_settings`, `save_settings`, `Settings`.
- Produces:
  - `main(argv: list[str] | None = None) -> int` (the `[project.scripts]` entry point)
  - `assetdeck roots` — print configured roots; `assetdeck roots --add PATH` — append a root and save
  - `assetdeck ls [--kind KIND]` — scan and print one line per instance: `location<TAB>frameworks<TAB>kind<TAB>name<TAB>hash8`, then notices (if any) to stderr
- No inventory caching anywhere — `ls` always scans.

- [ ] **Step 1: Write the failing test**

`tests/test_cli.py`:

```python
from assetdeck.cli import main
from assetdeck.core.settings import Settings, load_settings, save_settings


def make_skill(root, repo, name):
    d = root / repo / ".claude" / "skills" / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: d\n---\nX.\n")


def test_roots_add_and_list(tmp_path, capsys):
    assert main(["--home", str(tmp_path), "roots", "--add", str(tmp_path / "github")]) == 0
    assert load_settings(home=tmp_path).roots == [tmp_path / "github"]
    assert main(["--home", str(tmp_path), "roots"]) == 0
    assert str(tmp_path / "github") in capsys.readouterr().out


def test_ls_prints_instances(tmp_path, capsys):
    root = tmp_path / "github"
    make_skill(root, "repo-a", "my-skill")
    save_settings(Settings(roots=[root]), home=tmp_path)
    assert main(["--home", str(tmp_path), "ls"]) == 0
    out = capsys.readouterr().out
    assert "repo-a" in out
    assert "skill" in out
    assert "my-skill" in out


def test_ls_kind_filter(tmp_path, capsys):
    root = tmp_path / "github"
    make_skill(root, "repo-a", "my-skill")
    (root / "repo-a" / "CLAUDE.md").write_text("ctx\n")
    save_settings(Settings(roots=[root]), home=tmp_path)
    assert main(["--home", str(tmp_path), "ls", "--kind", "context"]) == 0
    out = capsys.readouterr().out
    assert "CLAUDE.md" in out
    assert "my-skill" not in out


def test_ls_with_no_roots_hints(tmp_path, capsys):
    assert main(["--home", str(tmp_path), "ls"]) == 0
    assert "roots --add" in capsys.readouterr().err
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_cli.py -v`
Expected: FAIL — `ImportError: cannot import name 'main'` (or module not found)

- [ ] **Step 3: Write minimal implementation**

`assetdeck/cli.py`:

```python
"""assetdeck CLI. `--home` exists for tests and portable installs."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from assetdeck.core.model import AssetKind
from assetdeck.core.scanner import scan
from assetdeck.core.settings import Settings, load_settings, save_settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="assetdeck")
    parser.add_argument("--home", type=Path, default=None,
                        help="override home directory (default: your user home)")
    sub = parser.add_subparsers(dest="command", required=True)

    roots_p = sub.add_parser("roots", help="show or add scan roots")
    roots_p.add_argument("--add", type=Path, default=None, metavar="PATH")

    ls_p = sub.add_parser("ls", help="scan and list every asset")
    ls_p.add_argument("--kind", choices=[k.value for k in AssetKind], default=None)

    args = parser.parse_args(argv)
    if args.command == "roots":
        return _cmd_roots(args)
    return _cmd_ls(args)


def _cmd_roots(args: argparse.Namespace) -> int:
    settings = load_settings(home=args.home)
    if args.add is not None:
        settings.roots.append(args.add.resolve())
        save_settings(settings, home=args.home)
    for root in settings.roots:
        print(root)
    return 0


def _cmd_ls(args: argparse.Namespace) -> int:
    settings = load_settings(home=args.home)
    if not settings.roots:
        print("no scan roots configured — add one with: assetdeck roots --add PATH",
              file=sys.stderr)
    result = scan(settings.roots, home=args.home)
    for inst in result.instances:
        if args.kind and inst.kind.value != args.kind:
            continue
        frameworks = "+".join(sorted(f.value for f in inst.frameworks))
        print(f"{inst.container.label}\t{frameworks}\t{inst.kind.value}"
              f"\t{inst.name}\t{inst.content_hash[:8]}")
    for notice in result.notices:
        print(f"notice: {notice}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Run all tests to verify they pass**

Run: `python -m pytest -v`
Expected: PASS (entire suite)

- [ ] **Step 5: Smoke-test against the real machine**

Run: `assetdeck roots --add C:\Users\charl\github` then `assetdeck ls | head -40`
Expected: real inventory lines for the ~20 `.claude`-bearing repos (e.g. `tg`, `wod_agents`, `grimoire`) plus `global` entries; any malformed real-world files appear as `notice:` lines on stderr, not crashes.

- [ ] **Step 6: Commit**

```bash
git add assetdeck/cli.py tests/test_cli.py
git commit -m "feat: assetdeck ls and roots CLI over the scanner"
```

---

## Plan errata (found during execution)

- Task 2 sample code originally sorted `Path` objects in `hash_dir`; corrected
  inline above to sort by POSIX relative-path strings (Windows `Path` ordering
  is case-insensitive).
- Task 4 sample code as written violates the scan-resilience constraint
  (uncaught `OSError` on unreadable dirs) and has the same `Path`-ordering bug.
  The implementation (commit `3a6a820`) wraps each discovery helper's reads in
  `try/except OSError → notice` and sorts with explicit string keys; treat the
  implementation, not the sample code above, as the reference for Plan 2's
  adapters.
- Task 5 sample `_read_json` missed the OSError→notice convention; fixed in
  commit `0d1e682`.
- Task 6 sample `load_settings` let non-dict JSON leak `AttributeError` and
  silently mis-parsed string `roots`; replaced with explicit shape validation
  in commit `50b4353`.
- Task 7's `_REPO_MARKERS` module constant put Claude knowledge (`.claude`,
  `CLAUDE.md`) in the scanner, violating the adapters-own-framework-knowledge
  invariant. Relocated (commit `5f8862f`): `Adapter.repo_markers` class
  attribute, scanner computes `{".git"} ∪ adapters' markers`. Plan 2 adapters
  declare their own markers.
- Task 4's "Consumes" list claims the adapter uses `frontmatter.py`; it does
  not (names come from folders/files). The module is dead code until Plan 4.
- Whole-branch review additions: scan-root dedup in CLI and scanner
  (`e53af83`); per-entry error granularity in adapter discovery (`8157394`).

## Carry-forwards for later plans

- **Plan 2:** use the implemented Claude adapter (not this plan's sample code)
  as the template — per-entry OSError granularity, string sort keys,
  `repo_markers` declaration.
- **Plan 4:** `parse_frontmatter` raises on an unclosed leading `---` fence;
  IR importers must catch `FrontmatterError` into notices (real markdown can
  open with a horizontal rule). Malformed skill frontmatter currently yields
  no notice — importers should add one.
- **Plan 5:** make `save_settings` atomic (temp file + rename) once the web
  server becomes a second writer; consider including offending values in
  `SettingsError` messages.

## Plan 1 exit criteria

- `python -m pytest` fully green.
- `assetdeck ls` on this machine prints a real inventory of all Claude assets across `~/github` and `~/.claude` / `~/.claude.json`.
- No framework directory was ever written to; only `~/.assetdeck/config.json` was created.
- Plans 2–5 (adapters, transfer+provenance, IR+translators, web GUI) are unblocked: adapter registry, naming rules, and hashes defined here are what they build on.
