import json

from assetdeck.core.adapters.kiro_ide import KiroIdeAdapter
from assetdeck.core.model import AssetKind, Container, Framework


def test_discovers_md_agents_only(tmp_path):
    agents = tmp_path / ".kiro" / "agents"
    agents.mkdir(parents=True)
    (agents / "reviewer.md").write_text("---\nname: reviewer\ndescription: r\n---\nReview.\n")
    (agents / "cli-agent.json").write_text('{"name": "cli-agent"}')
    result = KiroIdeAdapter().discover(Container.repo(tmp_path))
    (agent,) = [i for i in result.instances if i.kind is AssetKind.AGENT]
    assert agent.name == "reviewer"
    assert agent.frameworks == frozenset({Framework.KIRO_IDE})


def test_discovers_legacy_kiro_hook_files(tmp_path):
    hooks = tmp_path / ".kiro" / "hooks"
    hooks.mkdir(parents=True)
    (hooks / "on-save.kiro.hook").write_text(json.dumps(
        {"enabled": True, "name": "on-save",
         "when": {"type": "fileEdited", "patterns": ["**/*.py"]},
         "then": {"type": "askAgent", "prompt": "lint it"}}))
    result = KiroIdeAdapter().discover(Container.repo(tmp_path))
    (hook,) = [i for i in result.instances if i.kind is AssetKind.HOOK]
    assert hook.name == "on-save"


def test_discovers_aggregated_hook_files(tmp_path):
    hooks = tmp_path / ".kiro" / "hooks"
    hooks.mkdir(parents=True)
    (hooks / "quality.json").write_text(json.dumps({"version": "v1", "hooks": [
        {"name": "fmt", "trigger": "PostFileSave",
         "action": {"type": "command", "command": "ruff format"}},
        {"trigger": "Stop", "action": {"type": "agent", "prompt": "summarize"}},
    ]}))
    result = KiroIdeAdapter().discover(Container.repo(tmp_path))
    names = sorted(i.name for i in result.instances if i.kind is AssetKind.HOOK)
    assert names == ["quality.json:1", "quality.json:fmt"]


def test_malformed_hook_file_is_a_notice(tmp_path):
    hooks = tmp_path / ".kiro" / "hooks"
    hooks.mkdir(parents=True)
    (hooks / "bad.kiro.hook").write_text("{broken")
    result = KiroIdeAdapter().discover(Container.repo(tmp_path))
    assert result.instances == []
    assert any("bad.kiro.hook" in n for n in result.notices)


def test_non_string_hook_name_falls_back_to_index(tmp_path):
    hooks = tmp_path / ".kiro" / "hooks"
    hooks.mkdir(parents=True)
    (hooks / "odd.json").write_text(json.dumps(
        {"version": "v1", "hooks": [{"name": 3, "trigger": "Stop",
                                     "action": {"type": "command", "command": "x"}}]}))
    result = KiroIdeAdapter().discover(Container.repo(tmp_path))
    (hook,) = [i for i in result.instances if i.kind is AssetKind.HOOK]
    assert hook.name == "odd.json:0"


def test_bad_sibling_hook_does_not_sink_good_hook(tmp_path):
    hooks = tmp_path / ".kiro" / "hooks"
    hooks.mkdir(parents=True)
    (hooks / "aa-bad.kiro.hook").write_text("{broken")
    (hooks / "zz-good.kiro.hook").write_text(json.dumps(
        {"enabled": True, "name": "zz-good",
         "when": {"type": "fileEdited", "patterns": ["**/*.py"]},
         "then": {"type": "askAgent", "prompt": "lint it"}}))
    result = KiroIdeAdapter().discover(Container.repo(tmp_path))
    (hook,) = [i for i in result.instances if i.kind is AssetKind.HOOK]
    assert hook.name == "zz-good"
    assert any("aa-bad" in n for n in result.notices)
