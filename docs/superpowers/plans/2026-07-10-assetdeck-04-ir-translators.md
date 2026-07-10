# assetdeck Plan 4/6: Canonical IR + File-Shaped Translators

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cross-framework translation for the four file-shaped kinds (skill, context, command, agent) via per-kind canonical IRs, with a per-field report, round-trip identity, and a CLI `translate` verb.

**Architecture:** `ir.py` (IR dataclasses + TranslationReport + WriteSet), `translate/` package with one module per framework (`claude.py`, `kiro.py` — one module serves both dialects since they share skill/steering paths, `codex.py`) plus a `translate/__init__.py` dispatcher. Writers resolve destinations through the existing adapter `dest_path()`. Execution reuses transfer's journaled machinery via a new `execute_writes()`. Config-embedded kinds (mcp, hooks) arrive in Plan 5 with the surgery module.

**Note on plan numbering:** the original 5-plan decomposition split; this is 4/6 (5 = config surgery + embedded kinds, 6 = web GUI).

**Tech Stack:** PyYAML (frontmatter emit), **tomlkit** (new dependency — generating Codex agent TOML), stdlib json.

## Global Constraints

- Purely deterministic translation; no LLM anywhere (spec Decision of Record).
- **Round-trip identity:** `from_ir(to_ir(x), same_framework)` reproduces the source byte-for-byte. Mechanism: every IR carries `raw` (source text) or `files` (source bytes); same-framework writers emit it verbatim. Cross-framework writers use the structured fields.
- Every dropped or transformed field produces a `TranslationNote` with `level="dropped"|"transformed"` and, where it matches a spec §5 lossy edge, `issue="LOSSY-<n>"` (numbers = the spec's numbered list; they become GitHub issue references when the repo goes public).
- Translation NEVER writes without a rendered report + file list and (in the CLI) `--yes`.
- Malformed sources (`FrontmatterError`, bad JSON/TOML) raise `TranslationError` with a clear message — the Plan-1 carry-forward: importers catch parse errors, they don't crash.
- Kiro skill rule enforced on write: SKILL.md frontmatter `name` is rewritten to the destination folder name when they differ, with a `transformed` note.
- No writes outside `tmp_path` in tests; CLI smoke writes only under the session scratchpad.
- Plan-5 carry-forward from Plan 3 errata stays live: adapter `dest_warnings()` hook (Codex trust-gate) — NOT this plan.

## Binding lossy-edge tags used this plan

- LOSSY-1: steering inclusion modes → CLAUDE.md/AGENTS.md (dropped frontmatter)
- LOSSY-4: agent `tools:` grammar mismatches (dropped on cross-framework agent export)
- LOSSY-6: command → codex has no non-deprecated native form (skill-wrap, kind change)
- LOSSY-7: command → kiro-ide has no native kind (refused)
- LOSSY-9: codex agent per-agent config keys → md frontmatter (preserved in extras, dropped on export with note)
- LOSSY-10: AGENTS.override.md → claude (refused)

---

### Task 1: IR dataclasses, report, dispatcher skeleton

**Files:**
- Create: `assetdeck/core/ir.py`
- Create: `assetdeck/core/translate/__init__.py`
- Modify: `pyproject.toml` (add `tomlkit>=0.12`)
- Test: `tests/test_ir.py`

**Interfaces (binding for all later tasks):**

`ir.py`:

```python
"""Canonical per-kind IRs (spec §5). Each IR is the join of framework
capabilities; `raw`/`files` carry the source verbatim so same-framework
round-trips are byte-identical."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


class TranslationError(ValueError):
    pass


@dataclass
class TranslationNote:
    level: str            # "mapped" | "transformed" | "dropped" | "kind-change"
    detail: str
    issue: str | None = None


@dataclass
class TranslationReport:
    notes: list[TranslationNote] = field(default_factory=list)

    def add(self, level: str, detail: str, issue: str | None = None) -> None:
        self.notes.append(TranslationNote(level, detail, issue))

    def lines(self) -> list[str]:
        out = []
        for n in self.notes:
            suffix = f" [{n.issue}]" if n.issue else ""
            out.append(f"{n.level}: {n.detail}{suffix}")
        return out


@dataclass
class WriteSet:
    """What a translation wants to write: absolute dest path → bytes."""
    files: dict[Path, bytes] = field(default_factory=dict)
    report: TranslationReport = field(default_factory=TranslationReport)


@dataclass
class SkillIR:
    name: str
    description: str
    files: dict[str, bytes]        # rel posix path → bytes; includes SKILL.md
    source_framework: str


@dataclass
class ContextIR:
    name: str                      # source name: CLAUDE.md / AGENTS.md / steering/x.md
    body: str
    inclusion: dict                # kiro steering frontmatter; {} when none
    raw: str
    source_framework: str


@dataclass
class CommandIR:
    name: str
    description: str | None
    argument_hint: str | None
    body: str
    frontmatter: dict
    raw: str
    source_framework: str


@dataclass
class AgentIR:
    name: str
    description: str | None
    instructions: str
    model: str | None
    tools: list | None
    extras: dict                   # unmapped source fields, keyed by field name
    raw: str
    source_framework: str
```

`translate/__init__.py` dispatcher (skeleton this task; framework modules register in later tasks):

```python
"""to_ir/from_ir dispatch. Framework modules register per-kind readers and
writers; cross-framework translation is reader → writer."""
from __future__ import annotations

from pathlib import Path

from assetdeck.core.ir import TranslationError, WriteSet
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework

# (framework, kind) -> callable(instance, home) -> IR
_READERS: dict[tuple[Framework, AssetKind], object] = {}
# (framework, kind) -> callable(ir, dest_container, home) -> WriteSet
_WRITERS: dict[tuple[Framework, AssetKind], object] = {}


def register_reader(framework: Framework, kind: AssetKind, fn) -> None:
    _READERS[(framework, kind)] = fn


def register_writer(framework: Framework, kind: AssetKind, fn) -> None:
    _WRITERS[(framework, kind)] = fn


def _source_framework(instance: AssetInstance) -> Framework:
    # shared-kiro instances: either dialect key reads the same file
    return sorted(instance.frameworks)[0]


def to_ir(instance: AssetInstance, home: Path | None = None):
    key = (_source_framework(instance), instance.kind)
    reader = _READERS.get(key)
    if reader is None:
        raise TranslationError(
            f"no reader for {key[0].value}/{key[1].value} (config-embedded "
            "kinds arrive with Plan 5)")
    return reader(instance, home)


def from_ir(ir, target: Framework, dest_container: Container,
            home: Path | None = None) -> WriteSet:
    kind = _ir_kind(ir)
    writer = _WRITERS.get((target, kind))
    if writer is None:
        raise TranslationError(
            f"no writer for {target.value}/{kind.value}")
    return writer(ir, dest_container, home)


def _ir_kind(ir) -> AssetKind:
    from assetdeck.core.ir import AgentIR, CommandIR, ContextIR, SkillIR
    return {SkillIR: AssetKind.SKILL, ContextIR: AssetKind.CONTEXT,
            CommandIR: AssetKind.COMMAND, AgentIR: AssetKind.AGENT}[type(ir)]
```

- [ ] **Step 1: Write the failing tests**

`tests/test_ir.py`:

```python
import pytest

from assetdeck.core.ir import (
    SkillIR, TranslationError, TranslationReport, WriteSet)
from assetdeck.core.model import (
    AssetInstance, AssetKind, Container, Framework)
from assetdeck.core.translate import from_ir, to_ir


def test_report_lines_include_issue_tags():
    r = TranslationReport()
    r.add("mapped", "description")
    r.add("dropped", "inclusion: fileMatch", issue="LOSSY-1")
    assert r.lines() == ["mapped: description",
                         "dropped: inclusion: fileMatch [LOSSY-1]"]


def test_to_ir_without_reader_names_plan_5(tmp_path):
    hook = AssetInstance(
        kind=AssetKind.HOOK, name="settings.json:Stop[0]",
        container=Container.repo(tmp_path),
        frameworks=frozenset({Framework.CLAUDE}),
        path=tmp_path / ".claude" / "settings.json", content_hash="h")
    with pytest.raises(TranslationError, match="Plan 5"):
        to_ir(hook)


def test_from_ir_without_writer_errors():
    ir = SkillIR(name="x", description="d", files={}, source_framework="claude")
    with pytest.raises(TranslationError, match="no writer"):
        from_ir(ir, Framework.CODEX, Container.global_scope())
```

(The last test passes only until Task 2 registers skill writers; adjust it in Task 2 to use a kind that remains unregistered — the test file comment must say so. Simpler: use `Framework.CODEX` with a `ContextIR`? Context writers land Task 3. To keep it stable through the whole plan, register NOTHING for HOOK/MCP and assert on a fabricated unsupported case via the reader path only. Implementer: replace the third test with a second reader-path asserting `no reader` for `(CODEX, MCP_SERVER)`.)

- [ ] **Step 2: Verify failure** — ModuleNotFoundError.
- [ ] **Step 3: Implement** — code above; add `"tomlkit>=0.12"` to pyproject dependencies and `python -m pip install -e .[dev]`.
- [ ] **Step 4: Run tests** — 3 new pass; full suite 126.
- [ ] **Step 5: Commit** — `git commit -m "feat: canonical IR dataclasses and translate dispatcher"`

---

### Task 2: Skill translators (all frameworks)

**Files:**
- Create: `assetdeck/core/translate/skills.py`
- Modify: `assetdeck/core/translate/__init__.py` (import skills at bottom so registration runs)
- Test: `tests/test_translate_skills.py`

**Interfaces:**
- Readers registered for (CLAUDE, SKILL), (KIRO_IDE, SKILL), (KIRO_CLI, SKILL), (CODEX, SKILL): read the skill dir → `SkillIR` (files = every file under the dir, rel posix → bytes; name = folder name; description from SKILL.md frontmatter, `""` if absent; FrontmatterError → TranslationError).
- Writers registered for the same four: resolve dest dir via the right adapter's `dest_path(SKILL, ir.name, dest_container)` (kiro targets use `KiroSharedAdapter`), emit every file verbatim. Kiro targets: if SKILL.md frontmatter `name` != folder name, rewrite just that frontmatter value (`transformed` note). All targets: report `mapped: skill folder (<N> files)`.

- [ ] **Step 1: Write the failing tests**

`tests/test_translate_skills.py`:

```python
from assetdeck.core.frontmatter import parse_frontmatter
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.translate import from_ir, to_ir


def make_skill_instance(tmp_path, fw_dir=".claude", frameworks=(Framework.CLAUDE,)):
    d = tmp_path / "src" / fw_dir / "skills" / "port-me"
    (d / "references").mkdir(parents=True)
    (d / "SKILL.md").write_bytes(
        b"---\nname: port-me\ndescription: does things\n---\nBody.\n")
    (d / "references" / "extra.md").write_bytes(b"extra\n")
    return AssetInstance(
        kind=AssetKind.SKILL, name="port-me",
        container=Container.repo(tmp_path / "src"),
        frameworks=frozenset(frameworks), path=d.resolve(), content_hash="h")


def test_round_trip_same_framework_is_byte_identical(tmp_path):
    inst = make_skill_instance(tmp_path)
    ir = to_ir(inst)
    ws = from_ir(ir, Framework.CLAUDE, Container.repo(tmp_path / "dst"))
    dest_root = (tmp_path / "dst").resolve() / ".claude" / "skills" / "port-me"
    assert ws.files[dest_root / "SKILL.md"] == \
        (inst.path / "SKILL.md").read_bytes()
    assert ws.files[dest_root / "references" / "extra.md"] == b"extra\n"


def test_claude_to_codex_targets_agents_skills(tmp_path):
    inst = make_skill_instance(tmp_path)
    ws = from_ir(to_ir(inst), Framework.CODEX, Container.repo(tmp_path / "dst"))
    assert any(".agents" in str(p) for p in ws.files)


def test_claude_to_kiro_rewrites_mismatched_name(tmp_path):
    inst = make_skill_instance(tmp_path)
    (inst.path / "SKILL.md").write_bytes(
        b"---\nname: wrong-name\ndescription: d\n---\nBody.\n")
    ws = from_ir(to_ir(inst), Framework.KIRO_IDE, Container.repo(tmp_path / "dst"))
    dest_root = (tmp_path / "dst").resolve() / ".kiro" / "skills" / "port-me"
    meta, _ = parse_frontmatter(ws.files[dest_root / "SKILL.md"].decode())
    assert meta["name"] == "port-me"
    assert any(n.level == "transformed" for n in ws.report.notes)


def test_kiro_reader_accepts_shared_instance(tmp_path):
    inst = make_skill_instance(
        tmp_path, fw_dir=".kiro",
        frameworks=(Framework.KIRO_IDE, Framework.KIRO_CLI))
    ir = to_ir(inst)
    assert ir.name == "port-me"
    assert ir.source_framework in ("kiro-ide", "kiro-cli")
```

- [ ] **Step 2: Verify failure.**
- [ ] **Step 3: Implement**

`assetdeck/core/translate/skills.py`:

```python
"""Skill translation: near-lossless (all frameworks share the Agent Skills
standard). Cross-framework skill translation ≈ copying the folder to the
target's path, with Kiro's folder-name==frontmatter-name rule enforced."""
from __future__ import annotations

from pathlib import Path

from assetdeck.core.adapters.claude import ClaudeAdapter
from assetdeck.core.adapters.codex import CodexAdapter
from assetdeck.core.adapters.kiro_shared import KiroSharedAdapter
from assetdeck.core.frontmatter import FrontmatterError, parse_frontmatter
from assetdeck.core.ir import SkillIR, TranslationError, WriteSet
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.translate import register_reader, register_writer

import yaml


def _read(instance: AssetInstance, home: Path | None) -> SkillIR:
    files: dict[str, bytes] = {}
    for f in sorted(instance.path.rglob("*")):
        if f.is_file():
            files[f.relative_to(instance.path).as_posix()] = f.read_bytes()
    skill_md = files.get("SKILL.md")
    if skill_md is None:
        raise TranslationError(f"{instance.path}: no SKILL.md")
    try:
        meta, _ = parse_frontmatter(skill_md.decode("utf-8"))
    except (FrontmatterError, UnicodeDecodeError) as e:
        raise TranslationError(f"{instance.path}/SKILL.md: {e}") from e
    return SkillIR(
        name=instance.name,
        description=str(meta.get("description", "")),
        files=files,
        source_framework=sorted(instance.frameworks)[0].value)


def _adapter_for(target: Framework, home: Path | None):
    if target is Framework.CLAUDE:
        return ClaudeAdapter(home=home)
    if target in (Framework.KIRO_IDE, Framework.KIRO_CLI):
        return KiroSharedAdapter(home=home)
    return CodexAdapter(home=home)


def _write(target: Framework):
    def writer(ir: SkillIR, dest_container: Container,
               home: Path | None) -> WriteSet:
        adapter = _adapter_for(target, home)
        dest_root = adapter.dest_path(AssetKind.SKILL, ir.name, dest_container)
        ws = WriteSet()
        files = dict(ir.files)
        if target in (Framework.KIRO_IDE, Framework.KIRO_CLI):
            files["SKILL.md"] = _enforce_name(files["SKILL.md"], ir.name, ws)
        for rel, content in files.items():
            ws.files[dest_root / Path(rel)] = content
        ws.report.add("mapped", f"skill folder ({len(files)} files)")
        return ws
    return writer


def _enforce_name(skill_md: bytes, folder_name: str, ws: WriteSet) -> bytes:
    meta, body = parse_frontmatter(skill_md.decode("utf-8"))
    if meta.get("name") == folder_name:
        return skill_md
    meta["name"] = folder_name
    ws.report.add("transformed",
                  f"SKILL.md frontmatter name rewritten to '{folder_name}' "
                  "(kiro requires folder name == frontmatter name)")
    fm = yaml.safe_dump(meta, sort_keys=False).strip()
    return f"---\n{fm}\n---\n{body}".encode("utf-8")


for _fw in (Framework.CLAUDE, Framework.KIRO_IDE, Framework.KIRO_CLI,
            Framework.CODEX):
    register_reader(_fw, AssetKind.SKILL, _read)
    register_writer(_fw, AssetKind.SKILL, _write(_fw))
```

Append to `translate/__init__.py` bottom:

```python
from assetdeck.core.translate import skills as _skills  # noqa: E402,F401  (registration)
```

(If this import placement creates a circular-import problem — skills imports from `translate` — use the standard fix: move the registration import inside a `_ensure_registered()` called lazily by `to_ir`/`from_ir`, importing `assetdeck.core.translate.skills` via importlib. Implementer: verify imports work by running the tests; pick whichever mechanism keeps `python -c "from assetdeck.core.translate import to_ir"` working.)

- [ ] **Step 4: Run tests** — 4 new pass; full suite 130.
- [ ] **Step 5: Commit** — `git commit -m "feat: skill translators for all four frameworks"`

---

### Task 3: Context translators

**Files:**
- Create: `assetdeck/core/translate/context.py`
- Modify: `assetdeck/core/translate/__init__.py` (registration import)
- Test: `tests/test_translate_context.py`

**Interfaces (binding):**
- Readers: (CLAUDE, CONTEXT) reads CLAUDE.md (no frontmatter parse — body = whole text, inclusion={}); (KIRO_*, CONTEXT) reads steering file (frontmatter → inclusion dict; body after fence); (CODEX, CONTEXT) reads AGENTS.md / AGENTS.override.md (inclusion={}).
- Writers:
  - → CLAUDE: name forced to `CLAUDE.md`; body only. Non-empty inclusion (any key besides `inclusion: always`) → `dropped` note LOSSY-1. Source name `AGENTS.override.md` → `TranslationError` citing LOSSY-10.
  - → CODEX: name forced to `AGENTS.md` (same LOSSY-1 rule for inclusion; steering basename noted as `transformed`).
  - → KIRO_IDE/KIRO_CLI: name = `steering/<stem-lowercase>.md` of the source name (CLAUDE.md → `steering/claude.md`, AGENTS.md → `steering/agents.md`, steering names pass through); frontmatter emitted with source inclusion or `inclusion: always` default; note `transformed: wrapped as always-on steering file` for non-steering sources.
- Same-framework round trip: writer emits `ir.raw` verbatim when `target.value == ir.source_framework` and the name maps to itself.

- [ ] **Step 1: Write the failing tests**

`tests/test_translate_context.py`:

```python
import pytest

from assetdeck.core.frontmatter import parse_frontmatter
from assetdeck.core.ir import TranslationError
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.translate import from_ir, to_ir


def ctx_instance(tmp_path, relpath, text, frameworks, name):
    p = tmp_path / "src" / relpath
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return AssetInstance(
        kind=AssetKind.CONTEXT, name=name,
        container=Container.repo(tmp_path / "src"),
        frameworks=frozenset(frameworks), path=p.resolve(), content_hash="h")


def test_claude_to_codex_is_a_rename(tmp_path):
    inst = ctx_instance(tmp_path, "CLAUDE.md", "# Project\nRules.\n",
                        (Framework.CLAUDE,), "CLAUDE.md")
    ws = from_ir(to_ir(inst), Framework.CODEX, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / "AGENTS.md"
    assert ws.files[dest].decode() == "# Project\nRules.\n"


def test_claude_to_kiro_wraps_as_steering(tmp_path):
    inst = ctx_instance(tmp_path, "CLAUDE.md", "Rules.\n",
                        (Framework.CLAUDE,), "CLAUDE.md")
    ws = from_ir(to_ir(inst), Framework.KIRO_IDE, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".kiro" / "steering" / "claude.md"
    meta, body = parse_frontmatter(ws.files[dest].decode())
    assert meta == {"inclusion": "always"}
    assert body == "Rules.\n"


def test_steering_filematch_to_claude_drops_with_lossy1(tmp_path):
    text = "---\ninclusion: fileMatch\nfileMatchPattern: '**/*.ts'\n---\nTS rules.\n"
    inst = ctx_instance(tmp_path, ".kiro/steering/ts.md", text,
                        (Framework.KIRO_IDE, Framework.KIRO_CLI), "steering/ts.md")
    ws = from_ir(to_ir(inst), Framework.CLAUDE, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / "CLAUDE.md"
    assert ws.files[dest].decode() == "TS rules.\n"
    assert any(n.issue == "LOSSY-1" for n in ws.report.notes)


def test_override_to_claude_refused(tmp_path):
    inst = ctx_instance(tmp_path, "AGENTS.override.md", "override\n",
                        (Framework.CODEX,), "AGENTS.override.md")
    with pytest.raises(TranslationError, match="LOSSY-10"):
        from_ir(to_ir(inst), Framework.CLAUDE, Container.repo(tmp_path / "dst"))


def test_same_framework_round_trip_verbatim(tmp_path):
    text = "---\ninclusion: manual\n---\nManual steering.\n"
    inst = ctx_instance(tmp_path, ".kiro/steering/manual.md", text,
                        (Framework.KIRO_IDE, Framework.KIRO_CLI), "steering/manual.md")
    ws = from_ir(to_ir(inst), Framework.KIRO_IDE, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".kiro" / "steering" / "manual.md"
    assert ws.files[dest].decode() == text
```

- [ ] **Step 2: Verify failure.**
- [ ] **Step 3: Implement** `translate/context.py` per the binding rules (structure mirrors skills.py: `_read` builds ContextIR — steering sources parse frontmatter into `inclusion`, others body-only; `_write(target)` closures registered for all four frameworks; adapters: ClaudeAdapter / KiroSharedAdapter / CodexAdapter dest_path(CONTEXT, name, container); same-framework identity check first: `if target.value == ir.source_framework and <mapped name> == ir.name: emit ir.raw`). Registration import appended in `translate/__init__.py`.
- [ ] **Step 4: Run tests** — 5 new pass; full suite 135.
- [ ] **Step 5: Commit** — `git commit -m "feat: context translators (claude/agents.md/steering)"`

---

### Task 4: Command translators

**Files:**
- Create: `assetdeck/core/translate/commands.py`
- Modify: `assetdeck/core/translate/__init__.py`
- Test: `tests/test_translate_commands.py`

**Interfaces (binding):**
- Readers: (CLAUDE, COMMAND) — frontmatter (description, argument-hint) + body; (KIRO_CLI, COMMAND) — same parse (kiro prompt frontmatter undocumented → whatever parses lands in `frontmatter`); (CODEX, COMMAND) — frontmatter (`description`, `argument-hint`).
- Writers:
  - → CLAUDE / KIRO_CLI: frontmatter (description, argument-hint when present) + body; placeholders pass through verbatim (`mapped` note: "placeholders passed through").
  - → CODEX: **kind change** — emits a SKILL: `<skills dest>/<name>/SKILL.md` with frontmatter `name: <name>`, `description: <description or first body line>` and the command body; notes `kind-change: command wrapped as skill` + `dropped`-level note with LOSSY-6.
  - → KIRO_IDE: `TranslationError` citing LOSSY-7 (no native command kind).
- Same-framework: raw verbatim.

- [ ] **Step 1: Write the failing tests**

`tests/test_translate_commands.py`:

```python
import pytest

from assetdeck.core.frontmatter import parse_frontmatter
from assetdeck.core.ir import TranslationError
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.translate import from_ir, to_ir


def cmd_instance(tmp_path, text="---\ndescription: fixes issues\n---\nFix $ARGUMENTS.\n"):
    p = tmp_path / "src" / ".claude" / "commands" / "fix-issue.md"
    p.parent.mkdir(parents=True)
    p.write_text(text, encoding="utf-8")
    return AssetInstance(
        kind=AssetKind.COMMAND, name="fix-issue",
        container=Container.repo(tmp_path / "src"),
        frameworks=frozenset({Framework.CLAUDE}), path=p.resolve(),
        content_hash="h")


def test_claude_to_kiro_cli_prompt(tmp_path):
    inst = cmd_instance(tmp_path)
    ws = from_ir(to_ir(inst), Framework.KIRO_CLI, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".kiro" / "prompts" / "fix-issue.md"
    meta, body = parse_frontmatter(ws.files[dest].decode())
    assert meta["description"] == "fixes issues"
    assert "$ARGUMENTS" in body


def test_claude_to_codex_wraps_as_skill(tmp_path):
    inst = cmd_instance(tmp_path)
    ws = from_ir(to_ir(inst), Framework.CODEX, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".agents" / "skills" / "fix-issue" / "SKILL.md"
    meta, body = parse_frontmatter(ws.files[dest].decode())
    assert meta["name"] == "fix-issue"
    assert meta["description"] == "fixes issues"
    assert "Fix $ARGUMENTS." in body
    assert any(n.level == "kind-change" for n in ws.report.notes)
    assert any(n.issue == "LOSSY-6" for n in ws.report.notes)


def test_command_to_kiro_ide_refused(tmp_path):
    inst = cmd_instance(tmp_path)
    with pytest.raises(TranslationError, match="LOSSY-7"):
        from_ir(to_ir(inst), Framework.KIRO_IDE, Container.repo(tmp_path / "dst"))


def test_same_framework_verbatim(tmp_path):
    text = "---\ndescription: d\nargument-hint: '[issue]'\n---\nBody $1.\n"
    inst = cmd_instance(tmp_path, text)
    ws = from_ir(to_ir(inst), Framework.CLAUDE, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".claude" / "commands" / "fix-issue.md"
    assert ws.files[dest].decode() == text
```

- [ ] **Step 2: Verify failure.**
- [ ] **Step 3: Implement** `translate/commands.py` following the established module shape (readers parse via parse_frontmatter with TranslationError wrapping; writers per target; codex writer computes the SKILL dest via `CodexAdapter.dest_path(AssetKind.SKILL, ir.name, dest_container)`; description default = first non-empty body line truncated to 100 chars when frontmatter has none). Registration import in `__init__`.
- [ ] **Step 4: Run tests** — 4 new pass; full suite 139.
- [ ] **Step 5: Commit** — `git commit -m "feat: command translators with codex skill-wrap"`

---

### Task 5: Agent translators

**Files:**
- Create: `assetdeck/core/translate/agents.py`
- Modify: `assetdeck/core/translate/__init__.py`
- Test: `tests/test_translate_agents.py`

**Interfaces (binding):**
- Readers:
  - (CLAUDE, AGENT) / (KIRO_IDE, AGENT): md frontmatter → name (fallback instance name), description, model, tools (list or None); everything else in frontmatter → `extras`; body → instructions.
  - (KIRO_CLI, AGENT): JSON → name, description, `prompt` → instructions (when `prompt` is a `file://` URI: TranslationError explaining unsupported v1), `model`, `tools`; other keys → extras.
  - (CODEX, AGENT): TOML (tomllib) → name, description, `developer_instructions` → instructions, `model`; other keys → extras.
- Writers:
  - → CLAUDE / KIRO_IDE: md with frontmatter {name, description?, model?} + body=instructions. `tools` present → `dropped` note LOSSY-4 (grammar differs; not written). extras non-empty → `dropped` note LOSSY-9 listing keys.
  - → KIRO_CLI: JSON `{"name", "description"?, "prompt": instructions, "model"?}` via `json.dumps(indent=2)`. Same LOSSY-4/9 rules.
  - → CODEX: TOML via tomlkit: name, description?, `developer_instructions`, model?. Same LOSSY-4/9 rules.
  - Same-framework: raw verbatim.

- [ ] **Step 1: Write the failing tests**

`tests/test_translate_agents.py`:

```python
import json
import tomllib

import pytest

from assetdeck.core.frontmatter import parse_frontmatter
from assetdeck.core.ir import TranslationError
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.translate import from_ir, to_ir

MD = "---\nname: reviewer\ndescription: reviews code\nmodel: sonnet\ntools: [Read, Grep]\n---\nYou review code.\n"


def agent_instance(tmp_path, relpath, text, fw, name="reviewer"):
    p = tmp_path / "src" / relpath
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return AssetInstance(
        kind=AssetKind.AGENT, name=name,
        container=Container.repo(tmp_path / "src"),
        frameworks=frozenset({fw}), path=p.resolve(), content_hash="h")


def test_claude_to_codex_toml(tmp_path):
    inst = agent_instance(tmp_path, ".claude/agents/reviewer.md", MD, Framework.CLAUDE)
    ws = from_ir(to_ir(inst), Framework.CODEX, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".codex" / "agents" / "reviewer.toml"
    doc = tomllib.loads(ws.files[dest].decode())
    assert doc["name"] == "reviewer"
    assert doc["developer_instructions"] == "You review code.\n"
    assert doc["model"] == "sonnet"
    assert any(n.issue == "LOSSY-4" for n in ws.report.notes)  # tools dropped


def test_claude_to_kiro_ide_md(tmp_path):
    inst = agent_instance(tmp_path, ".claude/agents/reviewer.md", MD, Framework.CLAUDE)
    ws = from_ir(to_ir(inst), Framework.KIRO_IDE, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".kiro" / "agents" / "reviewer.md"
    meta, body = parse_frontmatter(ws.files[dest].decode())
    assert meta["name"] == "reviewer" and meta["model"] == "sonnet"
    assert "tools" not in meta
    assert body == "You review code.\n"


def test_kiro_cli_json_to_claude(tmp_path):
    src = json.dumps({"name": "deploy", "description": "deploys",
                      "prompt": "You deploy.", "toolAliases": {"x": "y"}})
    inst = agent_instance(tmp_path, ".kiro/agents/deploy.json", src,
                          Framework.KIRO_CLI, name="deploy")
    ws = from_ir(to_ir(inst), Framework.CLAUDE, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".claude" / "agents" / "deploy.md"
    meta, body = parse_frontmatter(ws.files[dest].decode())
    assert meta == {"name": "deploy", "description": "deploys"}
    assert body == "You deploy.\n" or body == "You deploy."
    assert any(n.issue == "LOSSY-9" for n in ws.report.notes)  # toolAliases


def test_file_uri_prompt_refused(tmp_path):
    src = json.dumps({"name": "x", "prompt": "file://prompts/x.md"})
    inst = agent_instance(tmp_path, ".kiro/agents/x.json", src,
                          Framework.KIRO_CLI, name="x")
    with pytest.raises(TranslationError, match="file://"):
        to_ir(inst)


def test_codex_toml_to_kiro_cli_json(tmp_path):
    src = 'name = "researcher"\ndeveloper_instructions = "You research."\nmodel_reasoning_effort = "high"\n'
    inst = agent_instance(tmp_path, ".codex/agents/researcher.toml", src,
                          Framework.CODEX, name="researcher")
    ws = from_ir(to_ir(inst), Framework.KIRO_CLI, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".kiro" / "agents" / "researcher.json"
    data = json.loads(ws.files[dest].decode())
    assert data["prompt"] == "You research."
    assert any(n.issue == "LOSSY-9" for n in ws.report.notes)


def test_same_framework_verbatim(tmp_path):
    inst = agent_instance(tmp_path, ".claude/agents/reviewer.md", MD, Framework.CLAUDE)
    ws = from_ir(to_ir(inst), Framework.CLAUDE, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".claude" / "agents" / "reviewer.md"
    assert ws.files[dest].decode() == MD
```

- [ ] **Step 2: Verify failure.**
- [ ] **Step 3: Implement** `translate/agents.py`. Frontmatter writer uses `yaml.safe_dump(meta, sort_keys=False)`; instructions written as body (ensure trailing newline consistency: body written as-is). Dest adapters: ClaudeAdapter / KiroIdeAdapter / KiroCliAdapter / CodexAdapter per target. tomlkit for TOML emit. Registration import in `__init__`.
- [ ] **Step 4: Run tests** — 6 new pass; full suite 145.
- [ ] **Step 5: Commit** — `git commit -m "feat: agent translators across all four dialects"`

---

### Task 6: `translate` CLI verb + write execution

**Files:**
- Modify: `assetdeck/core/transfer.py` (add `execute_writes`)
- Modify: `assetdeck/cli.py` (add `translate` verb)
- Test: `tests/test_cli_translate.py`

**Interfaces (binding):**
- `transfer.execute_writes(files: dict[Path, bytes], store=None, action="translate", source_id="", dest_id="", warnings=None) -> ExecutionResult` — same journal/rollback semantics as execute_plan (backup overwritten files to the rollback tempdir; restore on failure; never raise OSError); on success with store: record_operation(action, source_id, dest_id, hash of the first written file (or dir hash of common parent when multiple — simplest binding rule: hash = `hash_bytes(b"".join(sorted-paths-content))`), warnings) + record_deployment(dest_id, same hash).
- CLI: `assetdeck translate KIND NAME --from LOC --to LOC --to-framework FW [--framework SRC_FW] [--yes]`
  - Resolves source like `cp`; `to_ir` → `from_ir(target=--to-framework)`; prints report lines (`note: ...`) then `write: <path>` per file, then warnings analogous to cp (non-git/global dest; overwrite when any dest file exists); dry-run default; `--yes` executes via `execute_writes` with action="translate".
  - `TranslationError` → stderr, exit 2. dest identity: `identity_for(container_key(dest), target_fw_value, dest_kind, name)` — note dest kind may differ (command→codex = skill); derive from the WriteSet via the dispatcher's `_ir_kind` + the codex-wrap special case: binding rule — dest kind = "skill" when target is codex and source kind is command, else source kind.

- [ ] **Step 1: Write the failing tests**

`tests/test_cli_translate.py`:

```python
from assetdeck.cli import main
from assetdeck.core.settings import Settings, save_settings


def seed(tmp_path):
    root = tmp_path / "github"
    cmd = root / "src-repo" / ".claude" / "commands"
    cmd.mkdir(parents=True)
    (cmd / "fix-issue.md").write_text("---\ndescription: d\n---\nFix $ARGUMENTS.\n")
    skill = root / "src-repo" / ".claude" / "skills" / "port-me"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: port-me\ndescription: d\n---\nP.\n")
    (root / "dst-repo" / ".git").mkdir(parents=True)
    save_settings(Settings(roots=[root]), home=tmp_path)
    return root


def test_translate_dry_run_prints_report_writes_nothing(tmp_path, capsys):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "translate", "skill", "port-me",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--to-framework", "kiro-ide"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "write:" in out and "dry run" in out
    assert not (root / "dst-repo" / ".kiro").exists()


def test_translate_yes_writes_skill_to_kiro(tmp_path):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "translate", "skill", "port-me",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--to-framework", "kiro-ide", "--yes"])
    assert rc == 0
    assert (root / "dst-repo" / ".kiro" / "skills" / "port-me" / "SKILL.md").is_file()


def test_translate_command_to_codex_becomes_skill(tmp_path, capsys):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "translate", "command", "fix-issue",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--to-framework", "codex", "--yes"])
    assert rc == 0
    assert (root / "dst-repo" / ".agents" / "skills" / "fix-issue" / "SKILL.md").is_file()
    out = capsys.readouterr().out
    assert "kind-change" in out


def test_translate_refusal_exits_2(tmp_path, capsys):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "translate", "command", "fix-issue",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--to-framework", "kiro-ide"])
    assert rc == 2
    assert "LOSSY-7" in capsys.readouterr().err
```

- [ ] **Step 2: Verify failure.**
- [ ] **Step 3: Implement.** `execute_writes` refactors execute_plan's backup/rollback core into a shared private helper OR duplicates the small loop with per-file semantics — implementer's choice, but rollback tests from Task 4 of Plan 3 must stay green and `execute_writes` gets its own overwrite-rollback test if the helper is new code (add one: monkeypatch a write to fail after an overwrite backup; assert restore). CLI translate handler mirrors `_cmd_cp` (resolve → report → dry-run gate → execute → provenance).
- [ ] **Step 4: Run tests** — 4-5 new pass; full suite ≥149.
- [ ] **Step 5: Scratchpad smoke** — using `--home` pointed at a scratch dir with a scratch root: translate one REAL global claude skill (read-only source, e.g. `~/.claude/skills/python-simplifier` copied first into the scratch root) to kiro-ide and to codex; verify report output. NEVER write into real framework dirs.
- [ ] **Step 6: Commit** — `git commit -m "feat: translate cli verb over the ir dispatcher"`

---

## Plan 4 exit criteria

- Full suite green (~149).
- `assetdeck translate` moves skills/context/commands/agents across all four frameworks with per-field reports; refusals cite LOSSY tags; dry-run writes nothing.
- Round-trip identity proven for every kind (same-framework byte equality tests).
- tomlkit is the only new dependency.

## Plan errata & follow-ups (from execution)

- Plan sample-code bugs fixed during execution: `_enforce_name` (3 rounds —
  yaml roundtrip corruption → line-targeted → fence-anchored + spaced-colon);
  codex `AGENTS.override.md` now passes through natively (round-trip identity);
  codex same-framework command falls back to skill-wrap for repo targets;
  command writers report dropped frontmatter; provenance keys for translate
  derived from post-write adapter discovery (writers stamp
  WriteSet.dest_kind/dest_name; CLI special-case removed).
- **Deferred (backlog):** nested command/agent names translate into locations
  the target adapters don't scan (kiro prompts/codex skills are top-level
  only) — refuse or flatten with a note; CRLF edge in _enforce_name; yaml
  safe_dump allow_unicode/width cosmetics; warning-text dedup helper when
  Plan 5's dest_warnings() hook lands; ~~AGENTS.md dual-tagging (context._read
  branches on kiro tags — shape will change when tagging arrives)~~ — DONE
  post-v1: repo AGENTS.md now tagged `codex+kiro-cli`; context._read treats a
  file as steering only when Kiro frameworks are its SOLE consumers.
