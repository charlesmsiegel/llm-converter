import json

from assetdeck.core.adapters.codex import CodexAdapter
from assetdeck.core.hashing import hash_json_fragment
from assetdeck.core.model import AssetKind, Container


def test_discovers_mcp_from_config_toml(tmp_path):
    codex = tmp_path / ".codex"
    codex.mkdir()
    (codex / "config.toml").write_text(
        'model = "gpt-5"\n'
        '[mcp_servers.github]\ncommand = "npx"\nargs = ["server-github"]\n'
        '[mcp_servers.docs]\nurl = "https://example.com/mcp"\n')
    result = CodexAdapter().discover(Container.repo(tmp_path))
    mcp = {i.name: i for i in result.instances if i.kind is AssetKind.MCP_SERVER}
    assert set(mcp) == {"github", "docs"}
    assert mcp["github"].content_hash == hash_json_fragment(
        {"command": "npx", "args": ["server-github"]})


def test_discovers_toml_agents(tmp_path):
    agents = tmp_path / ".codex" / "agents"
    agents.mkdir(parents=True)
    (agents / "researcher.toml").write_text(
        'name = "researcher"\ndescription = "digs"\n'
        'developer_instructions = "You research."\n')
    result = CodexAdapter().discover(Container.repo(tmp_path))
    (agent,) = [i for i in result.instances if i.kind is AssetKind.AGENT]
    assert agent.name == "researcher"


def test_discovers_hooks_json(tmp_path):
    codex = tmp_path / ".codex"
    codex.mkdir()
    (codex / "hooks.json").write_text(json.dumps({
        "PreToolUse": [{"matcher": "shell",
                        "hooks": [{"type": "command", "command": "guard.sh"}]}],
        "Stop": [{"hooks": [{"type": "command", "command": "bye.sh"}]}],
    }))
    result = CodexAdapter().discover(Container.repo(tmp_path))
    names = sorted(i.name for i in result.instances if i.kind is AssetKind.HOOK)
    assert names == ["hooks.json:PreToolUse[0]", "hooks.json:Stop[0]"]


def test_malformed_toml_is_a_notice(tmp_path):
    codex = tmp_path / ".codex"
    codex.mkdir()
    (codex / "config.toml").write_text("[unclosed\n")
    result = CodexAdapter().discover(Container.repo(tmp_path))
    assert [i for i in result.instances if i.kind is AssetKind.MCP_SERVER] == []
    assert any("config.toml" in n for n in result.notices)


def test_global_embedded(tmp_path):
    home = tmp_path / "home"
    codex = home / ".codex"
    agents = codex / "agents"
    agents.mkdir(parents=True)
    (codex / "config.toml").write_text('[mcp_servers.tools]\ncommand = "uvx"\n')
    (agents / "helper.toml").write_text('name = "helper"\n')
    result = CodexAdapter(home=home).discover(Container.global_scope())
    got = {(i.kind, i.name) for i in result.instances}
    assert (AssetKind.MCP_SERVER, "tools") in got
    assert (AssetKind.AGENT, "helper") in got


def test_toml_date_values_do_not_crash_discovery(tmp_path):
    codex = tmp_path / ".codex"
    codex.mkdir()
    (codex / "config.toml").write_text(
        '[mcp_servers.dated]\ncommand = "npx"\ncreated = 2024-01-01\n')
    result = CodexAdapter().discover(Container.repo(tmp_path))
    (mcp,) = [i for i in result.instances if i.kind is AssetKind.MCP_SERVER]
    assert mcp.name == "dated"
