"""Agent translation: subagent definitions across all four dialects. Claude
and Kiro IDE share a markdown-frontmatter shape (name/description/model/
tools); Kiro CLI uses JSON (`prompt` for instructions, v1 refuses `file://`
prompt references); Codex uses TOML (`developer_instructions`). `tools` is
never round-tripped cross-family (grammars differ too much — LOSSY-4) and any
other unmapped source field is dropped with LOSSY-9."""
from __future__ import annotations

import json
import tomllib
from pathlib import Path

import tomlkit
import yaml

from assetdeck.core.adapters.claude import ClaudeAdapter
from assetdeck.core.adapters.codex import CodexAdapter
from assetdeck.core.adapters.kiro_cli import KiroCliAdapter
from assetdeck.core.adapters.kiro_ide import KiroIdeAdapter
from assetdeck.core.frontmatter import FrontmatterError, parse_frontmatter
from assetdeck.core.ir import AgentIR, TranslationError, WriteSet
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.translate import dest_preimage, register_reader, register_writer

_MD_FRAMEWORKS = (Framework.CLAUDE, Framework.KIRO_IDE)
_KNOWN_MD_KEYS = ("name", "description", "model", "tools")
_KNOWN_JSON_KEYS = ("name", "description", "prompt", "model", "tools")
_KNOWN_TOML_KEYS = ("name", "description", "developer_instructions", "model")


def _read_md(instance: AssetInstance, home: Path | None) -> AgentIR:
    try:
        raw = instance.path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise TranslationError(f"{instance.path}: {e}") from e
    try:
        meta, body = parse_frontmatter(raw)
    except FrontmatterError as e:
        raise TranslationError(f"{instance.path}: {e}") from e
    extras = {k: v for k, v in meta.items() if k not in _KNOWN_MD_KEYS}
    return AgentIR(
        name=meta.get("name", instance.name),
        description=meta.get("description"),
        instructions=body,
        model=meta.get("model"),
        tools=meta.get("tools"),
        extras=extras,
        raw=raw,
        source_framework=sorted(instance.frameworks)[0].value)


def _read_kiro_cli(instance: AssetInstance, home: Path | None) -> AgentIR:
    try:
        raw = instance.path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise TranslationError(f"{instance.path}: {e}") from e
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise TranslationError(f"{instance.path}: {e}") from e
    prompt = data.get("prompt", "")
    if isinstance(prompt, str) and prompt.startswith("file://"):
        raise TranslationError(
            f"{instance.path}: file:// prompt references are not supported "
            "in v1")
    extras = {k: v for k, v in data.items() if k not in _KNOWN_JSON_KEYS}
    return AgentIR(
        name=data.get("name", instance.name),
        description=data.get("description"),
        instructions=prompt,
        model=data.get("model"),
        tools=data.get("tools"),
        extras=extras,
        raw=raw,
        source_framework=sorted(instance.frameworks)[0].value)


def _read_codex(instance: AssetInstance, home: Path | None) -> AgentIR:
    try:
        raw = instance.path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise TranslationError(f"{instance.path}: {e}") from e
    try:
        data = tomllib.loads(raw)
    except tomllib.TOMLDecodeError as e:
        raise TranslationError(f"{instance.path}: {e}") from e
    extras = {k: v for k, v in data.items() if k not in _KNOWN_TOML_KEYS}
    return AgentIR(
        name=data.get("name", instance.name),
        description=data.get("description"),
        instructions=data.get("developer_instructions", ""),
        model=data.get("model"),
        tools=None,
        extras=extras,
        raw=raw,
        source_framework=sorted(instance.frameworks)[0].value)


def _adapter_for(target: Framework, home: Path | None):
    if target is Framework.CLAUDE:
        return ClaudeAdapter(home=home)
    if target is Framework.KIRO_IDE:
        return KiroIdeAdapter(home=home)
    if target is Framework.KIRO_CLI:
        return KiroCliAdapter(home=home)
    return CodexAdapter(home=home)


def _note_dropped(ir: AgentIR, ws: WriteSet) -> None:
    if ir.tools is not None:
        ws.report.add(
            "dropped",
            f"{ir.name}: tools grammar differs across frameworks — not "
            "written", issue="LOSSY-4")
    if ir.extras:
        ws.report.add(
            "dropped",
            f"{ir.name}: unmapped fields dropped: {sorted(ir.extras)}",
            issue="LOSSY-9")


def _write_md(target: Framework):
    def writer(ir: AgentIR, dest_container: Container,
               home: Path | None) -> WriteSet:
        adapter = _adapter_for(target, home)
        dest = adapter.dest_path(AssetKind.AGENT, ir.name, dest_container)
        meta = {"name": ir.name}
        if ir.description is not None:
            meta["description"] = ir.description
        if ir.model is not None:
            meta["model"] = ir.model
        frontmatter = yaml.safe_dump(meta, sort_keys=False)
        text = f"---\n{frontmatter}---\n{ir.instructions}"
        ws = WriteSet()
        ws.preimages[dest] = dest_preimage(dest)
        ws.files[dest] = text.encode("utf-8")
        ws.report.add("mapped", f"{ir.name} -> {target.value} agent")
        _note_dropped(ir, ws)
        ws.dest_kind = AssetKind.AGENT
        ws.dest_name = ir.name
        return ws
    return writer


def _write_kiro_cli(ir: AgentIR, dest_container: Container,
                     home: Path | None) -> WriteSet:
    adapter = KiroCliAdapter(home=home)
    dest = adapter.dest_path(AssetKind.AGENT, ir.name, dest_container)
    data = {"name": ir.name}
    if ir.description is not None:
        data["description"] = ir.description
    data["prompt"] = ir.instructions
    if ir.model is not None:
        data["model"] = ir.model
    ws = WriteSet()
    ws.preimages[dest] = dest_preimage(dest)
    ws.files[dest] = json.dumps(data, indent=2).encode("utf-8")
    ws.report.add("mapped", f"{ir.name} -> {Framework.KIRO_CLI.value} agent")
    _note_dropped(ir, ws)
    ws.dest_kind = AssetKind.AGENT
    ws.dest_name = ir.name
    return ws


def _write_codex(ir: AgentIR, dest_container: Container,
                  home: Path | None) -> WriteSet:
    adapter = CodexAdapter(home=home)
    dest = adapter.dest_path(AssetKind.AGENT, ir.name, dest_container)
    doc = tomlkit.document()
    doc["name"] = ir.name
    if ir.description is not None:
        doc["description"] = ir.description
    doc["developer_instructions"] = ir.instructions
    if ir.model is not None:
        doc["model"] = ir.model
    ws = WriteSet()
    ws.preimages[dest] = dest_preimage(dest)
    ws.files[dest] = tomlkit.dumps(doc).encode("utf-8")
    ws.report.add("mapped", f"{ir.name} -> {Framework.CODEX.value} agent")
    _note_dropped(ir, ws)
    ws.dest_kind = AssetKind.AGENT
    ws.dest_name = ir.name
    return ws


_CROSS_WRITERS = {
    Framework.CLAUDE: _write_md(Framework.CLAUDE),
    Framework.KIRO_IDE: _write_md(Framework.KIRO_IDE),
    Framework.KIRO_CLI: _write_kiro_cli,
    Framework.CODEX: _write_codex,
}


def _write(target: Framework):
    cross_writer = _CROSS_WRITERS[target]

    def writer(ir: AgentIR, dest_container: Container,
               home: Path | None) -> WriteSet:
        if target.value == ir.source_framework:
            adapter = _adapter_for(target, home)
            dest = adapter.dest_path(AssetKind.AGENT, ir.name, dest_container)
            ws = WriteSet()
            ws.preimages[dest] = dest_preimage(dest)
            ws.files[dest] = ir.raw.encode("utf-8")
            ws.report.add("mapped", f"{ir.name} (verbatim, same framework)")
            ws.dest_kind = AssetKind.AGENT
            ws.dest_name = ir.name
            return ws
        return cross_writer(ir, dest_container, home)
    return writer


for _fw in _MD_FRAMEWORKS:
    register_reader(_fw, AssetKind.AGENT, _read_md)
register_reader(Framework.KIRO_CLI, AssetKind.AGENT, _read_kiro_cli)
register_reader(Framework.CODEX, AssetKind.AGENT, _read_codex)

for _fw in (Framework.CLAUDE, Framework.KIRO_IDE, Framework.KIRO_CLI,
            Framework.CODEX):
    register_writer(_fw, AssetKind.AGENT, _write(_fw))
