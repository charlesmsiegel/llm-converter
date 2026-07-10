import json

from assetdeck.core.adapters.kiro_cli import KiroCliAdapter
from assetdeck.core.model import AssetKind, Container, Framework


def test_discovers_json_agents_and_embedded_hooks(tmp_path):
    agents = tmp_path / ".kiro" / "agents"
    agents.mkdir(parents=True)
    (agents / "deploy.json").write_text(json.dumps({
        "name": "deploy", "description": "deploys",
        "prompt": "You deploy things.",
        "hooks": {
            "preToolUse": [{"command": "check.sh", "matcher": "@git"}],
            "agentSpawn": {"command": "hello.sh"},
        },
    }))
    (agents / "ide-agent.md").write_text("---\nname: ide\n---\nIgnore me.\n")
    result = KiroCliAdapter().discover(Container.repo(tmp_path))
    (agent,) = [i for i in result.instances if i.kind is AssetKind.AGENT]
    assert agent.name == "deploy"
    assert agent.frameworks == frozenset({Framework.KIRO_CLI})
    hook_names = sorted(i.name for i in result.instances if i.kind is AssetKind.HOOK)
    assert hook_names == ["deploy.json:agentSpawn[0]", "deploy.json:preToolUse[0]"]


def test_discovers_prompts_as_commands(tmp_path):
    prompts = tmp_path / ".kiro" / "prompts"
    prompts.mkdir(parents=True)
    (prompts / "standup.md").write_text("Summarize my day.\n")
    result = KiroCliAdapter().discover(Container.repo(tmp_path))
    (cmd,) = [i for i in result.instances if i.kind is AssetKind.COMMAND]
    assert cmd.name == "standup"


def test_malformed_agent_json_is_a_notice(tmp_path):
    agents = tmp_path / ".kiro" / "agents"
    agents.mkdir(parents=True)
    (agents / "bad.json").write_text("{broken")
    result = KiroCliAdapter().discover(Container.repo(tmp_path))
    assert result.instances == []
    assert any("bad.json" in n for n in result.notices)


def test_bad_sibling_agent_does_not_sink_good_agent(tmp_path):
    agents = tmp_path / ".kiro" / "agents"
    agents.mkdir(parents=True)
    (agents / "aa-bad.json").write_text("{broken")
    (agents / "zz-good.json").write_text(json.dumps(
        {"name": "zz-good", "description": "good", "prompt": "You are good."}))
    result = KiroCliAdapter().discover(Container.repo(tmp_path))
    (agent,) = [i for i in result.instances if i.kind is AssetKind.AGENT]
    assert agent.name == "zz-good"
    assert any("aa-bad" in n for n in result.notices)


def test_global_scope(tmp_path):
    home = tmp_path / "home"
    prompts = home / ".kiro" / "prompts"
    prompts.mkdir(parents=True)
    (prompts / "g.md").write_text("global prompt\n")
    result = KiroCliAdapter(home=home).discover(Container.global_scope())
    assert [(i.kind, i.name) for i in result.instances] == [(AssetKind.COMMAND, "g")]
