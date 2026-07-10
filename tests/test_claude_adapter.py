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


def test_discovery_order_is_posix_string_order(tmp_path):
    commands = tmp_path / ".claude" / "commands"
    commands.mkdir(parents=True)
    (commands / "a-cmd.md").write_text("a\n")
    (commands / "B-cmd.md").write_text("b\n")
    result = ClaudeAdapter().discover(Container.repo(tmp_path))
    names = [i.name for i in result.instances if i.kind is AssetKind.COMMAND]
    assert names == ["B-cmd.md"[:-3], "a-cmd.md"[:-3]]  # POSIX string order: B < a


def test_one_unhashable_skill_does_not_sink_the_rest(tmp_path, monkeypatch):
    skills = tmp_path / ".claude" / "skills"
    for name in ("aa-skill", "zz-skill"):
        d = skills / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: d\n---\nX.\n")

    from assetdeck.core.adapters import claude as claude_mod

    real_hash_dir = claude_mod.hash_dir

    def deny(path):
        if path.name == "aa-skill":
            raise PermissionError(13, "denied", str(path))
        return real_hash_dir(path)

    monkeypatch.setattr(claude_mod, "hash_dir", deny)
    result = ClaudeAdapter().discover(Container.repo(tmp_path))
    names = [i.name for i in result.instances if i.kind is AssetKind.SKILL]
    assert names == ["zz-skill"]
    assert any("aa-skill" in n for n in result.notices)


def test_unreadable_skills_dir_is_a_notice(tmp_path, monkeypatch):
    skills = tmp_path / ".claude" / "skills"
    skills.mkdir(parents=True)
    (skills / "some-skill").mkdir()
    (skills / "some-skill" / "SKILL.md").write_text("---\nname: some-skill\ndescription: d\n---\nX.\n")

    import pathlib

    real_iterdir = pathlib.Path.iterdir

    def deny(self):
        if self == skills:
            raise PermissionError(13, "denied", str(self))
        return real_iterdir(self)

    monkeypatch.setattr(pathlib.Path, "iterdir", deny)
    result = ClaudeAdapter().discover(Container.repo(tmp_path))
    assert [i for i in result.instances if i.kind is AssetKind.SKILL] == []
    assert any("skills" in n and "unreadable" in n for n in result.notices)
