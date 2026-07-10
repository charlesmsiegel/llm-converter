import json
import tomllib

import pytest

from assetdeck.core.hashing import hash_json_fragment
from assetdeck.core.ir import TranslationError
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.translate import from_ir, to_ir


def _instance(path, name, fw, container):
    return AssetInstance(
        kind=AssetKind.MCP_SERVER, name=name, container=container,
        frameworks=frozenset({fw}), path=path.resolve(), content_hash="h")


def _claude_source(tmp_path, servers, name="github"):
    src = tmp_path / "src" / ".mcp.json"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
    return _instance(src, name, Framework.CLAUDE, Container.repo(tmp_path / "src"))


def _codex_source(tmp_path, servers, name="github"):
    lines = []
    for server_id, cfg in servers.items():
        lines.append(f"[mcp_servers.{server_id}]")
        for k, v in cfg.items():
            lines.append(f"{k} = {json.dumps(v)}")
    src = tmp_path / "src" / ".codex" / "config.toml"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return _instance(src, name, Framework.CODEX, Container.repo(tmp_path / "src"))


def test_claude_same_framework_fragment_identity(tmp_path):
    cfg = {"command": "npx", "args": ["-y", "server-github"], "env": {"A": "1"}}
    inst = _claude_source(tmp_path, {"github": cfg})
    dest_container = Container.repo(tmp_path / "dst")
    ws = from_ir(to_ir(inst), Framework.CLAUDE, dest_container)
    dest = dest_container.repo_path / ".mcp.json"
    written = json.loads(ws.files[dest].decode())["mcpServers"]["github"]
    assert hash_json_fragment(written) == hash_json_fragment(cfg)
    assert ws.dest_kind is AssetKind.MCP_SERVER
    assert ws.dest_name == "github"


def test_codex_same_framework_preserves_toml_comment_and_siblings(tmp_path):
    cfg = {"command": "npx", "args": ["server"]}
    inst = _codex_source(tmp_path, {"github": cfg})

    dest_container = Container.repo(tmp_path / "dst")
    dest_config = dest_container.repo_path / ".codex" / "config.toml"
    dest_config.parent.mkdir(parents=True)
    dest_config.write_text(
        '# repo mcp servers\n[mcp_servers.existing]\ncommand = "foo"\n')

    ws = from_ir(to_ir(inst), Framework.CODEX, dest_container)
    text = ws.files[dest_config].decode()
    assert "# repo mcp servers" in text
    assert '[mcp_servers.existing]' in text and 'command = "foo"' in text
    doc = tomllib.loads(text)
    assert hash_json_fragment(doc["mcp_servers"]["github"]) == hash_json_fragment(cfg)


def test_claude_to_codex_to_claude_direct_fields_roundtrip(tmp_path):
    cfg = {"command": "npx", "args": ["-y", "server-github"],
          "env": {"TOKEN": "x"}, "url": "https://example.com/mcp"}
    inst = _claude_source(tmp_path, {"github": cfg})

    codex_dest = Container.repo(tmp_path / "codex-dst")
    ws1 = from_ir(to_ir(inst), Framework.CODEX, codex_dest)
    codex_config = codex_dest.repo_path / ".codex" / "config.toml"

    codex_inst = _instance(codex_config, "github", Framework.CODEX, codex_dest)
    # writer output isn't on disk yet — materialize it for the next read
    codex_config.parent.mkdir(parents=True, exist_ok=True)
    codex_config.write_bytes(ws1.files[codex_config])

    claude_dest = Container.repo(tmp_path / "claude-dst")
    ws2 = from_ir(to_ir(codex_inst), Framework.CLAUDE, claude_dest)
    claude_config = claude_dest.repo_path / ".mcp.json"
    written = json.loads(ws2.files[claude_config].decode())["mcpServers"]["github"]
    assert written == cfg
    assert not any(n.level == "dropped" for n in ws1.report.notes)
    assert not any(n.level == "dropped" for n in ws2.report.notes)


def test_approval_knobs_produce_lossy5_dropped_notes(tmp_path):
    cfg = {"command": "npx", "autoApprove": ["tool1"], "oauth": {"client_id": "x"}}
    inst = _claude_source(tmp_path, {"github": cfg})
    dest_container = Container.repo(tmp_path / "dst")
    ws = from_ir(to_ir(inst), Framework.CODEX, dest_container)
    dropped = [n for n in ws.report.notes if n.issue == "LOSSY-5"]
    assert len(dropped) == 2
    assert all(n.level == "dropped" for n in dropped)
    dest_config = dest_container.repo_path / ".codex" / "config.toml"
    doc = tomllib.loads(ws.files[dest_config].decode())
    written = doc["mcp_servers"]["github"]
    assert "autoApprove" not in written and "oauth" not in written


def test_field_renames_transformed_notes(tmp_path):
    cfg = {"command": "npx", "headers": {"X-Api-Key": "abc"},
          "disabledTools": ["dangerous"], "disabled": True}
    inst = _claude_source(tmp_path, {"github": cfg})
    dest_container = Container.repo(tmp_path / "dst")
    ws = from_ir(to_ir(inst), Framework.CODEX, dest_container)
    dest_config = dest_container.repo_path / ".codex" / "config.toml"
    doc = tomllib.loads(ws.files[dest_config].decode())
    written = doc["mcp_servers"]["github"]
    assert written["http_headers"] == {"X-Api-Key": "abc"}
    assert written["disabled_tools"] == ["dangerous"]
    assert written["enabled"] is False
    transformed = [n for n in ws.report.notes if n.level == "transformed"]
    assert len(transformed) == 3


def test_codex_reverse_field_mapping_to_claude(tmp_path):
    src = tmp_path / "src" / ".codex" / "config.toml"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(
        '[mcp_servers.github]\n'
        'command = "npx"\n'
        'http_headers = { "X-Api-Key" = "abc" }\n'
        'disabled_tools = ["dangerous"]\n'
        'enabled = false\n'
        'startup_timeout_sec = 10\n')
    inst = _instance(src, "github", Framework.CODEX, Container.repo(tmp_path / "src"))
    dest_container = Container.repo(tmp_path / "dst")

    ws = from_ir(to_ir(inst), Framework.CLAUDE, dest_container)

    dest_config = dest_container.repo_path / ".mcp.json"
    written = json.loads(ws.files[dest_config].decode())["mcpServers"]["github"]
    assert written["headers"] == {"X-Api-Key": "abc"}
    assert written["disabledTools"] == ["dangerous"]
    assert written["disabled"] is True
    assert "startup_timeout_sec" not in written
    dropped = [n for n in ws.report.notes if n.issue == "LOSSY-5"]
    assert len(dropped) == 1
    assert "startup_timeout_sec" in dropped[0].detail


def test_replaces_existing_server_gets_transformed_note(tmp_path):
    cfg = {"command": "npx"}
    inst = _claude_source(tmp_path, {"github": cfg})
    dest_container = Container.repo(tmp_path / "dst")
    dest_config = dest_container.repo_path / ".mcp.json"
    dest_config.parent.mkdir(parents=True)
    dest_config.write_text(json.dumps(
        {"mcpServers": {"github": {"command": "old"}, "other": {"command": "kept"}}}))

    ws = from_ir(to_ir(inst), Framework.CLAUDE, dest_container)
    assert any("replaces existing server 'github'" in n.detail
              for n in ws.report.notes if n.level == "transformed")
    written = json.loads(ws.files[dest_config].decode())
    assert written["mcpServers"]["github"]["command"] == "npx"
    assert written["mcpServers"]["other"]["command"] == "kept"


def test_missing_fragment_raises_translation_error(tmp_path):
    src = tmp_path / "src" / ".mcp.json"
    src.parent.mkdir(parents=True)
    src.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}}))
    inst = _instance(src, "github", Framework.CLAUDE, Container.repo(tmp_path / "src"))
    with pytest.raises(TranslationError):
        to_ir(inst)


def test_kiro_shared_reader_and_cross_to_codex(tmp_path):
    cfg = {"command": "uvx", "args": ["some-server"]}
    src = tmp_path / "src" / ".kiro" / "settings" / "mcp.json"
    src.parent.mkdir(parents=True)
    src.write_text(json.dumps({"mcpServers": {"tools": cfg}}))
    inst = _instance(src, "tools", Framework.KIRO_IDE, Container.repo(tmp_path / "src"))
    dest_container = Container.repo(tmp_path / "dst")
    ws = from_ir(to_ir(inst), Framework.CODEX, dest_container)
    dest_config = dest_container.repo_path / ".codex" / "config.toml"
    doc = tomllib.loads(ws.files[dest_config].decode())
    assert doc["mcp_servers"]["tools"] == cfg


def test_kiro_ide_to_kiro_cli_is_verbatim_same_shared_file(tmp_path):
    # KIRO_IDE and KIRO_CLI read/write the identical .kiro/settings/mcp.json
    # — a source tagged one flavor is verbatim-identical translating to the
    # other flavor, not just the exact one _source_framework recorded.
    cfg = {"command": "uvx", "args": ["some-server"], "disabled": True}
    src = tmp_path / "src" / ".kiro" / "settings" / "mcp.json"
    src.parent.mkdir(parents=True)
    src.write_text(json.dumps({"mcpServers": {"tools": cfg}}))
    inst = _instance(src, "tools", Framework.KIRO_IDE, Container.repo(tmp_path / "src"))
    dest_container = Container.repo(tmp_path / "dst")
    ws = from_ir(to_ir(inst), Framework.KIRO_CLI, dest_container)
    assert any("verbatim, same framework" in n.detail for n in ws.report.notes)
    dest_config = dest_container.repo_path / ".kiro" / "settings" / "mcp.json"
    written = json.loads(ws.files[dest_config].decode())["mcpServers"]["tools"]
    assert hash_json_fragment(written) == hash_json_fragment(cfg)
