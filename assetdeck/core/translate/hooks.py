"""Hook translation over config surgery (Plan 5). Readers this task; writers
land in Task 4.

Trigger-name canonical space = Claude's documented events (Global
Constraints): PreToolUse, PostToolUse, UserPromptSubmit, Stop, SubagentStop,
SessionStart, SessionEnd, PreCompact, Notification. Codex copied Claude's
event names verbatim, so codex fragments read with their event untouched
(canonical-set membership is NOT required to read — only at write time,
toward targets that lack the event). Kiro CLI hooks are embedded in agent
JSON keyed by camelCase trigger names that map 1:1 onto the canonical set
(agentSpawn -> SessionStart is the one *transformed* mapping — write-side
records the note, since read-time IR only carries the mapped canonical
event). Kiro IDE speaks two on-disk dialects: legacy single-file
`*.kiro.hook` (event lives at `when.type`, vocabulary distinct from the
canonical set — kept raw when unmapped, write-side refuses) and the current
aggregated `{version, hooks[]}` file (`trigger` field, already PascalCase,
mapped through the same table for uniformity — a no-op for names already in
canonical form)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from assetdeck.core.ir import HookIR, TranslationError
from assetdeck.core.model import AssetInstance, AssetKind, Framework
from assetdeck.core.translate import register_reader

CANONICAL_EVENTS: frozenset[str] = frozenset({
    "PreToolUse", "PostToolUse", "UserPromptSubmit", "Stop", "SubagentStop",
    "SessionStart", "SessionEnd", "PreCompact", "Notification",
})

# Kiro CLI's camelCase trigger vocabulary -> canonical claude event names.
# Also consulted (as a no-op for already-PascalCase names) when reading Kiro
# IDE aggregated-file `trigger` values.
TRIGGER_TO_CANONICAL: dict[str, str] = {
    "preToolUse": "PreToolUse",
    "postToolUse": "PostToolUse",
    "userPromptSubmit": "UserPromptSubmit",
    "agentSpawn": "SessionStart",
    "stop": "Stop",
}

# Shared name grammar for CLAUDE/CODEX/KIRO_CLI: "{file}:{event}[{i}]"
_NAME_RE = re.compile(r"^(?P<file>.+):(?P<trigger>[^\[\]:]+)\[(?P<index>\d+)\]$")


def _parse_indexed_name(name: str) -> tuple[str, str, int]:
    m = _NAME_RE.match(name)
    if not m:
        raise TranslationError(
            f"{name!r}: not a valid hook name (expected "
            "'{file}:{event}[i]')")
    return m.group("file"), m.group("trigger"), int(m.group("index"))


def _load_json(path: Path) -> dict:
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise TranslationError(f"{path}: {e}") from e
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise TranslationError(f"{path}: {e}") from e
    if not isinstance(data, dict):
        raise TranslationError(f"{path}: expected a JSON object")
    return data


def _entry_at(entries: object, index: int, where: str) -> dict:
    if not isinstance(entries, list) or index >= len(entries):
        raise TranslationError(f"no hook entry at {where}")
    entry = entries[index]
    if not isinstance(entry, dict):
        raise TranslationError(f"{where}: entry is not an object")
    return entry


def _read_claude(instance: AssetInstance, home: Path | None) -> HookIR:
    _file, event, index = _parse_indexed_name(instance.name)
    data = _load_json(instance.path)
    hooks = data.get("hooks")
    entries = hooks.get(event) if isinstance(hooks, dict) else None
    entry = _entry_at(entries, index, f"{instance.path}: hooks.{event}[{index}]")
    return HookIR(event=event, fragment=entry,
                 source_framework=Framework.CLAUDE.value,
                 source_name=instance.name)


def _read_codex(instance: AssetInstance, home: Path | None) -> HookIR:
    _file, event, index = _parse_indexed_name(instance.name)
    data = _load_json(instance.path)
    entries = data.get(event)
    entry = _entry_at(entries, index, f"{instance.path}: {event}[{index}]")
    return HookIR(event=event, fragment=entry,
                 source_framework=Framework.CODEX.value,
                 source_name=instance.name)


def _read_kiro_cli(instance: AssetInstance, home: Path | None) -> HookIR:
    _file, trigger, index = _parse_indexed_name(instance.name)
    data = _load_json(instance.path)
    hooks = data.get("hooks")
    entries = hooks.get(trigger) if isinstance(hooks, dict) else None
    if isinstance(entries, dict):
        entries = [entries]
    entry = _entry_at(
        entries, index, f"{instance.path}: hooks.{trigger}[{index}]")
    event = TRIGGER_TO_CANONICAL.get(trigger, trigger)
    return HookIR(event=event, fragment=entry,
                 source_framework=Framework.KIRO_CLI.value,
                 source_name=instance.name)


def _read_kiro_ide_legacy(instance: AssetInstance, data: dict) -> HookIR:
    when = data.get("when")
    type_ = when.get("type") if isinstance(when, dict) else None
    if not isinstance(type_, str):
        raise TranslationError(f"{instance.path}: missing when.type")
    event = TRIGGER_TO_CANONICAL.get(type_, type_)
    return HookIR(event=event, fragment=data,
                 source_framework=Framework.KIRO_IDE.value,
                 source_name=instance.name)


def _read_kiro_ide_aggregated(instance: AssetInstance, data: dict) -> HookIR:
    hooks = data.get("hooks")
    if not isinstance(hooks, list):
        raise TranslationError(f"{instance.path}: no 'hooks' array")
    for i, hook in enumerate(hooks):
        label = None
        if isinstance(hook, dict) and isinstance(hook.get("name"), str):
            label = hook["name"]
        if f"{instance.path.name}:{label or i}" == instance.name:
            if not isinstance(hook, dict):
                raise TranslationError(f"{instance.path}: entry is not an object")
            trigger = hook.get("trigger")
            if not isinstance(trigger, str):
                raise TranslationError(f"{instance.path}: hook missing 'trigger'")
            event = TRIGGER_TO_CANONICAL.get(trigger, trigger)
            return HookIR(event=event, fragment=hook,
                         source_framework=Framework.KIRO_IDE.value,
                         source_name=instance.name)
    raise TranslationError(
        f"{instance.path}: no hook matching {instance.name!r}")


def _read_kiro_ide(instance: AssetInstance, home: Path | None) -> HookIR:
    data = _load_json(instance.path)
    if instance.path.name.endswith(".kiro.hook"):
        return _read_kiro_ide_legacy(instance, data)
    return _read_kiro_ide_aggregated(instance, data)


register_reader(Framework.CLAUDE, AssetKind.HOOK, _read_claude)
register_reader(Framework.CODEX, AssetKind.HOOK, _read_codex)
register_reader(Framework.KIRO_CLI, AssetKind.HOOK, _read_kiro_cli)
register_reader(Framework.KIRO_IDE, AssetKind.HOOK, _read_kiro_ide)
