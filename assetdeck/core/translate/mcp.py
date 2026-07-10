"""MCP server translation over config surgery (Plan 5): .mcp.json /
~/.claude.json / .kiro/settings/mcp.json share one JSON-family field grammar
(`command`/`args`/`env`/`url`/`headers`/`disabledTools`/`disabled`/
`autoApprove`/`oauth*`); Codex's config.toml `[mcp_servers.*]` speaks a
different dialect (`http_headers`/`disabled_tools`/`enabled`/approval and
timeout knobs). Crossing that family boundary maps the handful of fields
with a direct counterpart and drops the rest (LOSSY-5); staying within a
family (including same-framework) carries the fragment through untouched so
`hash_json_fragment` round-trips hold."""
from __future__ import annotations

import json
import tomllib
from pathlib import Path

from assetdeck.core.adapters.claude import ClaudeAdapter
from assetdeck.core.adapters.codex import CodexAdapter
from assetdeck.core.adapters.kiro_shared import KiroSharedAdapter
from assetdeck.core.hashing import hash_bytes
from assetdeck.core.ir import McpServerIR, TranslationError, WriteSet
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.surgery import json_upsert, toml_upsert
from assetdeck.core.translate import register_reader, register_writer

_KIRO_FRAMEWORKS = (Framework.KIRO_IDE, Framework.KIRO_CLI)
_KIRO_VALUES = frozenset(fw.value for fw in _KIRO_FRAMEWORKS)

_DIRECT_FIELDS = ("command", "args", "env", "url")
# json-family key -> codex key, for fields with a direct codex counterpart
_JSON_TO_CODEX = {"headers": "http_headers", "disabledTools": "disabled_tools"}
_CODEX_TO_JSON = {v: k for k, v in _JSON_TO_CODEX.items()}


def _source_framework(instance: AssetInstance) -> str:
    # Shared kiro instances carry both tags; KIRO_IDE is the canonical tag
    # (KiroSharedAdapter's own "registry slot" framework) — same convention
    # as context.py/skills.py.
    if Framework.KIRO_IDE in instance.frameworks:
        return Framework.KIRO_IDE.value
    return sorted(instance.frameworks)[0].value


def _read_json_family(instance: AssetInstance, home: Path | None) -> McpServerIR:
    try:
        raw = instance.path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise TranslationError(f"{instance.path}: {e}") from e
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise TranslationError(f"{instance.path}: {e}") from e
    servers = data.get("mcpServers")
    if not isinstance(servers, dict) or instance.name not in servers:
        raise TranslationError(
            f"{instance.path}: no mcpServers.{instance.name!r}")
    return McpServerIR(name=instance.name, config=servers[instance.name],
                       source_framework=_source_framework(instance))


def _read_codex(instance: AssetInstance, home: Path | None) -> McpServerIR:
    try:
        raw = instance.path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise TranslationError(f"{instance.path}: {e}") from e
    try:
        data = tomllib.loads(raw)
    except tomllib.TOMLDecodeError as e:
        raise TranslationError(f"{instance.path}: {e}") from e
    servers = data.get("mcp_servers")
    if not isinstance(servers, dict) or instance.name not in servers:
        raise TranslationError(
            f"{instance.path}: no mcp_servers.{instance.name!r}")
    return McpServerIR(name=instance.name, config=servers[instance.name],
                       source_framework=Framework.CODEX.value)


def _same_framework(target: Framework, source_framework: str) -> bool:
    # KIRO_IDE and KIRO_CLI read/write the same shared mcp.json (spec §4),
    # so a source tagged as one Kiro flavor is verbatim-identical to either
    # — not just the exact flavor _source_framework happened to record.
    # Same convention as context.py/skills.py.
    if target.value == source_framework:
        return True
    return target in _KIRO_FRAMEWORKS and source_framework in _KIRO_VALUES


def _adapter_for(target: Framework, home: Path | None):
    if target is Framework.CLAUDE:
        return ClaudeAdapter(home=home)
    if target in _KIRO_FRAMEWORKS:
        return KiroSharedAdapter(home=home)
    return CodexAdapter(home=home)


def _map_fields(config: dict, source_is_codex: bool, target_is_codex: bool,
                ws: WriteSet, name: str) -> dict:
    """Cross-framework field mapping. Same-family pairs (json<->json, e.g.
    claude<->kiro) share one grammar, so the fragment passes through as-is;
    crossing the json/toml family boundary maps the fields with a
    known counterpart and drops the rest (LOSSY-5)."""
    if source_is_codex == target_is_codex:
        return dict(config)
    mapped: dict = {}
    for key, value in config.items():
        if key in _DIRECT_FIELDS:
            mapped[key] = value
            continue
        if not source_is_codex and target_is_codex:
            if key in _JSON_TO_CODEX:
                codex_key = _JSON_TO_CODEX[key]
                mapped[codex_key] = value
                ws.report.add("transformed", f"{name}: {key} -> {codex_key}")
            elif key == "disabled":
                mapped["enabled"] = not value
                ws.report.add(
                    "transformed", f"{name}: disabled -> enabled (inverted)")
            else:
                ws.report.add(
                    "dropped",
                    f"{name}: '{key}' has no codex equivalent — dropped",
                    issue="LOSSY-5")
        else:  # source is codex, target is json-family
            if key in _CODEX_TO_JSON:
                json_key = _CODEX_TO_JSON[key]
                mapped[json_key] = value
                ws.report.add("transformed", f"{name}: {key} -> {json_key}")
            elif key == "enabled":
                mapped["disabled"] = not value
                ws.report.add(
                    "transformed", f"{name}: enabled -> disabled (inverted)")
            else:
                ws.report.add(
                    "dropped",
                    f"{name}: '{key}' has no claude/kiro equivalent — "
                    "dropped", issue="LOSSY-5")
    return mapped


def _server_exists(original: bytes | None, target: Framework,
                   name: str) -> bool:
    if original is None:
        return False
    try:
        if target is Framework.CODEX:
            servers = tomllib.loads(original.decode("utf-8")).get("mcp_servers")
        else:
            servers = json.loads(original.decode("utf-8")).get("mcpServers")
    except (ValueError, UnicodeDecodeError):
        return False
    return isinstance(servers, dict) and name in servers


def _write(target: Framework):
    def writer(ir: McpServerIR, dest_container: Container,
              home: Path | None) -> WriteSet:
        adapter = _adapter_for(target, home)
        path = adapter.config_path(AssetKind.MCP_SERVER, dest_container)
        if path is None:
            raise TranslationError(
                f"{target.value}: no mcp server config location for this "
                "container")
        ws = WriteSet()
        if _same_framework(target, ir.source_framework):
            fragment = dict(ir.config)
            ws.report.add("mapped", f"{ir.name} (verbatim, same framework)")
        else:
            fragment = _map_fields(
                ir.config, ir.source_framework == Framework.CODEX.value,
                target is Framework.CODEX, ws, ir.name)
            ws.report.add("mapped", f"{ir.name} -> {target.value} mcp server")
        original = path.read_bytes() if path.exists() else None
        ws.preimages[path] = hash_bytes(original) if original is not None else ""
        if _server_exists(original, target, ir.name):
            ws.report.add(
                "transformed", f"replaces existing server '{ir.name}'")
        if target is Framework.CODEX:
            ws.files[path] = toml_upsert(original, ["mcp_servers"], ir.name, fragment)
        else:
            ws.files[path] = json_upsert(original, ["mcpServers"], ir.name, fragment)
        ws.dest_kind = AssetKind.MCP_SERVER
        ws.dest_name = ir.name
        return ws
    return writer


register_reader(Framework.CLAUDE, AssetKind.MCP_SERVER, _read_json_family)
register_reader(Framework.KIRO_IDE, AssetKind.MCP_SERVER, _read_json_family)
register_reader(Framework.KIRO_CLI, AssetKind.MCP_SERVER, _read_json_family)
register_reader(Framework.CODEX, AssetKind.MCP_SERVER, _read_codex)

for _fw in (Framework.CLAUDE, Framework.KIRO_IDE, Framework.KIRO_CLI,
            Framework.CODEX):
    register_writer(_fw, AssetKind.MCP_SERVER, _write(_fw))
