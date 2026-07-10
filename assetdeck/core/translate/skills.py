"""Skill translation: near-lossless (all frameworks share the Agent Skills
standard). Cross-framework skill translation ≈ copying the folder to the
target's path, with Kiro's folder-name==frontmatter-name rule enforced."""
from __future__ import annotations

import re
from pathlib import Path

from assetdeck.core.adapters.claude import ClaudeAdapter
from assetdeck.core.adapters.codex import CodexAdapter
from assetdeck.core.adapters.kiro_shared import KiroSharedAdapter
from assetdeck.core.frontmatter import (FrontmatterError, frontmatter_span,
                                         parse_frontmatter)
from assetdeck.core.ir import SkillIR, TranslationError, WriteSet
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.translate import dest_preimage, register_reader, register_writer


def _read(instance: AssetInstance, home: Path | None) -> SkillIR:
    files: dict[str, bytes] = {}
    # sort by POSIX relative path string, NOT Path objects — Path ordering is
    # case-insensitive on Windows, which would make discovery order
    # platform-dependent (see hashing.py for the same rationale)
    for f in sorted(instance.path.rglob("*"),
                    key=lambda p: p.relative_to(instance.path).as_posix()):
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


_NAME_LINE = re.compile(r"^name\s*:.*$", re.MULTILINE)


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
            file_dest = dest_root / Path(rel)
            ws.preimages[file_dest] = dest_preimage(file_dest)
            ws.files[file_dest] = content
        ws.report.add("mapped", f"skill folder ({len(files)} files)")
        ws.dest_kind = AssetKind.SKILL
        ws.dest_name = ir.name
        return ws
    return writer


def _enforce_name(skill_md: bytes, folder_name: str, ws: WriteSet) -> bytes:
    text = skill_md.decode("utf-8")
    meta, _ = parse_frontmatter(text)
    if meta.get("name") == folder_name:
        return skill_md
    span = frontmatter_span(text)
    if span is None:  # unreachable in practice: parse_frontmatter above validated
        raise TranslationError("SKILL.md frontmatter fence not found")
    start, end = span
    block = text[start:end]
    if _NAME_LINE.search(block):
        block = _NAME_LINE.sub(f"name: {folder_name}", block, count=1)
    else:
        block = block + f"name: {folder_name}\n"
    ws.report.add("transformed",
                  f"SKILL.md frontmatter name rewritten to '{folder_name}' "
                  "(kiro requires folder name == frontmatter name)")
    return (text[:start] + block + text[end:]).encode("utf-8")


for _fw in (Framework.CLAUDE, Framework.KIRO_IDE, Framework.KIRO_CLI,
            Framework.CODEX):
    register_reader(_fw, AssetKind.SKILL, _read)
    register_writer(_fw, AssetKind.SKILL, _write(_fw))
