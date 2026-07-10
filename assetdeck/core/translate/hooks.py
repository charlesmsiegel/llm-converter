"""Hook translation over config surgery (Plan 5). Readers landed in Task 3;
this module also carries the writers (Task 4).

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
canonical form).

Writers: CLAUDE/CODEX both speak the same matcher-group JSON schema
(`{"matcher": ..., "hooks": [{"type": "command", "command": ...}, ...]}`), so
crossing between them (or writing back to the same framework) is a plain
`json_append` of the fragment — no field mapping, only an event-canonicity
gate that's skipped for same-framework writes (a same-framework copy isn't a
translation, so a framework-specific event like codex's PermissionRequest is
never a loss). A KIRO_IDE aggregated source doesn't share that schema, so
writing it toward CLAUDE/CODEX maps the single handler across field-by-field
(`_kiro_ide_entry_to_matcher_group`), disclosing whatever kiro-only keys
don't survive. KIRO_IDE has no shared config file to append into, so writing
an aggregated entry there always creates a fresh standalone file
(`.kiro/hooks/assetdeck-{slug}.json`) rather than growing an existing one; a
same-framework *legacy* `.kiro.hook` source (no `trigger`/`action` shape) is
instead copied back out verbatim as another standalone legacy file
(`.kiro/hooks/assetdeck-{slug}.kiro.hook`), since the aggregated shape can't
represent it. KIRO_CLI hooks live embedded in a specific agent's JSON and
there is no freestanding attachment point to write into, so that direction
always refuses (LOSSY-8)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from assetdeck.core.adapters.claude import ClaudeAdapter
from assetdeck.core.adapters.codex import CodexAdapter
from assetdeck.core.adapters.kiro_ide import KiroIdeAdapter
from assetdeck.core.hashing import hash_bytes
from assetdeck.core.ir import HookIR, TranslationError, WriteSet
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.surgery import json_append
from assetdeck.core.translate import dest_preimage, register_reader, register_writer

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


# --- Writers (Task 4) -------------------------------------------------

_KIRO_SOURCE_VALUES = frozenset({Framework.KIRO_IDE.value, Framework.KIRO_CLI.value})

_SLUG_RE = re.compile(r"[^a-z0-9-]")


def _slugify(name: str) -> str:
    return _SLUG_RE.sub("-", name.lower()).strip("-")


def _require_cross_framework_event(ir: HookIR, target: Framework) -> None:
    """A same-framework write is a copy, not a translation — an
    out-of-canon event (e.g. codex's PermissionRequest) is never a loss
    there. Crossing frameworks is where an unmapped event becomes
    unrepresentable at the destination."""
    if ir.source_framework == target.value:
        return
    if ir.event not in CANONICAL_EVENTS:
        tag = "LOSSY-3" if ir.source_framework in _KIRO_SOURCE_VALUES else "LOSSY-2"
        raise TranslationError(
            f"{ir.event}: not a canonical hook event — {target.value} has "
            f"no equivalent trigger ({tag})")


def _note_agent_spawn_provenance(ir: HookIR, ws: WriteSet) -> None:
    """Kiro CLI's camelCase `agentSpawn` trigger reads as canonical
    SessionStart (module docstring) — read-time IR only carries the mapped
    event, so every writer discloses the original trigger name here."""
    if (ir.source_framework == Framework.KIRO_CLI.value
            and ":agentSpawn[" in ir.source_name):
        ws.report.add(
            "transformed", "trigger agentSpawn mapped to SessionStart")


def _matcher_group_fragment(ir: HookIR, ws: WriteSet, target: Framework) -> dict:
    """Claude/Codex both speak the same matcher-group shape, so any source
    already in that shape (claude, codex, kiro-cli's bare handler) passes
    through untouched. A kiro-ide aggregated source doesn't share that
    shape and needs field-level mapping (module docstring)."""
    if ir.source_framework == Framework.KIRO_IDE.value:
        fragment = _kiro_ide_entry_to_matcher_group(ir, ws)
    else:
        fragment = dict(ir.fragment)
    if ir.source_framework == target.value:
        ws.report.add("mapped", f"{ir.event} (verbatim, same framework)")
    else:
        ws.report.add("mapped", f"{ir.event} -> {target.value} hook")
    return fragment


def _note_settings_local_promotion(ir: HookIR, ws: WriteSet) -> None:
    """Claude's `settings.local.json` is a personal, gitignored-by-default
    file; writing a hook read from it into the shared `settings.json`
    (the only file `config_path` ever targets) changes who it's shared
    with — flag that instead of silently promoting scope."""
    if ir.source_name.startswith("settings.local.json:"):
        ws.report.add(
            "transformed",
            "source was settings.local.json; written to settings.json "
            "(sharing scope changes)")


def _write_claude(ir: HookIR, dest_container: Container,
                  home: Path | None) -> WriteSet:
    _require_cross_framework_event(ir, Framework.CLAUDE)
    adapter = ClaudeAdapter(home=home)
    path = adapter.config_path(AssetKind.HOOK, dest_container)
    ws = WriteSet()
    _note_agent_spawn_provenance(ir, ws)
    _note_settings_local_promotion(ir, ws)
    fragment = _matcher_group_fragment(ir, ws, Framework.CLAUDE)
    original = path.read_bytes() if path.exists() else None
    ws.preimages[path] = hash_bytes(original) if original is not None else ""
    new_bytes, index = json_append(original, ["hooks", ir.event], fragment)
    ws.files[path] = new_bytes
    ws.dest_kind = AssetKind.HOOK
    ws.dest_name = f"{path.name}:{ir.event}[{index}]"
    return ws


def _write_codex(ir: HookIR, dest_container: Container,
                 home: Path | None) -> WriteSet:
    _require_cross_framework_event(ir, Framework.CODEX)
    adapter = CodexAdapter(home=home)
    path = adapter.config_path(AssetKind.HOOK, dest_container)
    ws = WriteSet()
    _note_agent_spawn_provenance(ir, ws)
    fragment = _matcher_group_fragment(ir, ws, Framework.CODEX)
    original = path.read_bytes() if path.exists() else None
    ws.preimages[path] = hash_bytes(original) if original is not None else ""
    new_bytes, index = json_append(original, [ir.event], fragment)
    ws.files[path] = new_bytes
    ws.dest_kind = AssetKind.HOOK
    ws.dest_name = f"{path.name}:{ir.event}[{index}]"
    return ws


def _handler_action(handler: object, ws: WriteSet, where: str) -> dict | None:
    # Detected by the presence of `command` rather than `type == "command"`
    # so a bare single-handler fragment (e.g. Kiro CLI's `{"command": ...}`,
    # which has no `type` field at all) still maps correctly. A handler with
    # neither `command` nor `prompt` carries nothing translatable — noted
    # and skipped by the caller rather than writing a `prompt: None` stub.
    if isinstance(handler, dict) and "command" in handler:
        return {"type": "command", "command": handler["command"]}
    prompt = handler.get("prompt") if isinstance(handler, dict) else None
    if prompt is None:
        ws.report.add(
            "dropped", f"{where}: handler had neither command nor prompt")
        return None
    return {"type": "agent", "prompt": prompt}


def _handlers_and_matcher(fragment: dict) -> tuple[list, object]:
    """Claude/Codex matcher-group fragments carry a `hooks` array of
    handlers plus a top-level `matcher`; anything else (e.g. a Kiro CLI
    fragment, which IS a single handler) is treated as one handler with no
    matcher."""
    if isinstance(fragment.get("hooks"), list):
        return fragment["hooks"], fragment.get("matcher")
    return [fragment], None


# Keys that survive translation at each hop; anything else present on a
# source fragment/handler is disclosed via a `dropped` note rather than
# silently discarded. `commandWindows` (Codex) is the one with a filed
# issue (LOSSY-11, spec item 11) since every other framework here only
# understands a single `command`.
_ENTRY_CONSUMED_KEYS = frozenset({"matcher", "hooks"})
_HANDLER_CONSUMED_KEYS = frozenset({"command", "prompt", "type", "timeout"})


def _note_dropped_keys(ws: WriteSet, where: str, keys: set[str]) -> None:
    if not keys:
        return
    issue = "LOSSY-11" if "commandWindows" in keys else None
    ws.report.add(
        "dropped", f"{where}: {', '.join(sorted(keys))} — dropped",
        issue=issue)


def _is_legacy_kiro_fragment(fragment: dict) -> bool:
    """Legacy `*.kiro.hook` fragments carry `when`/`then`, never `trigger`
    (that's the aggregated dialect's field) — see module docstring."""
    return "trigger" not in fragment and (
        "when" in fragment or "then" in fragment)


def _kiro_ide_entry_to_matcher_group(ir: HookIR, ws: WriteSet) -> dict:
    """Kiro IDE aggregated entries (`{trigger, action, matcher?, timeout?,
    name?}`) don't share Claude/Codex's matcher-group shape (`{matcher?,
    hooks: [...]}`) the way claude<->codex fragments do — map the one
    handler across and disclose whatever kiro-only keys don't survive."""
    fragment = ir.fragment
    action = fragment.get("action")
    handler = action if isinstance(action, dict) else {}
    hook_action = _handler_action(handler, ws, ir.source_name)
    hooks = [hook_action] if hook_action is not None else []
    if "timeout" in fragment and hooks:
        hooks[0]["timeout"] = fragment["timeout"]
    entry: dict = {"hooks": hooks}
    if "matcher" in fragment:
        entry["matcher"] = fragment["matcher"]
    if handler:
        _note_dropped_keys(
            ws, ir.source_name, set(handler) - _HANDLER_CONSUMED_KEYS)
    _note_dropped_keys(
        ws, ir.source_name,
        set(fragment) - {"trigger", "action", "matcher", "timeout"})
    return entry


def _kiro_ide_cross_framework_entries(
        ir: HookIR, ws: WriteSet, slug: str) -> list[dict]:
    """Non-kiro-ide sources (claude/codex matcher-groups, a bare kiro-cli
    handler) written toward kiro-ide's aggregated `{version, hooks[]}`
    dialect — one aggregated entry per handler, named for discovery."""
    handlers, matcher = _handlers_and_matcher(ir.fragment)
    if isinstance(ir.fragment.get("hooks"), list):
        _note_dropped_keys(
            ws, ir.source_name, set(ir.fragment) - _ENTRY_CONSUMED_KEYS)
    entries = []
    for handler in handlers:
        action = _handler_action(handler, ws, ir.source_name)
        if action is None:
            continue
        entry = {"trigger": ir.event, "action": action}
        if matcher is not None:
            entry["matcher"] = matcher
        if isinstance(handler, dict):
            if "timeout" in handler:
                entry["timeout"] = handler["timeout"]
            _note_dropped_keys(
                ws, ir.source_name, set(handler) - _HANDLER_CONSUMED_KEYS)
        entries.append(entry)
    if matcher is not None:
        ws.report.add(
            "transformed", f"{ir.source_name}: matcher passed through")
    for i, entry in enumerate(entries):
        entry["name"] = slug if i == 0 else f"{slug}-{i + 1}"
    if entries:
        ws.report.add(
            "transformed",
            f"handler entries named '{slug}...' for kiro discovery")
    ws.report.add("mapped", f"{ir.event} -> kiro-ide hook")
    return entries


def _write_kiro_ide_legacy(ir: HookIR, adapter: KiroIdeAdapter,
                           dest_container: Container, slug: str,
                           ws: WriteSet) -> WriteSet:
    """A same-framework legacy `.kiro.hook` source has no `trigger`/`action`
    shape at all — write it back as a standalone legacy file, verbatim, so
    KiroIdeAdapter's own legacy discovery (`_legacy_hook`) reads it right
    back (fragment identity via `hash_json_fragment`)."""
    path = adapter.hooks_dir(dest_container) / f"assetdeck-{slug}.kiro.hook"
    ws.report.add(
        "mapped", f"{ir.event} (verbatim, same framework, legacy .kiro.hook)")
    ws.preimages[path] = dest_preimage(path)
    ws.files[path] = (json.dumps(dict(ir.fragment), indent=2) + "\n").encode("utf-8")
    ws.dest_kind = AssetKind.HOOK
    stem = path.name[: -len(".kiro.hook")]
    name = ir.fragment.get("name")
    ws.dest_name = name if isinstance(name, str) and name else stem
    return ws


def _write_kiro_ide(ir: HookIR, dest_container: Container,
                    home: Path | None) -> WriteSet:
    _require_cross_framework_event(ir, Framework.KIRO_IDE)
    ws = WriteSet()
    _note_agent_spawn_provenance(ir, ws)
    adapter = KiroIdeAdapter(home=home)
    slug = _slugify(ir.source_name)

    if (ir.source_framework == Framework.KIRO_IDE.value
            and _is_legacy_kiro_fragment(ir.fragment)):
        return _write_kiro_ide_legacy(ir, adapter, dest_container, slug, ws)

    path = adapter.hooks_dir(dest_container) / f"assetdeck-{slug}.json"

    if ir.source_framework == Framework.KIRO_IDE.value:
        # Same-framework write is a copy, not a translation — insert the
        # fragment exactly as read, untouched (fragment identity via
        # hash_json_fragment). dest_name must still match what the
        # kiro_ide adapter will discover: its own `name` field if a
        # non-empty string, else the entry's index (`label or i`).
        entry = dict(ir.fragment)
        entries = [entry]
        name = entry.get("name")
        label = name if isinstance(name, str) and name else 0
        ws.report.add("mapped", f"{ir.event} (verbatim, same framework)")
    else:
        entries = _kiro_ide_cross_framework_entries(ir, ws, slug)
        label = slug

    doc = {"version": "v1", "hooks": entries}
    ws.preimages[path] = dest_preimage(path)
    ws.files[path] = (json.dumps(doc, indent=2) + "\n").encode("utf-8")
    ws.dest_kind = AssetKind.HOOK
    ws.dest_name = f"{path.name}:{label}"
    return ws


def _write_kiro_cli(ir: HookIR, dest_container: Container,
                    home: Path | None) -> WriteSet:
    raise TranslationError(
        f"{ir.event}: kiro-cli hooks are embedded in a specific agent's "
        "config and need an attachment target — refusing to write "
        "standalone (LOSSY-8)")


register_writer(Framework.CLAUDE, AssetKind.HOOK, _write_claude)
register_writer(Framework.CODEX, AssetKind.HOOK, _write_codex)
register_writer(Framework.KIRO_IDE, AssetKind.HOOK, _write_kiro_ide)
register_writer(Framework.KIRO_CLI, AssetKind.HOOK, _write_kiro_cli)
