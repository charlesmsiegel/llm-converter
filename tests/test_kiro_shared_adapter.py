import json

from assetdeck.core.adapters.kiro_shared import KiroSharedAdapter
from assetdeck.core.model import AssetKind, Container, Framework

BOTH = frozenset({Framework.KIRO_IDE, Framework.KIRO_CLI})


def make_kiro(tmp_path):
    skill = tmp_path / ".kiro" / "skills" / "my-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: my-skill\ndescription: d\n---\nX.\n")
    steering = tmp_path / ".kiro" / "steering"
    steering.mkdir(parents=True)
    (steering / "product.md").write_text("---\ninclusion: always\n---\nProduct notes.\n")
    settings = tmp_path / ".kiro" / "settings"
    settings.mkdir(parents=True)
    (settings / "mcp.json").write_text(json.dumps(
        {"mcpServers": {"github": {"command": "npx", "args": ["server-github"]}}}))
    return tmp_path


def test_shared_kinds_tagged_with_both_frameworks(tmp_path):
    make_kiro(tmp_path)
    result = KiroSharedAdapter().discover(Container.repo(tmp_path))
    kinds = {(i.kind, i.name): i for i in result.instances}
    assert set(kinds) == {
        (AssetKind.SKILL, "my-skill"),
        (AssetKind.CONTEXT, "steering/product.md"),
        (AssetKind.MCP_SERVER, "github"),
    }
    assert all(i.frameworks == BOTH for i in result.instances)


def test_global_scope_uses_home(tmp_path):
    home = tmp_path / "home"
    make_kiro(home / "fake")  # build the tree, then move .kiro under home
    (home / "fake" / ".kiro").rename(home / ".kiro")
    result = KiroSharedAdapter(home=home).discover(Container.global_scope())
    assert (AssetKind.SKILL, "my-skill") in {(i.kind, i.name) for i in result.instances}


def test_skill_without_skill_md_is_a_notice(tmp_path):
    bad = tmp_path / ".kiro" / "skills" / "broken"
    bad.mkdir(parents=True)
    result = KiroSharedAdapter().discover(Container.repo(tmp_path))
    assert result.instances == []
    assert any("broken" in n for n in result.notices)


def test_malformed_mcp_json_is_a_notice(tmp_path):
    settings = tmp_path / ".kiro" / "settings"
    settings.mkdir(parents=True)
    (settings / "mcp.json").write_text("{nope")
    result = KiroSharedAdapter().discover(Container.repo(tmp_path))
    assert result.instances == []
    assert any("mcp.json" in n for n in result.notices)


def test_empty_repo_is_silent(tmp_path):
    result = KiroSharedAdapter().discover(Container.repo(tmp_path))
    assert result.instances == [] and result.notices == []


def test_bad_sibling_skill_does_not_sink_good_skill(tmp_path):
    skills = tmp_path / ".kiro" / "skills"
    bad = skills / "aa-bad"
    bad.mkdir(parents=True)
    good = skills / "zz-good"
    good.mkdir(parents=True)
    (good / "SKILL.md").write_text("---\nname: zz-good\ndescription: d\n---\nX.\n")
    result = KiroSharedAdapter().discover(Container.repo(tmp_path))
    (skill,) = [i for i in result.instances if i.kind is AssetKind.SKILL]
    assert skill.name == "zz-good"
    assert any("aa-bad" in n for n in result.notices)
