import json

from assetdeck.core.model import AssetKind, Container, Framework
from assetdeck.core.scanner import ADAPTERS, scan


def test_all_five_adapters_registered():
    names = [a.__name__ for a in ADAPTERS]
    assert names == ["ClaudeAdapter", "KiroSharedAdapter", "KiroIdeAdapter",
                     "KiroCliAdapter", "CodexAdapter"]


def test_polyglot_repo_inventories_every_framework(tmp_path):
    root = tmp_path / "github"
    repo = root / "poly"
    # claude
    cs = repo / ".claude" / "skills" / "c-skill"
    cs.mkdir(parents=True)
    (cs / "SKILL.md").write_text("---\nname: c-skill\ndescription: d\n---\nC.\n")
    # kiro shared skill
    ks = repo / ".kiro" / "skills" / "k-skill"
    ks.mkdir(parents=True)
    (ks / "SKILL.md").write_text("---\nname: k-skill\ndescription: d\n---\nK.\n")
    # kiro cli agent
    ka = repo / ".kiro" / "agents"
    ka.mkdir(parents=True)
    (ka / "cli.json").write_text(json.dumps({"name": "cli"}))
    # codex
    (repo / "AGENTS.md").write_text("# poly\n")
    result = scan([root], home=tmp_path / "home")
    by_name = {i.name: i for i in result.instances}
    assert by_name["c-skill"].frameworks == frozenset({Framework.CLAUDE})
    assert by_name["k-skill"].frameworks == frozenset(
        {Framework.KIRO_IDE, Framework.KIRO_CLI})
    assert by_name["cli"].frameworks == frozenset({Framework.KIRO_CLI})
    assert by_name["AGENTS.md"].frameworks == frozenset(
        {Framework.CODEX, Framework.KIRO_CLI})


def test_kiro_only_repo_is_discovered(tmp_path):
    root = tmp_path / "github"
    ks = root / "kiro-repo" / ".kiro" / "skills" / "solo"
    ks.mkdir(parents=True)
    (ks / "SKILL.md").write_text("---\nname: solo\ndescription: d\n---\nS.\n")
    result = scan([root], home=tmp_path / "home")
    assert {i.name for i in result.instances if i.kind is AssetKind.SKILL} == {"solo"}


def test_shared_kiro_skill_is_one_instance_not_two(tmp_path):
    root = tmp_path / "github"
    ks = root / "r" / ".kiro" / "skills" / "once"
    ks.mkdir(parents=True)
    (ks / "SKILL.md").write_text("---\nname: once\ndescription: d\n---\nO.\n")
    result = scan([root], home=tmp_path / "home")
    assert len([i for i in result.instances if i.name == "once"]) == 1
