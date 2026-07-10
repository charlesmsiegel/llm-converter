from assetdeck.core.adapters.codex import CodexAdapter
from assetdeck.core.model import AssetKind, Container, Framework


def make_skill(base, name):
    d = base / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: d\n---\nX.\n")


def test_repo_skills_and_context(tmp_path):
    make_skill(tmp_path / ".agents" / "skills", "repo-skill")
    (tmp_path / "AGENTS.md").write_text("# instructions\n")
    (tmp_path / "AGENTS.override.md").write_text("# override\n")
    result = CodexAdapter().discover(Container.repo(tmp_path))
    got = {(i.kind, i.name) for i in result.instances}
    assert got == {
        (AssetKind.SKILL, "repo-skill"),
        (AssetKind.CONTEXT, "AGENTS.md"),
        (AssetKind.CONTEXT, "AGENTS.override.md"),
    }
    by_name = {i.name: i for i in result.instances}
    # repo AGENTS.md is shared with Kiro CLI (one instance, both tags);
    # everything else codex owns alone
    assert by_name["AGENTS.md"].frameworks == frozenset(
        {Framework.CODEX, Framework.KIRO_CLI})
    assert by_name["AGENTS.override.md"].frameworks == frozenset(
        {Framework.CODEX})
    assert by_name["repo-skill"].frameworks == frozenset({Framework.CODEX})


def test_repo_scope_has_no_commands(tmp_path):
    result = CodexAdapter().discover(Container.repo(tmp_path))
    assert [i for i in result.instances if i.kind is AssetKind.COMMAND] == []


def test_global_skills_agents_dir_wins_over_legacy(tmp_path):
    home = tmp_path / "home"
    make_skill(home / ".agents" / "skills", "dup-skill")
    make_skill(home / ".codex" / "skills", "dup-skill")
    make_skill(home / ".codex" / "skills", "legacy-only")
    result = CodexAdapter(home=home).discover(Container.global_scope())
    skills = {i.name: i for i in result.instances if i.kind is AssetKind.SKILL}
    assert set(skills) == {"dup-skill", "legacy-only"}
    assert ".agents" in str(skills["dup-skill"].path)
    assert any("dup-skill" in n and "legacy" in n.lower() for n in result.notices)


def test_bad_sibling_skill_does_not_sink_good_skill(tmp_path):
    skills_dir = tmp_path / ".agents" / "skills"
    bad = skills_dir / "aa-bad"
    bad.mkdir(parents=True)
    make_skill(skills_dir, "zz-good")
    result = CodexAdapter().discover(Container.repo(tmp_path))
    (skill,) = [i for i in result.instances if i.kind is AssetKind.SKILL]
    assert skill.name == "zz-good"
    assert any("aa-bad" in n for n in result.notices)


def test_global_prompts_and_context(tmp_path):
    home = tmp_path / "home"
    prompts = home / ".codex" / "prompts"
    prompts.mkdir(parents=True)
    (prompts / "review.md").write_text("---\ndescription: review\n---\nReview $1.\n")
    (home / ".codex" / "AGENTS.md").write_text("global instructions\n")
    result = CodexAdapter(home=home).discover(Container.global_scope())
    got = {(i.kind, i.name) for i in result.instances}
    assert (AssetKind.COMMAND, "review") in got
    assert (AssetKind.CONTEXT, "AGENTS.md") in got


def test_global_agents_md_stays_codex_only(tmp_path):
    home = tmp_path / "home"
    (home / ".codex").mkdir(parents=True)
    (home / ".codex" / "AGENTS.md").write_text("global instructions\n")
    result = CodexAdapter(home=home).discover(Container.global_scope())
    (inst,) = [i for i in result.instances if i.kind is AssetKind.CONTEXT]
    # Kiro CLI reads repo AGENTS.md, not ~/.codex/AGENTS.md
    assert inst.frameworks == frozenset({Framework.CODEX})
