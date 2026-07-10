"""Command translation: CLAUDE.md-style slash commands (frontmatter +
prompt body). Claude and Kiro CLI share the same on-disk shape (frontmatter
description/argument-hint over a body with $ARGUMENTS-style placeholders,
passed through verbatim). Codex has no native command kind, so a command
becomes a wrapped SKILL (kind-change, LOSSY-6); Kiro IDE has no command
surface at all and refuses (LOSSY-7)."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from assetdeck.core.adapters.claude import ClaudeAdapter
from assetdeck.core.adapters.codex import CodexAdapter
from assetdeck.core.adapters.kiro_cli import KiroCliAdapter
from assetdeck.core.frontmatter import FrontmatterError, parse_frontmatter
from assetdeck.core.ir import CommandIR, TranslationError, WriteSet
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.translate import dest_preimage, register_reader, register_writer

_PROMPT_FRAMEWORKS = (Framework.CLAUDE, Framework.KIRO_CLI)
# $ARGUMENTS, $1, $A, ... — anything shaped like a placeholder ($[A-Z0-9]
# already covers $ARGUMENTS, since 'A' is in that class), not every literal
# dollar sign in the body.
_PLACEHOLDER_RE = re.compile(r"\$[A-Z0-9]")


def _read(instance: AssetInstance, home: Path | None) -> CommandIR:
    try:
        raw = instance.path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise TranslationError(f"{instance.path}: {e}") from e
    try:
        meta, body = parse_frontmatter(raw)
    except FrontmatterError as e:
        raise TranslationError(f"{instance.path}: {e}") from e
    return CommandIR(
        name=instance.name,
        description=meta.get("description"),
        argument_hint=meta.get("argument-hint"),
        body=body,
        frontmatter=meta,
        raw=raw,
        source_framework=sorted(instance.frameworks)[0].value)


def _adapter_for(target: Framework, home: Path | None):
    if target is Framework.CLAUDE:
        return ClaudeAdapter(home=home)
    if target is Framework.KIRO_CLI:
        return KiroCliAdapter(home=home)
    return CodexAdapter(home=home)


def _note_dropped_frontmatter(ir: CommandIR, ws: WriteSet,
                              emitted: frozenset[str]) -> None:
    dropped = sorted(k for k in ir.frontmatter if k not in emitted)
    if dropped:
        ws.report.add(
            "dropped",
            f"{ir.name}: unmapped frontmatter keys dropped: {dropped}",
            issue="LOSSY-9")


_PROMPT_EMITTED_KEYS = frozenset({"description", "argument-hint"})
_CODEX_EMITTED_KEYS = frozenset({"description"})


def _write_prompt(target: Framework):
    def writer(ir: CommandIR, dest_container: Container,
               home: Path | None) -> WriteSet:
        adapter = _adapter_for(target, home)
        dest = adapter.dest_path(AssetKind.COMMAND, ir.name, dest_container)
        meta = {}
        if ir.description is not None:
            meta["description"] = ir.description
        if ir.argument_hint is not None:
            meta["argument-hint"] = ir.argument_hint
        if meta:
            frontmatter = yaml.safe_dump(meta, sort_keys=False)
            text = f"---\n{frontmatter}---\n{ir.body}"
        else:
            text = ir.body
        ws = WriteSet()
        ws.preimages[dest] = dest_preimage(dest)
        ws.files[dest] = text.encode("utf-8")
        ws.report.add("mapped", f"{ir.name} -> {target.value} command prompt")
        if _PLACEHOLDER_RE.search(ir.body):
            ws.report.add("mapped", "placeholders passed through")
        _note_dropped_frontmatter(ir, ws, _PROMPT_EMITTED_KEYS)
        ws.dest_kind = AssetKind.COMMAND
        ws.dest_name = ir.name
        return ws
    return writer


def _first_body_line(body: str) -> str:
    for line in body.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[:100]
    return ""


def _write_codex(ir: CommandIR, dest_container: Container,
                  home: Path | None) -> WriteSet:
    adapter = CodexAdapter(home=home)
    dest = adapter.dest_path(AssetKind.SKILL, ir.name, dest_container) / "SKILL.md"
    description = ir.description if ir.description else _first_body_line(ir.body)
    frontmatter = yaml.safe_dump(
        {"name": ir.name, "description": description}, sort_keys=False)
    text = f"---\n{frontmatter}---\n{ir.body}"
    ws = WriteSet()
    ws.preimages[dest] = dest_preimage(dest)
    ws.files[dest] = text.encode("utf-8")
    ws.report.add("kind-change", f"{ir.name}: command wrapped as skill")
    ws.report.add(
        "dropped",
        "codex has no native command kind; wrapped as a skill",
        issue="LOSSY-6")
    _note_dropped_frontmatter(ir, ws, _CODEX_EMITTED_KEYS)
    ws.dest_kind = AssetKind.SKILL
    ws.dest_name = ir.name
    return ws


def _write_kiro_ide(ir: CommandIR, dest_container: Container,
                     home: Path | None) -> WriteSet:
    raise TranslationError(
        f"{ir.name}: kiro-ide has no native command kind (LOSSY-7)")


def _write_verbatim(target: Framework, ir: CommandIR, dest_container: Container,
                     home: Path | None, fallback_writer=None) -> WriteSet:
    adapter = _adapter_for(target, home)
    dest = adapter.dest_path(AssetKind.COMMAND, ir.name, dest_container)
    if dest is None:
        if fallback_writer is not None:
            return fallback_writer(ir, dest_container, home)
        raise TranslationError(
            f"{ir.name}: no {target.value} command destination for this "
            "container")
    ws = WriteSet()
    ws.preimages[dest] = dest_preimage(dest)
    ws.files[dest] = ir.raw.encode("utf-8")
    ws.report.add("mapped", f"{ir.name} (verbatim, same framework)")
    ws.dest_kind = AssetKind.COMMAND
    ws.dest_name = ir.name
    return ws


def _write(target: Framework):
    if target in _PROMPT_FRAMEWORKS:
        cross_writer = _write_prompt(target)
    elif target is Framework.CODEX:
        cross_writer = _write_codex
    else:
        cross_writer = _write_kiro_ide

    def writer(ir: CommandIR, dest_container: Container,
               home: Path | None) -> WriteSet:
        if target.value == ir.source_framework:
            # For CODEX same-framework, fall back to skill-wrap if no command destination
            fallback = cross_writer if target is Framework.CODEX else None
            return _write_verbatim(target, ir, dest_container, home, fallback)
        return cross_writer(ir, dest_container, home)
    return writer


for _fw in (Framework.CLAUDE, Framework.KIRO_CLI, Framework.CODEX):
    register_reader(_fw, AssetKind.COMMAND, _read)

for _fw in (Framework.CLAUDE, Framework.KIRO_CLI, Framework.KIRO_IDE,
            Framework.CODEX):
    register_writer(_fw, AssetKind.COMMAND, _write(_fw))
