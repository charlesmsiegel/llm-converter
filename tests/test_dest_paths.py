from pathlib import Path

from assetdeck.core.adapters.claude import ClaudeAdapter
from assetdeck.core.adapters.codex import CodexAdapter
from assetdeck.core.adapters.kiro_cli import KiroCliAdapter
from assetdeck.core.adapters.kiro_ide import KiroIdeAdapter
from assetdeck.core.adapters.kiro_shared import KiroSharedAdapter
from assetdeck.core.model import AssetKind, Container


def test_claude_dest_paths(tmp_path):
    a = ClaudeAdapter(home=tmp_path / "home")
    repo = Container.repo(tmp_path / "r")
    base = (tmp_path / "r").resolve() / ".claude"
    assert a.dest_path(AssetKind.SKILL, "s", repo) == base / "skills" / "s"
    assert a.dest_path(AssetKind.AGENT, "sub/agent", repo) == base / "agents" / "sub" / "agent.md"
    assert a.dest_path(AssetKind.COMMAND, "c", repo) == base / "commands" / "c.md"
    assert a.dest_path(AssetKind.CONTEXT, "CLAUDE.md", repo) == (tmp_path / "r").resolve() / "CLAUDE.md"
    assert a.dest_path(AssetKind.HOOK, "x", repo) is None
    assert a.dest_path(AssetKind.MCP_SERVER, "x", repo) is None
    g = Container.global_scope()
    assert a.dest_path(AssetKind.CONTEXT, "CLAUDE.md", g) == tmp_path / "home" / ".claude" / "CLAUDE.md"


def test_claude_dotted_names_append_not_replace(tmp_path):
    a = ClaudeAdapter(home=tmp_path / "home")
    repo = Container.repo(tmp_path / "r")
    base = (tmp_path / "r").resolve() / ".claude"
    assert a.dest_path(AssetKind.AGENT, "v1.2", repo) == base / "agents" / "v1.2.md"
    assert a.dest_path(AssetKind.COMMAND, "sub/foo.bar", repo) == \
        base / "commands" / "sub" / "foo.bar.md"


def test_kiro_dest_paths(tmp_path):
    repo = Container.repo(tmp_path / "r")
    base = (tmp_path / "r").resolve() / ".kiro"
    shared = KiroSharedAdapter()
    assert shared.dest_path(AssetKind.SKILL, "s", repo) == base / "skills" / "s"
    assert shared.dest_path(AssetKind.CONTEXT, "steering/tech.md", repo) == base / "steering" / "tech.md"
    assert shared.dest_path(AssetKind.CONTEXT, "CLAUDE.md", repo) is None
    assert shared.dest_path(AssetKind.MCP_SERVER, "x", repo) is None
    assert KiroIdeAdapter().dest_path(AssetKind.AGENT, "a", repo) == base / "agents" / "a.md"
    assert KiroCliAdapter().dest_path(AssetKind.AGENT, "a", repo) == base / "agents" / "a.json"
    assert KiroCliAdapter().dest_path(AssetKind.COMMAND, "p", repo) == base / "prompts" / "p.md"


def test_codex_dest_paths(tmp_path):
    a = CodexAdapter(home=tmp_path / "home")
    repo = Container.repo(tmp_path / "r")
    rroot = (tmp_path / "r").resolve()
    g = Container.global_scope()
    assert a.dest_path(AssetKind.SKILL, "s", repo) == rroot / ".agents" / "skills" / "s"
    assert a.dest_path(AssetKind.SKILL, "s", g) == tmp_path / "home" / ".agents" / "skills" / "s"
    assert a.dest_path(AssetKind.AGENT, "x", repo) == rroot / ".codex" / "agents" / "x.toml"
    assert a.dest_path(AssetKind.COMMAND, "p", repo) is None
    assert a.dest_path(AssetKind.COMMAND, "p", g) == tmp_path / "home" / ".codex" / "prompts" / "p.md"
    assert a.dest_path(AssetKind.CONTEXT, "AGENTS.md", repo) == rroot / "AGENTS.md"
    assert a.dest_path(AssetKind.CONTEXT, "nope.md", repo) is None
