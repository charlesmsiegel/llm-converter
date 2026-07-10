"""Skill translation: near-lossless (all frameworks share the Agent Skills
standard). Cross-framework skill translation ≈ copying the folder to the
target's path, with Kiro's folder-name==frontmatter-name rule enforced."""
from __future__ import annotations

import re
from pathlib import Path

from assetdeck.core.adapters.claude import ClaudeAdapter
from assetdeck.core.adapters.codex import CodexAdapter
from assetdeck.core.adapters.kiro_shared import KiroSharedAdapter
from assetdeck.core.frontmatter import FrontmatterError, parse_frontmatter
from assetdeck.core.ir import SkillIR, TranslationError, WriteSet
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.translate import register_reader, register_writer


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


_NAME_LINE = re.compile(r"^name:.*$", re.MULTILINE)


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
    text = skill_md.decode("utf-8")
    meta, _ = parse_frontmatter(text)
    if meta.get("name") == folder_name:
        return skill_md
    fence_end = text.index("---", 3)          # start of closing fence
    head, tail = text[:fence_end], text[fence_end:]
    if _NAME_LINE.search(head):
        head = _NAME_LINE.sub(f"name: {folder_name}", head, count=1)
    else:
        head = head.rstrip("\n") + f"\nname: {folder_name}\n"
    ws.report.add("transformed",
                  f"SKILL.md frontmatter name rewritten to '{folder_name}' "
                  "(kiro requires folder name == frontmatter name)")
    return (head + tail).encode("utf-8")


for _fw in (Framework.CLAUDE, Framework.KIRO_IDE, Framework.KIRO_CLI,
            Framework.CODEX):
    register_reader(_fw, AssetKind.SKILL, _read)
    register_writer(_fw, AssetKind.SKILL, _write(_fw))
