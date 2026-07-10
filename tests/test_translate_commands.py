import pytest

from assetdeck.core.frontmatter import parse_frontmatter
from assetdeck.core.ir import TranslationError
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.translate import from_ir, to_ir


def cmd_instance(tmp_path, text="---\ndescription: fixes issues\n---\nFix $ARGUMENTS.\n"):
    p = tmp_path / "src" / ".claude" / "commands" / "fix-issue.md"
    p.parent.mkdir(parents=True)
    p.write_text(text, encoding="utf-8")
    return AssetInstance(
        kind=AssetKind.COMMAND, name="fix-issue",
        container=Container.repo(tmp_path / "src"),
        frameworks=frozenset({Framework.CLAUDE}), path=p.resolve(),
        content_hash="h")


def test_claude_to_kiro_cli_prompt(tmp_path):
    inst = cmd_instance(tmp_path)
    ws = from_ir(to_ir(inst), Framework.KIRO_CLI, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".kiro" / "prompts" / "fix-issue.md"
    meta, body = parse_frontmatter(ws.files[dest].decode())
    assert meta["description"] == "fixes issues"
    assert "$ARGUMENTS" in body


def test_claude_to_codex_wraps_as_skill(tmp_path):
    inst = cmd_instance(tmp_path)
    ws = from_ir(to_ir(inst), Framework.CODEX, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".agents" / "skills" / "fix-issue" / "SKILL.md"
    meta, body = parse_frontmatter(ws.files[dest].decode())
    assert meta["name"] == "fix-issue"
    assert meta["description"] == "fixes issues"
    assert "Fix $ARGUMENTS." in body
    assert any(n.level == "kind-change" for n in ws.report.notes)
    assert any(n.issue == "LOSSY-6" for n in ws.report.notes)


def test_command_to_kiro_ide_refused(tmp_path):
    inst = cmd_instance(tmp_path)
    with pytest.raises(TranslationError, match="LOSSY-7"):
        from_ir(to_ir(inst), Framework.KIRO_IDE, Container.repo(tmp_path / "dst"))


def test_same_framework_verbatim(tmp_path):
    text = "---\ndescription: d\nargument-hint: '[issue]'\n---\nBody $1.\n"
    inst = cmd_instance(tmp_path, text)
    ws = from_ir(to_ir(inst), Framework.CLAUDE, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".claude" / "commands" / "fix-issue.md"
    assert ws.files[dest].decode() == text
