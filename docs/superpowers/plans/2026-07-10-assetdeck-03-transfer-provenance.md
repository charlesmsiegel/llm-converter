# assetdeck Plan 3/5: Transfer Engine + Provenance

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Copy/move file-shaped assets between locations (intra-framework), with plan-then-execute safety, journaled rollback, an SQLite provenance log, drift badges, and CLI verbs `cp`, `status`, `adopt`.

**Architecture:** Three new core modules — `provenance.py` (SQLite store), `transfer.py` (plan build + journaled execute), `status.py` (drift computation) — plus a per-adapter `dest_path()` capability so transfer stays framework-agnostic. Config-embedded kinds (hooks in settings files, MCP in config files, kiro-cli embedded hooks) REFUSE transfer with a clear message: they arrive with Plan 4's IR writers.

**Tech Stack:** stdlib `sqlite3`, `tempfile`, `shutil`, `datetime`. No new dependencies.

## Global Constraints

- Plan-then-execute: nothing writes without a `TransferPlan`; execution journals every step and rolls back completed steps on failure (spec §3/§7).
- **Provenance identity includes the framework set** (Plan 2 review: `.kiro/agents/deploy.md` and `deploy.json` share kind+name). Identity string: `"{container_key}|{frameworks_key}|{kind}|{name}"` where `container_key` = `"global"` or the resolved POSIX repo path, `frameworks_key` = `"+".join(sorted(framework values))`.
- The DB decorates inventory and is never trusted over disk. Reconciliation marks records whose file vanished as defunct.
- CLI transfer verbs print the plan and execute ONLY with `--yes`. Warnings always shown (non-git destination, overwrite).
- Intra-framework only: source instance's `frameworks` must equal the destination adapter's emitted tag. Cross-framework → error naming Plan 4.
- Only file-shaped kinds transfer. `dest_path()` returning `None` = not file-shaped for that adapter/kind/scope → refusal.
- No writes to real framework dirs in tests — `tmp_path` only. The real-machine smoke for this plan is READ-ONLY (`status`).
- Timestamps: `datetime.now(timezone.utc)`, injectable for tests.

---

### Task 1: Provenance store

**Files:**
- Create: `assetdeck/core/provenance.py`
- Test: `tests/test_provenance.py`

**Interfaces:**
- Consumes: `model.AssetInstance` (for identity derivation), stdlib sqlite3.
- Produces (used by transfer, status, CLI):
  - `instance_identity(inst: AssetInstance) -> str` — the identity string per Global Constraints.
  - `identity_for(container_key: str, frameworks_key: str, kind: str, name: str) -> str`
  - `container_key(container: Container) -> str` — `"global"` or resolved posix path.
  - `frameworks_key(frameworks: frozenset[Framework]) -> str` — `"+".join(sorted(...))`.
  - `class ProvenanceStore:` — `__init__(self, home: Path | None = None)` opens/creates `<home>/.assetdeck/assetdeck.db`; `record_operation(action: str, source: str, destination: str, content_hash: str, warnings: list[str], now: datetime | None = None) -> None`; `record_deployment(identity: str, content_hash: str, now: datetime | None = None) -> None` (upsert); `deployment(identity: str) -> DeploymentRecord | None`; `mark_defunct(identity: str) -> None`; `operations(limit: int = 50) -> list[OperationRecord]`; `close()`.
  - `DeploymentRecord` dataclass: `identity: str`, `content_hash: str`, `deployed_at: str` (ISO), `defunct: bool`.
  - `OperationRecord` dataclass: `ts: str`, `action: str`, `source: str`, `destination: str`, `content_hash: str`, `warnings: str` (JSON list).
- Schema (created on first open):
  - `operations(id INTEGER PRIMARY KEY, ts TEXT, action TEXT, source TEXT, destination TEXT, content_hash TEXT, warnings TEXT)` — append-only.
  - `deployments(identity TEXT PRIMARY KEY, content_hash TEXT, deployed_at TEXT, defunct INTEGER DEFAULT 0)`.

- [ ] **Step 1: Write the failing tests**

`tests/test_provenance.py`:

```python
from datetime import datetime, timezone
from pathlib import Path

from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.provenance import (
    ProvenanceStore, container_key, frameworks_key, instance_identity)

NOW = datetime(2026, 7, 10, 12, 0, 0, tzinfo=timezone.utc)


def make_instance(tmp_path, frameworks):
    return AssetInstance(
        kind=AssetKind.AGENT, name="deploy", container=Container.repo(tmp_path),
        frameworks=frozenset(frameworks), path=tmp_path / "x", content_hash="h1")


def test_identity_distinguishes_kiro_dialects(tmp_path):
    ide = make_instance(tmp_path, {Framework.KIRO_IDE})
    cli = make_instance(tmp_path, {Framework.KIRO_CLI})
    assert instance_identity(ide) != instance_identity(cli)


def test_identity_is_order_independent(tmp_path):
    assert frameworks_key(frozenset({Framework.KIRO_CLI, Framework.KIRO_IDE})) == \
        "kiro-cli+kiro-ide"
    assert container_key(Container.global_scope()) == "global"


def test_deployment_upsert_and_lookup(tmp_path):
    store = ProvenanceStore(home=tmp_path)
    store.record_deployment("id1", "hash-a", now=NOW)
    store.record_deployment("id1", "hash-b", now=NOW)
    rec = store.deployment("id1")
    assert rec.content_hash == "hash-b"
    assert rec.deployed_at == NOW.isoformat()
    assert not rec.defunct
    assert store.deployment("missing") is None
    store.close()


def test_mark_defunct(tmp_path):
    store = ProvenanceStore(home=tmp_path)
    store.record_deployment("id1", "hash-a", now=NOW)
    store.mark_defunct("id1")
    assert store.deployment("id1").defunct
    store.close()


def test_operations_log_appends(tmp_path):
    store = ProvenanceStore(home=tmp_path)
    store.record_operation("copy", "src-id", "dest-id", "h", ["warned"], now=NOW)
    store.record_operation("move", "src-id", "dest-id2", "h2", [], now=NOW)
    ops = store.operations()
    assert [o.action for o in ops] == ["copy", "move"]
    assert ops[0].warnings == '["warned"]'
    store.close()


def test_store_persists_across_reopen(tmp_path):
    store = ProvenanceStore(home=tmp_path)
    store.record_deployment("id1", "hash-a", now=NOW)
    store.close()
    store2 = ProvenanceStore(home=tmp_path)
    assert store2.deployment("id1").content_hash == "hash-a"
    store2.close()
```

- [ ] **Step 2: Run to verify failure** — ModuleNotFoundError.

- [ ] **Step 3: Implement**

`assetdeck/core/provenance.py`:

```python
"""SQLite provenance: what did THIS tool write, and when (spec §4).
Decorates inventory; never trusted over disk. Identity includes the
frameworks set because kind+name alone collides across Kiro dialects."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from assetdeck.core.model import AssetInstance, Container, Framework

_SCHEMA = """
CREATE TABLE IF NOT EXISTS operations (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    action TEXT NOT NULL,
    source TEXT NOT NULL,
    destination TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    warnings TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deployments (
    identity TEXT PRIMARY KEY,
    content_hash TEXT NOT NULL,
    deployed_at TEXT NOT NULL,
    defunct INTEGER NOT NULL DEFAULT 0
);
"""


def container_key(container: Container) -> str:
    if container.is_global:
        return "global"
    return container.repo_path.as_posix()


def frameworks_key(frameworks: frozenset[Framework]) -> str:
    return "+".join(sorted(f.value for f in frameworks))


def identity_for(container: str, frameworks: str, kind: str, name: str) -> str:
    return f"{container}|{frameworks}|{kind}|{name}"


def instance_identity(inst: AssetInstance) -> str:
    return identity_for(container_key(inst.container),
                        frameworks_key(inst.frameworks),
                        inst.kind.value, inst.name)


@dataclass(frozen=True)
class DeploymentRecord:
    identity: str
    content_hash: str
    deployed_at: str
    defunct: bool


@dataclass(frozen=True)
class OperationRecord:
    ts: str
    action: str
    source: str
    destination: str
    content_hash: str
    warnings: str


def _now(now: datetime | None) -> str:
    return (now or datetime.now(timezone.utc)).isoformat()


class ProvenanceStore:
    def __init__(self, home: Path | None = None) -> None:
        base = (home or Path.home()) / ".assetdeck"
        base.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(base / "assetdeck.db")
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def record_operation(self, action: str, source: str, destination: str,
                         content_hash: str, warnings: list[str],
                         now: datetime | None = None) -> None:
        self._conn.execute(
            "INSERT INTO operations (ts, action, source, destination,"
            " content_hash, warnings) VALUES (?, ?, ?, ?, ?, ?)",
            (_now(now), action, source, destination, content_hash,
             json.dumps(warnings)))
        self._conn.commit()

    def record_deployment(self, identity: str, content_hash: str,
                          now: datetime | None = None) -> None:
        self._conn.execute(
            "INSERT INTO deployments (identity, content_hash, deployed_at,"
            " defunct) VALUES (?, ?, ?, 0)"
            " ON CONFLICT(identity) DO UPDATE SET content_hash=excluded.content_hash,"
            " deployed_at=excluded.deployed_at, defunct=0",
            (identity, content_hash, _now(now)))
        self._conn.commit()

    def deployment(self, identity: str) -> DeploymentRecord | None:
        row = self._conn.execute(
            "SELECT identity, content_hash, deployed_at, defunct"
            " FROM deployments WHERE identity = ?", (identity,)).fetchone()
        if row is None:
            return None
        return DeploymentRecord(row[0], row[1], row[2], bool(row[3]))

    def mark_defunct(self, identity: str) -> None:
        self._conn.execute(
            "UPDATE deployments SET defunct = 1 WHERE identity = ?", (identity,))
        self._conn.commit()

    def operations(self, limit: int = 50) -> list[OperationRecord]:
        rows = self._conn.execute(
            "SELECT ts, action, source, destination, content_hash, warnings"
            " FROM operations ORDER BY id LIMIT ?", (limit,)).fetchall()
        return [OperationRecord(*row) for row in rows]

    def close(self) -> None:
        self._conn.close()
```

- [ ] **Step 4: Run tests** — 6 new pass; full suite 92.

- [ ] **Step 5: Commit** — `git add assetdeck/core/provenance.py tests/test_provenance.py && git commit -m "feat: sqlite provenance store with framework-aware identities"`

---

### Task 2: Adapter dest-path capability

**Files:**
- Modify: `assetdeck/core/adapters/base.py`
- Modify: `assetdeck/core/adapters/claude.py`, `kiro_shared.py`, `kiro_ide.py`, `kiro_cli.py`, `codex.py`
- Test: `tests/test_dest_paths.py`

**Interfaces:**
- `base.Adapter` gains:

```python
    def dest_path(self, kind: AssetKind, name: str,
                  container: Container) -> Path | None:
        """Where a file-shaped asset of this kind/name would live in this
        container, or None if the kind is not file-shaped for this adapter
        (config-embedded) or unsupported in this scope."""
        return None
```

- Binding per-adapter mappings (return `None` for everything else):
  - **ClaudeAdapter**: SKILL → `<base>/skills/<name>`; AGENT → `<base>/agents/<name>.md`; COMMAND → `<base>/commands/<name>.md`; CONTEXT → repo: `<repo>/CLAUDE.md`, global: `<home>/.claude/CLAUDE.md` (only for name `"CLAUDE.md"`). (`<base>` = `.claude` dir for the scope.)
  - **KiroSharedAdapter**: SKILL → `<base>/skills/<name>`; CONTEXT → `<base>/steering/<basename>` only when name starts with `"steering/"`.
  - **KiroIdeAdapter**: AGENT → `<base>/agents/<name>.md`. (Hooks stay None: aggregated files aren't one asset.)
  - **KiroCliAdapter**: AGENT → `<base>/agents/<name>.json`; COMMAND → `<base>/prompts/<name>.md`.
  - **CodexAdapter**: SKILL → repo: `<repo>/.agents/skills/<name>`, global: `<home>/.agents/skills/<name>`; AGENT → `<codex-base>/agents/<name>.toml`; COMMAND → global only: `<home>/.codex/prompts/<name>.md` (repo → None); CONTEXT → repo: `<repo>/<name>`, global: `<home>/.codex/<name>` (only for names in `("AGENTS.md", "AGENTS.override.md")`).

- [ ] **Step 1: Write the failing tests**

`tests/test_dest_paths.py`:

```python
from pathlib import Path

from assetdeck.core.adapters.claude import ClaudeAdapter
from assetdeck.core.adapters.codex import CodexAdapter
from assetdeck.core.adapters.kiro_cli import KiroCliAdapter
from assetdeck.core.adapters.kiro_ide import KiroIdeAdapter
from assetdeck.core.adapters.kiro_shared import KiroSharedAdapter
from assetdeck.core.model import AssetKind, Container


def test_claude_dest_paths(tmp_path):
    a = ClaudeAdapter(home=tmp_path / "home")
    repo = Container.repo(tmp_path / "r")
    base = (tmp_path / "r").resolve() / ".claude"
    assert a.dest_path(AssetKind.SKILL, "s", repo) == base / "skills" / "s"
    assert a.dest_path(AssetKind.AGENT, "sub/agent", repo) == base / "agents" / "sub" / "agent.md"
    assert a.dest_path(AssetKind.COMMAND, "c", repo) == base / "commands" / "c.md"
    assert a.dest_path(AssetKind.CONTEXT, "CLAUDE.md", repo) == (tmp_path / "r").resolve() / "CLAUDE.md"
    assert a.dest_path(AssetKind.HOOK, "x", repo) is None
    assert a.dest_path(AssetKind.MCP_SERVER, "x", repo) is None
    g = Container.global_scope()
    assert a.dest_path(AssetKind.CONTEXT, "CLAUDE.md", g) == tmp_path / "home" / ".claude" / "CLAUDE.md"


def test_kiro_dest_paths(tmp_path):
    repo = Container.repo(tmp_path / "r")
    base = (tmp_path / "r").resolve() / ".kiro"
    shared = KiroSharedAdapter()
    assert shared.dest_path(AssetKind.SKILL, "s", repo) == base / "skills" / "s"
    assert shared.dest_path(AssetKind.CONTEXT, "steering/tech.md", repo) == base / "steering" / "tech.md"
    assert shared.dest_path(AssetKind.CONTEXT, "CLAUDE.md", repo) is None
    assert shared.dest_path(AssetKind.MCP_SERVER, "x", repo) is None
    assert KiroIdeAdapter().dest_path(AssetKind.AGENT, "a", repo) == base / "agents" / "a.md"
    assert KiroCliAdapter().dest_path(AssetKind.AGENT, "a", repo) == base / "agents" / "a.json"
    assert KiroCliAdapter().dest_path(AssetKind.COMMAND, "p", repo) == base / "prompts" / "p.md"


def test_codex_dest_paths(tmp_path):
    a = CodexAdapter(home=tmp_path / "home")
    repo = Container.repo(tmp_path / "r")
    rroot = (tmp_path / "r").resolve()
    g = Container.global_scope()
    assert a.dest_path(AssetKind.SKILL, "s", repo) == rroot / ".agents" / "skills" / "s"
    assert a.dest_path(AssetKind.SKILL, "s", g) == tmp_path / "home" / ".agents" / "skills" / "s"
    assert a.dest_path(AssetKind.AGENT, "x", repo) == rroot / ".codex" / "agents" / "x.toml"
    assert a.dest_path(AssetKind.COMMAND, "p", repo) is None
    assert a.dest_path(AssetKind.COMMAND, "p", g) == tmp_path / "home" / ".codex" / "prompts" / "p.md"
    assert a.dest_path(AssetKind.CONTEXT, "AGENTS.md", repo) == rroot / "AGENTS.md"
    assert a.dest_path(AssetKind.CONTEXT, "nope.md", repo) is None
```

- [ ] **Step 2: Verify failure** — AttributeError/None mismatches.

- [ ] **Step 3: Implement** — add the base default (shown above) and per-adapter overrides. Each override is a small method using the adapter's existing `_base_dir`/home logic; e.g. ClaudeAdapter:

```python
    def dest_path(self, kind: AssetKind, name: str,
                  container: Container) -> Path | None:
        base = self._base_dir(container)
        if kind is AssetKind.SKILL:
            return base / "skills" / name
        if kind is AssetKind.AGENT:
            return base / "agents" / Path(*name.split("/")).with_suffix(".md")
        if kind is AssetKind.COMMAND:
            return base / "commands" / Path(*name.split("/")).with_suffix(".md")
        if kind is AssetKind.CONTEXT and name == "CLAUDE.md":
            root = base if container.is_global else container.repo_path
            return root / "CLAUDE.md"
        return None
```

KiroShared:

```python
    def dest_path(self, kind: AssetKind, name: str,
                  container: Container) -> Path | None:
        base = self._base_dir(container)
        if kind is AssetKind.SKILL:
            return base / "skills" / name
        if kind is AssetKind.CONTEXT and name.startswith("steering/"):
            return base / "steering" / name.removeprefix("steering/")
        return None
```

KiroIde:

```python
    def dest_path(self, kind: AssetKind, name: str,
                  container: Container) -> Path | None:
        if kind is AssetKind.AGENT:
            return self._base_dir(container) / "agents" / f"{name}.md"
        return None
```

KiroCli:

```python
    def dest_path(self, kind: AssetKind, name: str,
                  container: Container) -> Path | None:
        base = self._base_dir(container)
        if kind is AssetKind.AGENT:
            return base / "agents" / f"{name}.json"
        if kind is AssetKind.COMMAND:
            return base / "prompts" / f"{name}.md"
        return None
```

Codex:

```python
    def dest_path(self, kind: AssetKind, name: str,
                  container: Container) -> Path | None:
        if container.is_global:
            agents_skills = self._home / ".agents" / "skills"
            codex = self._home / ".codex"
            ctx_root = codex
        else:
            agents_skills = container.repo_path / ".agents" / "skills"
            codex = container.repo_path / ".codex"
            ctx_root = container.repo_path
        if kind is AssetKind.SKILL:
            return agents_skills / name
        if kind is AssetKind.AGENT:
            return codex / "agents" / f"{name}.toml"
        if kind is AssetKind.COMMAND and container.is_global:
            return codex / "prompts" / f"{name}.md"
        if kind is AssetKind.CONTEXT and name in _CONTEXT_NAMES:
            return ctx_root / name
        return None
```

- [ ] **Step 4: Run tests** — 3 new pass; full suite 95 (92 after Task 1 + 3).

- [ ] **Step 5: Commit** — `git commit -m "feat: adapters expose dest_path for file-shaped kinds"`

---

### Task 3: TransferPlan build

**Files:**
- Create: `assetdeck/core/transfer.py`
- Test: `tests/test_transfer_plan.py`

**Interfaces:**
- Consumes: adapters registry (`scanner.ADAPTERS`), `provenance.instance_identity/identity_for/container_key/frameworks_key`, model.
- Produces:
  - `TransferError(ValueError)`
  - `PlanAction` frozen dataclass: `op: str` (`"create" | "overwrite"`), `src_path: Path`, `dest_path: Path`, `is_dir: bool`
  - `TransferPlan` dataclass: `source: AssetInstance`, `dest_container: Container`, `move: bool`, `actions: list[PlanAction]`, `warnings: list[str]`, `dest_identity: str`
  - `build_plan(source: AssetInstance, dest_container: Container, move: bool = False, home: Path | None = None) -> TransferPlan`
- Behavior (binding):
  - Adapter selection: the adapter class in `ADAPTERS` whose instance-emitted framework tag equals `source.frameworks` AND whose `dest_path(kind, name, dest_container)` is not None. Concretely: instantiate each adapter with `home`, call `dest_path`; a candidate must ALSO have matching frameworks — expose the tag via a new class-level constant on each adapter: `emits: frozenset[Framework]` (claude={CLAUDE}, kiro_shared={IDE,CLI}, kiro_ide={IDE}, kiro_cli={CLI}, codex={CODEX}) — add these one-liners in this task.
  - No candidate with matching frameworks → `TransferError("cross-framework transfer arrives with Plan 4 (IR translators)")` if any adapter matches the kind but not frameworks; `TransferError(".. not file-shaped; config-embedded assets arrive with Plan 4")` when the matching-framework adapter returns None.
  - dest == source path → `TransferError("source and destination are the same file")`.
  - dest exists → single `overwrite` action (is_dir per source), else `create`.
  - Warnings: dest container is global → `"destination is not under version control"`; dest is a repo without a `.git` dir → same warning; overwrite → `"destination exists and will be overwritten"`.
  - `dest_identity` = `identity_for(container_key(dest_container), frameworks_key(source.frameworks), kind.value, name)`.

- [ ] **Step 1: Write the failing tests**

`tests/test_transfer_plan.py`:

```python
import pytest

from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.transfer import TransferError, build_plan


def skill_instance(repo_path):
    skill = repo_path / ".claude" / "skills" / "my-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: my-skill\ndescription: d\n---\nX.\n")
    return AssetInstance(
        kind=AssetKind.SKILL, name="my-skill", container=Container.repo(repo_path),
        frameworks=frozenset({Framework.CLAUDE}), path=skill.resolve(),
        content_hash="h")


def test_copy_plan_to_fresh_repo(tmp_path):
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    (dest_repo / ".git").mkdir(parents=True)
    plan = build_plan(src, Container.repo(dest_repo))
    (action,) = plan.actions
    assert action.op == "create"
    assert action.is_dir
    assert action.dest_path == dest_repo.resolve() / ".claude" / "skills" / "my-skill"
    assert plan.warnings == []
    assert plan.dest_identity.startswith(dest_repo.resolve().as_posix())


def test_overwrite_and_no_git_warnings(tmp_path):
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"  # no .git
    existing = dest_repo / ".claude" / "skills" / "my-skill"
    existing.mkdir(parents=True)
    (existing / "SKILL.md").write_text("old\n")
    plan = build_plan(src, Container.repo(dest_repo))
    (action,) = plan.actions
    assert action.op == "overwrite"
    assert any("version control" in w for w in plan.warnings)
    assert any("overwritten" in w for w in plan.warnings)


def test_global_dest_warns(tmp_path):
    src = skill_instance(tmp_path / "a")
    plan = build_plan(src, Container.global_scope(), home=tmp_path / "home")
    assert any("version control" in w for w in plan.warnings)
    assert plan.actions[0].dest_path == tmp_path / "home" / ".claude" / "skills" / "my-skill"


def test_same_location_refused(tmp_path):
    src = skill_instance(tmp_path / "a")
    with pytest.raises(TransferError, match="same"):
        build_plan(src, Container.repo(tmp_path / "a"))


def test_config_embedded_refused(tmp_path):
    hook = AssetInstance(
        kind=AssetKind.HOOK, name="settings.json:Stop[0]",
        container=Container.repo(tmp_path / "a"),
        frameworks=frozenset({Framework.CLAUDE}),
        path=tmp_path / "a" / ".claude" / "settings.json", content_hash="h")
    with pytest.raises(TransferError, match="Plan 4"):
        build_plan(hook, Container.repo(tmp_path / "b"))


def test_kiro_dialects_do_not_cross(tmp_path):
    ide_agent_file = tmp_path / "a" / ".kiro" / "agents" / "deploy.md"
    ide_agent_file.parent.mkdir(parents=True)
    ide_agent_file.write_text("---\nname: deploy\n---\nD.\n")
    ide_agent = AssetInstance(
        kind=AssetKind.AGENT, name="deploy", container=Container.repo(tmp_path / "a"),
        frameworks=frozenset({Framework.KIRO_IDE}), path=ide_agent_file.resolve(),
        content_hash="h")
    plan = build_plan(ide_agent, Container.repo(tmp_path / "b"))
    assert plan.actions[0].dest_path.name == "deploy.md"  # NOT deploy.json
```

- [ ] **Step 2: Verify failure** — ModuleNotFoundError.

- [ ] **Step 3: Implement**

`assetdeck/core/transfer.py`:

```python
"""Plan-then-execute transfer of file-shaped assets (spec §3). Building a
plan never touches disk beyond existence checks; execution lives separately."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from assetdeck.core.model import AssetInstance, Container
from assetdeck.core.provenance import (
    container_key, frameworks_key, identity_for)
from assetdeck.core.scanner import ADAPTERS


class TransferError(ValueError):
    pass


@dataclass(frozen=True)
class PlanAction:
    op: str  # "create" | "overwrite"
    src_path: Path
    dest_path: Path
    is_dir: bool


@dataclass
class TransferPlan:
    source: AssetInstance
    dest_container: Container
    move: bool
    actions: list[PlanAction] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    dest_identity: str = ""


def _pick_adapter(source: AssetInstance, home: Path | None):
    for adapter_cls in ADAPTERS:
        adapter = adapter_cls(home=home)
        if adapter.emits != source.frameworks:
            continue
        return adapter
    return None


def build_plan(source: AssetInstance, dest_container: Container,
               move: bool = False, home: Path | None = None) -> TransferPlan:
    adapter = _pick_adapter(source, home)
    if adapter is None:
        raise TransferError(
            f"no adapter emits {frameworks_key(source.frameworks)}: "
            "cross-framework transfer arrives with Plan 4 (IR translators)")
    dest = adapter.dest_path(source.kind, source.name, dest_container)
    if dest is None:
        raise TransferError(
            f"{source.kind.value} '{source.name}' is not file-shaped for "
            f"{frameworks_key(source.frameworks)}; config-embedded assets "
            "arrive with Plan 4")
    if dest.resolve() == source.path.resolve():
        raise TransferError("source and destination are the same file")

    plan = TransferPlan(source=source, dest_container=dest_container, move=move)
    exists = dest.exists()
    plan.actions.append(PlanAction(
        op="overwrite" if exists else "create",
        src_path=source.path, dest_path=dest, is_dir=source.path.is_dir()))
    if exists:
        plan.warnings.append(f"{dest}: destination exists and will be overwritten")
    if dest_container.is_global or not (dest_container.repo_path / ".git").exists():
        plan.warnings.append("destination is not under version control — "
                             "no undo beyond assetdeck's own rollback")
    plan.dest_identity = identity_for(
        container_key(dest_container), frameworks_key(source.frameworks),
        source.kind.value, source.name)
    return plan
```

Also add the one-line `emits` class constants in this task:
- `claude.py`: `emits = _FRAMEWORKS` (each adapter module already defines `_FRAMEWORKS`); same line in `kiro_shared.py`, `kiro_ide.py`, `kiro_cli.py`, `codex.py`.
- `base.py`: declare `emits: frozenset = frozenset()` with a docstring line "the frameworks tag this adapter stamps on its instances."

Note `dest_container.is_global or not (...)`: guard the repo_path access — when global, short-circuit avoids `None / ".git"`.

- [ ] **Step 4: Run tests** — 6 new pass; full suite 101.

- [ ] **Step 5: Commit** — `git commit -m "feat: transfer plan builder with warnings and framework matching"`

---

### Task 4: Journaled execution with rollback

**Files:**
- Modify: `assetdeck/core/transfer.py`
- Test: `tests/test_transfer_execute.py`

**Interfaces:**
- `ExecutionResult` dataclass: `ok: bool`, `error: str | None`, `performed: list[str]` (human-readable journal lines).
- `execute_plan(plan: TransferPlan, store: ProvenanceStore | None = None, home: Path | None = None) -> ExecutionResult`
- Behavior (binding):
  - Copy: dirs via `shutil.copytree` (dest parents created), files via `shutil.copy2` (+ parent mkdir).
  - Overwrite: capture pre-image first (copy existing dest into a `tempfile.mkdtemp(prefix="assetdeck-rollback-")` dir), then replace (rmtree/unlink + copy).
  - Move: after ALL copies succeed, delete source (rmtree/unlink). Source deletion failure → rollback the copy too.
  - Any failure → restore pre-images, remove created dests, return `ok=False` with `error`; nothing half-done remains.
  - Success + store given → `store.record_operation(action="move"|"copy", source=instance_identity(plan.source), destination=plan.dest_identity, content_hash=<hash of dest via hash_dir/hash_file>, warnings=plan.warnings)` and `store.record_deployment(plan.dest_identity, <same hash>)`.
  - Temp rollback dir removed on success.

- [ ] **Step 1: Write the failing tests**

`tests/test_transfer_execute.py`:

```python
from assetdeck.core.hashing import hash_dir
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.provenance import ProvenanceStore
from assetdeck.core.transfer import build_plan, execute_plan


def skill_instance(repo_path):
    """Duplicated from test_transfer_plan.py — test modules aren't importable
    from each other under pytest's default import mode."""
    skill = repo_path / ".claude" / "skills" / "my-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: my-skill\ndescription: d\n---\nX.\n")
    return AssetInstance(
        kind=AssetKind.SKILL, name="my-skill", container=Container.repo(repo_path),
        frameworks=frozenset({Framework.CLAUDE}), path=skill.resolve(),
        content_hash="h")


def test_copy_executes_and_records(tmp_path):
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    (dest_repo / ".git").mkdir(parents=True)
    store = ProvenanceStore(home=tmp_path / "home")
    plan = build_plan(src, Container.repo(dest_repo))
    result = execute_plan(plan, store=store)
    assert result.ok, result.error
    dest = dest_repo / ".claude" / "skills" / "my-skill"
    assert (dest / "SKILL.md").is_file()
    assert (tmp_path / "a" / ".claude" / "skills" / "my-skill").exists()  # copy keeps src
    rec = store.deployment(plan.dest_identity)
    assert rec is not None and rec.content_hash == hash_dir(dest)
    ops = store.operations()
    assert [o.action for o in ops] == ["copy"]
    store.close()


def test_move_deletes_source(tmp_path):
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    (dest_repo / ".git").mkdir(parents=True)
    plan = build_plan(src, Container.repo(dest_repo), move=True)
    result = execute_plan(plan)
    assert result.ok
    assert not (tmp_path / "a" / ".claude" / "skills" / "my-skill").exists()
    assert (dest_repo / ".claude" / "skills" / "my-skill" / "SKILL.md").is_file()


def test_overwrite_replaces_content(tmp_path):
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    old = dest_repo / ".claude" / "skills" / "my-skill"
    old.mkdir(parents=True)
    (old / "SKILL.md").write_text("old content\n")
    (old / "stale.md").write_text("stale\n")
    plan = build_plan(src, Container.repo(dest_repo))
    result = execute_plan(plan)
    assert result.ok
    assert "old content" not in (old / "SKILL.md").read_text()
    assert not (old / "stale.md").exists()  # replaced wholesale, not merged


def test_failure_rolls_back_overwrite(tmp_path, monkeypatch):
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    old = dest_repo / ".claude" / "skills" / "my-skill"
    old.mkdir(parents=True)
    (old / "SKILL.md").write_text("precious original\n")
    plan = build_plan(src, Container.repo(dest_repo))

    import shutil

    real_copytree = shutil.copytree

    def explode(src_arg, dst_arg, **kw):
        if "rollback" in str(dst_arg):
            return real_copytree(src_arg, dst_arg, **kw)
        raise OSError("disk full")

    monkeypatch.setattr(shutil, "copytree", explode)
    result = execute_plan(plan)
    assert not result.ok
    assert (old / "SKILL.md").read_text() == "precious original\n"


def test_failed_move_keeps_source(tmp_path, monkeypatch):
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    plan = build_plan(src, Container.repo(dest_repo), move=True)

    import shutil

    def explode(path, **kw):
        raise OSError("locked")

    monkeypatch.setattr(shutil, "rmtree", explode)
    result = execute_plan(plan)
    assert not result.ok
    assert (tmp_path / "a" / ".claude" / "skills" / "my-skill" / "SKILL.md").is_file()
    assert not (dest_repo / ".claude" / "skills" / "my-skill").exists()
```

NOTE for the implementer on the last test: with `shutil.rmtree` fully broken, rollback cannot use `rmtree` either — remove created dest dirs with a manual `os.walk` fallback (`_force_remove`) so rollback still works when rmtree is the thing that failed.

- [ ] **Step 2: Verify failure** — ImportError (execute_plan missing).

- [ ] **Step 3: Implement** — append to `transfer.py`:

```python
import os
import shutil
import tempfile

from assetdeck.core.hashing import hash_dir, hash_file
from assetdeck.core.provenance import ProvenanceStore, instance_identity


@dataclass
class ExecutionResult:
    ok: bool
    error: str | None = None
    performed: list[str] = field(default_factory=list)


def _force_remove(path: Path) -> None:
    """Remove a file or tree without shutil.rmtree (rollback must work even
    when rmtree itself is the failure being rolled back)."""
    if path.is_file() or path.is_symlink():
        path.unlink()
        return
    for root, dirs, files in os.walk(path, topdown=False):
        for f in files:
            os.unlink(os.path.join(root, f))
        for d in dirs:
            os.rmdir(os.path.join(root, d))
    os.rmdir(path)


def _copy(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dest)
    else:
        shutil.copy2(src, dest)


def execute_plan(plan: TransferPlan, store: ProvenanceStore | None = None,
                 home: Path | None = None) -> ExecutionResult:
    result = ExecutionResult(ok=True)
    backup_root = Path(tempfile.mkdtemp(prefix="assetdeck-rollback-"))
    backups: list[tuple[Path, Path]] = []   # (original dest, backup copy)
    created: list[Path] = []
    try:
        for i, action in enumerate(plan.actions):
            if action.op == "overwrite":
                backup = backup_root / str(i)
                _copy(action.dest_path, backup)
                backups.append((action.dest_path, backup))
                _force_remove(action.dest_path)
            _copy(action.src_path, action.dest_path)
            created.append(action.dest_path)
            result.performed.append(f"{action.op}: {action.dest_path}")
        if plan.move:
            for action in plan.actions:
                if action.src_path.is_dir():
                    shutil.rmtree(action.src_path)
                else:
                    action.src_path.unlink()
                result.performed.append(f"removed source: {action.src_path}")
    except OSError as e:
        for dest in created:
            if dest.exists():
                _force_remove(dest)
        for original, backup in backups:
            _copy(backup, original)
        return ExecutionResult(ok=False, error=str(e), performed=result.performed)
    finally:
        shutil.rmtree(backup_root, ignore_errors=True)

    if store is not None:
        action0 = plan.actions[0]
        content = (hash_dir(action0.dest_path) if action0.is_dir
                   else hash_file(action0.dest_path))
        store.record_operation(
            "move" if plan.move else "copy",
            instance_identity(plan.source), plan.dest_identity, content,
            plan.warnings)
        store.record_deployment(plan.dest_identity, content)
    return result
```

Move the new imports to the top of the file with the existing ones.

- [ ] **Step 4: Run tests** — 5 new pass; full suite 106.

- [ ] **Step 5: Commit** — `git commit -m "feat: journaled plan execution with rollback and provenance recording"`

---

### Task 5: Drift/status computation

**Files:**
- Create: `assetdeck/core/status.py`
- Test: `tests/test_status.py`

**Interfaces:**
- Consumes: `ScanResult`, `ProvenanceStore`, `provenance.instance_identity`.
- Produces:
  - `Badge(StrEnum)`: `UNCHANGED = "unchanged"`, `EDITED = "edited"`, `UNTRACKED = "untracked"`
  - `InstanceStatus` dataclass: `instance: AssetInstance`, `badge: Badge`, `deployed_at: str | None`
  - `AssetGroup` dataclass: `kind: AssetKind`, `name: str`, `statuses: list[InstanceStatus]`, `in_sync: bool` (all content hashes equal)
  - `compute_status(scan: ScanResult, store: ProvenanceStore) -> list[AssetGroup]` — groups by `(kind, name)`, sorted by (kind, name); badge per instance: no deployment record → UNTRACKED; record hash == disk hash → UNCHANGED; else EDITED.
  - `reconcile(scan: ScanResult, store: ProvenanceStore) -> list[str]` — every non-defunct deployment identity absent from the scan's identities is marked defunct; returns marked identities.

- [ ] **Step 1: Write the failing tests**

`tests/test_status.py`:

```python
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.provenance import ProvenanceStore, instance_identity
from assetdeck.core.scanner import ScanResult
from assetdeck.core.status import Badge, compute_status, reconcile


def inst(tmp_path, repo, name, content_hash):
    return AssetInstance(
        kind=AssetKind.SKILL, name=name, container=Container.repo(tmp_path / repo),
        frameworks=frozenset({Framework.CLAUDE}), path=tmp_path / repo / name,
        content_hash=content_hash)


def test_groups_and_badges(tmp_path):
    a = inst(tmp_path, "ra", "skill", "h1")
    b = inst(tmp_path, "rb", "skill", "h1")
    c = inst(tmp_path, "rc", "skill", "h2")
    store = ProvenanceStore(home=tmp_path / "home")
    store.record_deployment(instance_identity(b), "h1")   # unchanged
    store.record_deployment(instance_identity(c), "h1")   # edited since deploy
    scan = ScanResult(instances=[a, b, c])
    (group,) = compute_status(scan, store)
    assert group.kind is AssetKind.SKILL and group.name == "skill"
    assert not group.in_sync
    badges = {s.instance.container.label: s.badge for s in group.statuses}
    assert badges == {"ra": Badge.UNTRACKED, "rb": Badge.UNCHANGED,
                      "rc": Badge.EDITED}
    store.close()


def test_in_sync_group(tmp_path):
    a = inst(tmp_path, "ra", "s", "same")
    b = inst(tmp_path, "rb", "s", "same")
    store = ProvenanceStore(home=tmp_path / "home")
    (group,) = compute_status(ScanResult(instances=[a, b]), store)
    assert group.in_sync
    store.close()


def test_reconcile_marks_vanished_deployments(tmp_path):
    live = inst(tmp_path, "ra", "s", "h")
    store = ProvenanceStore(home=tmp_path / "home")
    store.record_deployment(instance_identity(live), "h")
    store.record_deployment("gone|claude|skill|ghost", "h")
    marked = reconcile(ScanResult(instances=[live]), store)
    assert marked == ["gone|claude|skill|ghost"]
    assert store.deployment("gone|claude|skill|ghost").defunct
    assert not store.deployment(instance_identity(live)).defunct
    store.close()
```

- [ ] **Step 2: Verify failure.**

- [ ] **Step 3: Implement**

`assetdeck/core/status.py`:

```python
"""Drift computation: live scan + provenance decoration (spec §4). All disk
truth comes from the scan; the store only adds authorship badges."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from assetdeck.core.model import AssetInstance, AssetKind
from assetdeck.core.provenance import ProvenanceStore, instance_identity
from assetdeck.core.scanner import ScanResult


class Badge(StrEnum):
    UNCHANGED = "unchanged"
    EDITED = "edited"
    UNTRACKED = "untracked"


@dataclass
class InstanceStatus:
    instance: AssetInstance
    badge: Badge
    deployed_at: str | None


@dataclass
class AssetGroup:
    kind: AssetKind
    name: str
    statuses: list[InstanceStatus]
    in_sync: bool


def compute_status(scan: ScanResult, store: ProvenanceStore) -> list[AssetGroup]:
    grouped: dict[tuple[AssetKind, str], list[AssetInstance]] = {}
    for inst in scan.instances:
        grouped.setdefault((inst.kind, inst.name), []).append(inst)
    groups = []
    for (kind, name), instances in sorted(
            grouped.items(), key=lambda kv: (kv[0][0].value, kv[0][1])):
        statuses = []
        for inst in instances:
            rec = store.deployment(instance_identity(inst))
            if rec is None or rec.defunct:
                badge, deployed_at = Badge.UNTRACKED, None
            elif rec.content_hash == inst.content_hash:
                badge, deployed_at = Badge.UNCHANGED, rec.deployed_at
            else:
                badge, deployed_at = Badge.EDITED, rec.deployed_at
            statuses.append(InstanceStatus(inst, badge, deployed_at))
        hashes = {i.content_hash for i in instances}
        groups.append(AssetGroup(kind, name, statuses, in_sync=len(hashes) == 1))
    return groups


def reconcile(scan: ScanResult, store: ProvenanceStore) -> list[str]:
    live = {instance_identity(i) for i in scan.instances}
    marked = []
    for identity in store.deployment_identities():
        if identity not in live:
            store.mark_defunct(identity)
            marked.append(identity)
    return marked
```

Add to `ProvenanceStore` (provenance.py):

```python
    def deployment_identities(self) -> list[str]:
        rows = self._conn.execute(
            "SELECT identity FROM deployments WHERE defunct = 0").fetchall()
        return [r[0] for r in rows]
```

- [ ] **Step 4: Run tests** — 3 new pass; full suite 109.

- [ ] **Step 5: Commit** — `git commit -m "feat: drift badges and deployment reconciliation"`

---

### Task 6: CLI verbs cp / status / adopt

**Files:**
- Modify: `assetdeck/cli.py`
- Test: `tests/test_cli_transfer.py`

**Interfaces (binding CLI grammar):**
- `assetdeck cp KIND NAME --from PATH|global --to PATH|global [--framework FW] [--move] [--yes]`
  - Resolves the source instance from a fresh scan (roots + globals): match kind+name+container; if multiple frameworks match, `--framework` (a `Framework` value; for shared-kiro assets `kiro-ide` or `kiro-cli` both select the shared instance) disambiguates by membership in `instance.frameworks`; ambiguity without it → error listing candidates on stderr, exit 2.
  - Prints each action line (`create|overwrite: <dest>`) and warnings (`warning: ...`) to stdout; without `--yes` prints `dry run — pass --yes to execute` and exits 0 WITHOUT writing; with `--yes` executes, records provenance, prints `done`, exit 0; execution failure → `error: ...` on stderr, exit 1.
- `assetdeck status [--kind KIND]` — runs `reconcile` then prints one line per group with >1 instance OR any non-untracked badge: `{kind}\t{name}\t{in-sync|DRIFT}` then per instance `  {label}\t{badge}\t{hash8}`.
- `assetdeck adopt KIND NAME --at PATH|global [--framework FW]` — records a deployment for the matched instance at its current hash; prints `adopted`, exit 0.
- `--from/--to/--at` value `"global"` (literal) means global scope; anything else is a repo path.
- Location parser helper: `_container(value: str) -> Container`.

- [ ] **Step 1: Write the failing tests**

`tests/test_cli_transfer.py`:

```python
from assetdeck.cli import main
from assetdeck.core.provenance import ProvenanceStore
from assetdeck.core.settings import Settings, save_settings


def seed(tmp_path):
    root = tmp_path / "github"
    skill = root / "src-repo" / ".claude" / "skills" / "port-me"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: port-me\ndescription: d\n---\nP.\n")
    dest = root / "dst-repo"
    (dest / ".git").mkdir(parents=True)
    save_settings(Settings(roots=[root]), home=tmp_path)
    return root


def test_cp_dry_run_writes_nothing(tmp_path, capsys):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "cp", "skill", "port-me",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo")])
    assert rc == 0
    out = capsys.readouterr().out
    assert "create" in out and "dry run" in out
    assert not (root / "dst-repo" / ".claude").exists()


def test_cp_yes_executes_and_records(tmp_path, capsys):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "cp", "skill", "port-me",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--yes"])
    assert rc == 0
    assert (root / "dst-repo" / ".claude" / "skills" / "port-me" / "SKILL.md").is_file()
    store = ProvenanceStore(home=tmp_path)
    assert [o.action for o in store.operations()] == ["copy"]
    store.close()


def test_cp_move(tmp_path):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "cp", "skill", "port-me",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--move", "--yes"])
    assert rc == 0
    assert not (root / "src-repo" / ".claude" / "skills" / "port-me").exists()


def test_cp_unknown_source_errors(tmp_path, capsys):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "cp", "skill", "nope",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo")])
    assert rc == 2
    assert "no matching asset" in capsys.readouterr().err


def test_adopt_then_status_shows_unchanged(tmp_path, capsys):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "adopt", "skill", "port-me",
               "--at", str(root / "src-repo")])
    assert rc == 0
    rc = main(["--home", str(tmp_path), "status"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "port-me" in out and "unchanged" in out
```

- [ ] **Step 2: Verify failure** — argparse unknown command errors.

- [ ] **Step 3: Implement** — extend `assetdeck/cli.py`. New imports: `build_plan, execute_plan, TransferError` from transfer; `ProvenanceStore` and `Framework`; `compute_status, reconcile, Badge` from status; `scan` already imported.

```python
def _container(value: str, home: Path | None) -> Container:
    if value == "global":
        return Container.global_scope()
    return Container.repo(Path(value))


def _find_instance(args, kind, name, container):
    settings = load_settings(home=args.home)
    result = scan(settings.roots, home=args.home)
    matches = [i for i in result.instances
               if i.kind.value == kind and i.name == name
               and i.container == container]
    if args.framework:
        matches = [i for i in matches
                   if Framework(args.framework) in i.frameworks]
    return matches


def _cmd_cp(args) -> int:
    src_container = _container(args.src, args.home)
    matches = _find_instance(args, args.kind, args.name, src_container)
    if len(matches) != 1:
        if not matches:
            print(f"error: no matching asset {args.kind} '{args.name}' at "
                  f"{args.src}", file=sys.stderr)
        else:
            print("error: ambiguous — pass --framework. candidates:",
                  file=sys.stderr)
            for m in matches:
                print(f"  {'+'.join(sorted(f.value for f in m.frameworks))}",
                      file=sys.stderr)
        return 2
    try:
        plan = build_plan(matches[0], _container(args.to, args.home),
                          move=args.move, home=args.home)
    except TransferError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    for action in plan.actions:
        print(f"{action.op}: {action.dest_path}")
    for w in plan.warnings:
        print(f"warning: {w}")
    if not args.yes:
        print("dry run — pass --yes to execute")
        return 0
    store = ProvenanceStore(home=args.home)
    try:
        result = execute_plan(plan, store=store, home=args.home)
    finally:
        store.close()
    if not result.ok:
        print(f"error: {result.error}", file=sys.stderr)
        return 1
    print("done")
    return 0


def _cmd_status(args) -> int:
    settings = load_settings(home=args.home)
    result = scan(settings.roots, home=args.home)
    store = ProvenanceStore(home=args.home)
    try:
        reconcile(result, store)
        for group in compute_status(result, store):
            if args.kind and group.kind.value != args.kind:
                continue
            interesting = (len(group.statuses) > 1 or
                           any(s.badge is not Badge.UNTRACKED
                               for s in group.statuses))
            if not interesting:
                continue
            sync = "in-sync" if group.in_sync else "DRIFT"
            print(f"{group.kind.value}\t{group.name}\t{sync}")
            for s in group.statuses:
                print(f"  {s.instance.container.label}\t{s.badge.value}"
                      f"\t{s.instance.content_hash[:8]}")
    finally:
        store.close()
    return 0


def _cmd_adopt(args) -> int:
    container = _container(args.at, args.home)
    matches = _find_instance(args, args.kind, args.name, container)
    if len(matches) != 1:
        print(f"error: no matching asset {args.kind} '{args.name}' at {args.at}"
              if not matches else "error: ambiguous — pass --framework",
              file=sys.stderr)
        return 2
    store = ProvenanceStore(home=args.home)
    try:
        from assetdeck.core.provenance import instance_identity
        store.record_deployment(instance_identity(matches[0]),
                                matches[0].content_hash)
        store.record_operation("adopt", "manual", instance_identity(matches[0]),
                               matches[0].content_hash, [])
    finally:
        store.close()
    print("adopted")
    return 0
```

Argparse wiring inside `main()` (after the existing `ls` parser):

```python
    kinds = [k.value for k in AssetKind]
    cp_p = sub.add_parser("cp", help="copy or move a file-shaped asset")
    cp_p.add_argument("kind", choices=kinds)
    cp_p.add_argument("name")
    cp_p.add_argument("--from", required=True, dest="src")
    cp_p.add_argument("--to", required=True)
    cp_p.add_argument("--framework", default=None)
    cp_p.add_argument("--move", action="store_true")
    cp_p.add_argument("--yes", action="store_true")

    status_p = sub.add_parser("status", help="drift and provenance overview")
    status_p.add_argument("--kind", choices=kinds, default=None)

    adopt_p = sub.add_parser("adopt", help="track an existing copy as deployed")
    adopt_p.add_argument("kind", choices=kinds)
    adopt_p.add_argument("name")
    adopt_p.add_argument("--at", required=True)
    adopt_p.add_argument("--framework", default=None)
```

Dispatch: extend the existing try-block dispatch with `cp`/`status`/`adopt` → the three handlers. NOTE: `--from` collides with a Python keyword as attribute; argparse stores it as `from` in the namespace only via `getattr(args, "from")` — the handler code above already does this; in `add_argument` use `dest="from_"`? NO — use `dest="src"` to avoid the keyword entirely: `cp_p.add_argument("--from", required=True, dest="src")` and change the handler to `args.src`. Implementer: use `dest="src"`; adjust the two `getattr(args, "from")` references accordingly.

- [ ] **Step 4: Run tests** — 5 new pass; full suite 108.

- [ ] **Step 5: READ-ONLY real-machine smoke** — `python -m assetdeck.cli status | head -30` (do NOT run cp with --yes against real repos). Record output in report; duplicated skills like wod-toolkit/python-simplifier should appear as DRIFT or in-sync groups.

- [ ] **Step 6: Commit** — `git commit -m "feat: cp/status/adopt cli verbs over transfer and provenance"`

---

## Plan 3 exit criteria

- Full suite green (108 expected).
- `assetdeck status` on the real machine shows cross-repo duplicate groups with drift flags (read-only).
- `cp` without `--yes` never writes; with `--yes` in tmp fixtures copies/moves/overwrites with rollback proven by fault injection.
- Provenance DB decorates only; never trusted over disk; defunct reconciliation works.
- Carry-forwards: config-embedded transfer and cross-framework transfer explicitly refused with messages naming Plan 4.

## Plan errata & follow-ups (from execution)

- Plan sample code bugs fixed during execution: `with_suffix(".md")` name
  corruption (`1017d7d`); rollback not exception-safe (`bab50ce`, `b7afa6b`);
  post-review batch (`625e15c`..`5adbede`): move-deletion disclosure,
  provenance-recording guard, --framework validation, ancestry guard,
  deterministic + resurrecting reconcile.
- **Deferred to Plan 4:** adapter-owned `dest_warnings()` hook so Codex plans
  warn about the trust-gate re-prompt (CLAUDE.md gotcha); uniform notice for
  wrong-shape hooks[trigger] values.
- **Deferred to Plan 5:** sqlite check_same_thread strategy for the web layer;
  Container.label basename collision in UI views; atomic save_settings;
  status view should surface scan notices.
- **Backlog:** symlink fidelity in _copy/_force_remove; operations() should
  return newest-first; direct unit test for the cross-framework refusal branch.
