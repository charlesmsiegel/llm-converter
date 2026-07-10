import json

from assetdeck.core.adapters.claude import ClaudeAdapter
from assetdeck.core.hashing import hash_json_fragment
from assetdeck.core.model import AssetKind, Container


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj))


def test_discovers_hooks_from_both_settings_files(tmp_path):
    entry = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo hi"}]}
    write_json(tmp_path / ".claude" / "settings.json", {"hooks": {"PreToolUse": [entry]}})
    write_json(tmp_path / ".claude" / "settings.local.json",
               {"hooks": {"Stop": [entry, entry]}})
    result = ClaudeAdapter().discover(Container.repo(tmp_path))
    hooks = [i for i in result.instances if i.kind is AssetKind.HOOK]
    names = {h.name for h in hooks}
    assert names == {
        "settings.json:PreToolUse[0]",
        "settings.local.json:Stop[0]",
        "settings.local.json:Stop[1]",
    }
    assert all(h.content_hash == hash_json_fragment(entry) for h in hooks)


def test_discovers_repo_mcp_servers(tmp_path):
    cfg = {"command": "npx", "args": ["-y", "server-github"]}
    write_json(tmp_path / ".mcp.json", {"mcpServers": {"github": cfg}})
    result = ClaudeAdapter().discover(Container.repo(tmp_path))
    (mcp,) = [i for i in result.instances if i.kind is AssetKind.MCP_SERVER]
    assert mcp.name == "github"
    assert mcp.path == tmp_path.resolve() / ".mcp.json"
    assert mcp.content_hash == hash_json_fragment(cfg)


def test_discovers_global_mcp_from_claude_json(tmp_path):
    home = tmp_path / "home"
    cfg = {"command": "uvx", "args": ["some-server"]}
    write_json(home / ".claude.json", {"mcpServers": {"tools": cfg}})
    result = ClaudeAdapter(home=home).discover(Container.global_scope())
    (mcp,) = [i for i in result.instances if i.kind is AssetKind.MCP_SERVER]
    assert mcp.name == "tools"


def test_malformed_settings_json_is_a_notice(tmp_path):
    p = tmp_path / ".claude" / "settings.json"
    p.parent.mkdir(parents=True)
    p.write_text("{not json")
    result = ClaudeAdapter().discover(Container.repo(tmp_path))
    assert result.instances == []
    assert any("settings.json" in n for n in result.notices)


def test_settings_without_hooks_key_is_fine(tmp_path):
    write_json(tmp_path / ".claude" / "settings.json", {"permissions": {}})
    result = ClaudeAdapter().discover(Container.repo(tmp_path))
    assert result.instances == []
    assert result.notices == []


def test_locked_settings_file_is_a_notice(tmp_path, monkeypatch):
    p = tmp_path / ".claude" / "settings.json"
    p.parent.mkdir(parents=True)
    p.write_text('{"hooks": {}}')

    import pathlib

    real_read_text = pathlib.Path.read_text

    def deny(self, *args, **kwargs):
        if self == p:
            raise PermissionError(13, "denied", str(self))
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_text", deny)
    result = ClaudeAdapter().discover(Container.repo(tmp_path))
    assert result.instances == []
    assert any("settings.json" in n for n in result.notices)
