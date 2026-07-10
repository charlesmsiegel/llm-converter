from pathlib import Path

from assetdeck.core.adapters.claude import ClaudeAdapter
from assetdeck.core.model import AssetKind, Container, Framework


def by_kind(result, kind):
    return [i for i in result.instances if i.kind is kind]


def test_discovers_skill(claude_repo):
    result = ClaudeAdapter().discover(Container.repo(claude_repo))
    (skill,) = by_kind(result, AssetKind.SKILL)
    assert skill.name == "my-skill"
    assert skill.frameworks == frozenset({Framework.CLAUDE})
    assert skill.path == claude_repo.resolve() / ".claude" / "skills" / "my-skill"
    assert len(skill.content_hash) == 64


def test_discovers_nested_agent_with_posix_name(claude_repo):
    result = ClaudeAdapter().discover(Container.repo(claude_repo))
    (agent,) = by_kind(result, AssetKind.AGENT)
    assert agent.name == "summarizers/brief"


def test_discovers_command_and_context(claude_repo):
    result = ClaudeAdapter().discover(Container.repo(claude_repo))
    (cmd,) = by_kind(result, AssetKind.COMMAND)
    (ctx,) = by_kind(result, AssetKind.CONTEXT)
    assert cmd.name == "fix-issue"
    assert ctx.name == "CLAUDE.md"
    assert ctx.path == claude_repo.resolve() / "CLAUDE.md"


def test_empty_repo_yields_nothing(tmp_path):
    result = ClaudeAdapter().discover(Container.repo(tmp_path))
    assert result.instances == []
    assert result.notices == []


def test_skill_dir_without_skill_md_is_a_notice(tmp_path):
    bad = tmp_path / ".claude" / "skills" / "broken"
    bad.mkdir(parents=True)
    (bad / "notes.txt").write_text("no SKILL.md here")
    result = ClaudeAdapter().discover(Container.repo(tmp_path))
    assert result.instances == []
    assert any("broken" in n for n in result.notices)


def test_global_discovery_uses_home(tmp_path):
    home = tmp_path / "home"
    skill = home / ".claude" / "skills" / "global-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: global-skill\ndescription: g\n---\nG.\n")
    (home / ".claude" / "CLAUDE.md").write_text("global context\n")
    result = ClaudeAdapter(home=home).discover(Container.global_scope())
    names = {(i.kind, i.name) for i in result.instances}
    assert (AssetKind.SKILL, "global-skill") in names
    assert (AssetKind.CONTEXT, "CLAUDE.md") in names
