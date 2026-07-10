import pytest

from assetdeck.core.frontmatter import parse_frontmatter
from assetdeck.core.ir import TranslationError
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.translate import from_ir, to_ir


def ctx_instance(tmp_path, relpath, text, frameworks, name):
    p = tmp_path / "src" / relpath
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return AssetInstance(
        kind=AssetKind.CONTEXT, name=name,
        container=Container.repo(tmp_path / "src"),
        frameworks=frozenset(frameworks), path=p.resolve(), content_hash="h")


def test_claude_to_codex_is_a_rename(tmp_path):
    inst = ctx_instance(tmp_path, "CLAUDE.md", "# Project\nRules.\n",
                        (Framework.CLAUDE,), "CLAUDE.md")
    ws = from_ir(to_ir(inst), Framework.CODEX, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / "AGENTS.md"
    assert ws.files[dest].decode() == "# Project\nRules.\n"


def test_claude_to_kiro_wraps_as_steering(tmp_path):
    inst = ctx_instance(tmp_path, "CLAUDE.md", "Rules.\n",
                        (Framework.CLAUDE,), "CLAUDE.md")
    ws = from_ir(to_ir(inst), Framework.KIRO_IDE, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".kiro" / "steering" / "claude.md"
    meta, body = parse_frontmatter(ws.files[dest].decode())
    assert meta == {"inclusion": "always"}
    assert body == "Rules.\n"


def test_steering_filematch_to_claude_drops_with_lossy1(tmp_path):
    text = "---\ninclusion: fileMatch\nfileMatchPattern: '**/*.ts'\n---\nTS rules.\n"
    inst = ctx_instance(tmp_path, ".kiro/steering/ts.md", text,
                        (Framework.KIRO_IDE, Framework.KIRO_CLI), "steering/ts.md")
    ws = from_ir(to_ir(inst), Framework.CLAUDE, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / "CLAUDE.md"
    assert ws.files[dest].decode() == "TS rules.\n"
    assert any(n.issue == "LOSSY-1" for n in ws.report.notes)


def test_override_to_claude_refused(tmp_path):
    inst = ctx_instance(tmp_path, "AGENTS.override.md", "override\n",
                        (Framework.CODEX,), "AGENTS.override.md")
    with pytest.raises(TranslationError, match="LOSSY-10"):
        from_ir(to_ir(inst), Framework.CLAUDE, Container.repo(tmp_path / "dst"))


def test_same_framework_round_trip_verbatim(tmp_path):
    text = "---\ninclusion: manual\n---\nManual steering.\n"
    inst = ctx_instance(tmp_path, ".kiro/steering/manual.md", text,
                        (Framework.KIRO_IDE, Framework.KIRO_CLI), "steering/manual.md")
    ws = from_ir(to_ir(inst), Framework.KIRO_IDE, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".kiro" / "steering" / "manual.md"
    assert ws.files[dest].decode() == text


def test_codex_override_round_trip_verbatim(tmp_path):
    text = "# override rules\n"
    inst = ctx_instance(tmp_path, "AGENTS.override.md", text,
                        (Framework.CODEX,), "AGENTS.override.md")
    ws = from_ir(to_ir(inst), Framework.CODEX, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / "AGENTS.override.md"
    assert ws.files[dest].decode() == text


def test_override_to_kiro_tags_lossy10(tmp_path):
    inst = ctx_instance(tmp_path, "AGENTS.override.md", "override\n",
                        (Framework.CODEX,), "AGENTS.override.md")
    ws = from_ir(to_ir(inst), Framework.KIRO_IDE, Container.repo(tmp_path / "dst"))
    assert any(n.issue == "LOSSY-10" for n in ws.report.notes)


def test_kiro_cli_target_hits_identity_path(tmp_path):
    text = "---\n# hand-written comment survives only on the verbatim path\ninclusion: manual\n---\nManual.\n"
    inst = ctx_instance(tmp_path, ".kiro/steering/manual.md", text,
                        (Framework.KIRO_IDE, Framework.KIRO_CLI), "steering/manual.md")
    ws = from_ir(to_ir(inst), Framework.KIRO_CLI, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".kiro" / "steering" / "manual.md"
    assert ws.files[dest].decode() == text  # byte-identical incl. the comment


def test_dual_tagged_agents_md_is_not_parsed_as_steering(tmp_path):
    """Repo AGENTS.md carries {codex, kiro-cli}; a Kiro tag alone must not
    trigger steering frontmatter parsing — the body stays whole, and a
    '---' block in the file is content, not an inclusion rule."""
    text = "---\nnot: frontmatter-to-strip\n---\nBody.\n"
    inst = ctx_instance(tmp_path, "AGENTS.md", text,
                        (Framework.CODEX, Framework.KIRO_CLI), "AGENTS.md")
    ir = to_ir(inst)
    assert ir.body == text
    assert ir.inclusion == {}
    assert ir.source_framework == Framework.CODEX.value


def test_dual_tagged_agents_md_codex_round_trip_verbatim(tmp_path):
    text = "# Shared instructions\n"
    inst = ctx_instance(tmp_path, "AGENTS.md", text,
                        (Framework.CODEX, Framework.KIRO_CLI), "AGENTS.md")
    ws = from_ir(to_ir(inst), Framework.CODEX, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / "AGENTS.md"
    assert ws.files[dest].decode() == text
