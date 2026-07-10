import json
import tomllib

import pytest

from assetdeck.core.frontmatter import parse_frontmatter
from assetdeck.core.ir import TranslationError
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.translate import from_ir, to_ir

MD = "---\nname: reviewer\ndescription: reviews code\nmodel: sonnet\ntools: [Read, Grep]\n---\nYou review code.\n"


def agent_instance(tmp_path, relpath, text, fw, name="reviewer"):
    p = tmp_path / "src" / relpath
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return AssetInstance(
        kind=AssetKind.AGENT, name=name,
        container=Container.repo(tmp_path / "src"),
        frameworks=frozenset({fw}), path=p.resolve(), content_hash="h")


def test_claude_to_codex_toml(tmp_path):
    inst = agent_instance(tmp_path, ".claude/agents/reviewer.md", MD, Framework.CLAUDE)
    ws = from_ir(to_ir(inst), Framework.CODEX, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".codex" / "agents" / "reviewer.toml"
    doc = tomllib.loads(ws.files[dest].decode())
    assert doc["name"] == "reviewer"
    assert doc["developer_instructions"] == "You review code.\n"
    assert doc["model"] == "sonnet"
    assert any(n.issue == "LOSSY-4" for n in ws.report.notes)  # tools dropped


def test_claude_to_kiro_ide_md(tmp_path):
    inst = agent_instance(tmp_path, ".claude/agents/reviewer.md", MD, Framework.CLAUDE)
    ws = from_ir(to_ir(inst), Framework.KIRO_IDE, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".kiro" / "agents" / "reviewer.md"
    meta, body = parse_frontmatter(ws.files[dest].decode())
    assert meta["name"] == "reviewer" and meta["model"] == "sonnet"
    assert "tools" not in meta
    assert body == "You review code.\n"


def test_kiro_cli_json_to_claude(tmp_path):
    src = json.dumps({"name": "deploy", "description": "deploys",
                      "prompt": "You deploy.", "toolAliases": {"x": "y"}})
    inst = agent_instance(tmp_path, ".kiro/agents/deploy.json", src,
                          Framework.KIRO_CLI, name="deploy")
    ws = from_ir(to_ir(inst), Framework.CLAUDE, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".claude" / "agents" / "deploy.md"
    meta, body = parse_frontmatter(ws.files[dest].decode())
    assert meta == {"name": "deploy", "description": "deploys"}
    assert body == "You deploy.\n" or body == "You deploy."
    assert any(n.issue == "LOSSY-9" for n in ws.report.notes)  # toolAliases


def test_file_uri_prompt_refused(tmp_path):
    src = json.dumps({"name": "x", "prompt": "file://prompts/x.md"})
    inst = agent_instance(tmp_path, ".kiro/agents/x.json", src,
                          Framework.KIRO_CLI, name="x")
    with pytest.raises(TranslationError, match="file://"):
        to_ir(inst)


def test_codex_toml_to_kiro_cli_json(tmp_path):
    src = 'name = "researcher"\ndeveloper_instructions = "You research."\nmodel_reasoning_effort = "high"\n'
    inst = agent_instance(tmp_path, ".codex/agents/researcher.toml", src,
                          Framework.CODEX, name="researcher")
    ws = from_ir(to_ir(inst), Framework.KIRO_CLI, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".kiro" / "agents" / "researcher.json"
    data = json.loads(ws.files[dest].decode())
    assert data["prompt"] == "You research."
    assert any(n.issue == "LOSSY-9" for n in ws.report.notes)


def test_same_framework_verbatim(tmp_path):
    inst = agent_instance(tmp_path, ".claude/agents/reviewer.md", MD, Framework.CLAUDE)
    ws = from_ir(to_ir(inst), Framework.CLAUDE, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".claude" / "agents" / "reviewer.md"
    assert ws.files[dest].decode() == MD


def test_kiro_cli_json_same_framework_verbatim(tmp_path):
    src = json.dumps({"name": "deploy", "description": "deploys",
                      "prompt": "You deploy.", "toolAliases": {"x": "y"}})
    inst = agent_instance(tmp_path, ".kiro/agents/deploy.json", src,
                          Framework.KIRO_CLI, name="deploy")
    ws = from_ir(to_ir(inst), Framework.KIRO_CLI, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".kiro" / "agents" / "deploy.json"
    assert ws.files[dest].decode() == src


def test_codex_toml_same_framework_verbatim(tmp_path):
    src = ('name = "researcher"\ndeveloper_instructions = "You research."\n'
          'model_reasoning_effort = "high"\n')
    inst = agent_instance(tmp_path, ".codex/agents/researcher.toml", src,
                          Framework.CODEX, name="researcher")
    ws = from_ir(to_ir(inst), Framework.CODEX, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".codex" / "agents" / "researcher.toml"
    assert ws.files[dest].decode() == src
