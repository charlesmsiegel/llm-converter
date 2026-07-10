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


def kiro_cli_cmd_instance(tmp_path, text="---\ndescription: d\n---\nRun $ARGUMENTS.\n"):
    p = tmp_path / "src" / ".kiro" / "prompts" / "fix-issue.md"
    p.parent.mkdir(parents=True)
    p.write_text(text, encoding="utf-8")
    return AssetInstance(
        kind=AssetKind.COMMAND, name="fix-issue",
        container=Container.repo(tmp_path / "src"),
        frameworks=frozenset({Framework.KIRO_CLI}), path=p.resolve(),
        content_hash="h")


def test_kiro_cli_same_framework_verbatim(tmp_path):
    text = "---\ndescription: d\n---\nRun $ARGUMENTS.\n"
    inst = kiro_cli_cmd_instance(tmp_path, text)
    ws = from_ir(to_ir(inst), Framework.KIRO_CLI, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".kiro" / "prompts" / "fix-issue.md"
    assert ws.files[dest].decode() == text


def codex_cmd_instance(tmp_path, home):
    p = home / ".codex" / "prompts" / "review.md"
    p.parent.mkdir(parents=True)
    p.write_text("---\ndescription: reviews\n---\nReview $1.\n", encoding="utf-8")
    return AssetInstance(
        kind=AssetKind.COMMAND, name="review",
        container=Container.global_scope(),
        frameworks=frozenset({Framework.CODEX}), path=p.resolve(),
        content_hash="h")


def test_codex_command_global_round_trip_verbatim(tmp_path):
    home = tmp_path / "home"
    inst = codex_cmd_instance(tmp_path, home)
    ir = to_ir(inst)
    ws = from_ir(ir, Framework.CODEX, Container.global_scope(), home=tmp_path / "home2")
    dest = tmp_path / "home2" / ".codex" / "prompts" / "review.md"
    assert ws.files[dest].decode() == "---\ndescription: reviews\n---\nReview $1.\n"


def test_codex_command_to_repo_falls_back_to_skill_wrap(tmp_path):
    home = tmp_path / "home"
    inst = codex_cmd_instance(tmp_path, home)
    ws = from_ir(to_ir(inst), Framework.CODEX, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".agents" / "skills" / "review" / "SKILL.md"
    assert dest in ws.files
    assert any(n.level == "kind-change" for n in ws.report.notes)


def test_placeholders_note_only_when_body_has_placeholders(tmp_path):
    with_placeholder = cmd_instance(
        tmp_path, "---\ndescription: d\n---\nFix $ARGUMENTS.\n")
    ws = from_ir(to_ir(with_placeholder), Framework.KIRO_CLI,
                Container.repo(tmp_path / "dst1"))
    assert any(n.detail == "placeholders passed through" for n in ws.report.notes)

    p = tmp_path / "src2" / ".claude" / "commands" / "fix-issue.md"
    p.parent.mkdir(parents=True)
    text = "---\ndescription: d\n---\nNo placeholders in this body at all.\n"
    p.write_text(text, encoding="utf-8")
    no_placeholder = AssetInstance(
        kind=AssetKind.COMMAND, name="fix-issue",
        container=Container.repo(tmp_path / "src2"),
        frameworks=frozenset({Framework.CLAUDE}), path=p.resolve(),
        content_hash="h")
    ws2 = from_ir(to_ir(no_placeholder), Framework.KIRO_CLI,
                 Container.repo(tmp_path / "dst2"))
    assert not any(n.detail == "placeholders passed through"
                  for n in ws2.report.notes)


def test_dropped_frontmatter_keys_reported(tmp_path):
    text = ("---\ndescription: fixes issues\nallowed-tools: [Bash]\n---\n"
            "Fix $ARGUMENTS.\n")
    inst = cmd_instance(tmp_path, text)
    ws_kiro = from_ir(to_ir(inst), Framework.KIRO_CLI,
                      Container.repo(tmp_path / "dst1"))
    assert any(n.level == "dropped" and "allowed-tools" in n.detail
              and n.issue == "LOSSY-9" for n in ws_kiro.report.notes)
    ws_codex = from_ir(to_ir(inst), Framework.CODEX,
                       Container.repo(tmp_path / "dst2"))
    assert any(n.level == "dropped" and "allowed-tools" in n.detail
              and n.issue == "LOSSY-9" for n in ws_codex.report.notes)
