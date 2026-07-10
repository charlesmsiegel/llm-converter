import pytest

from assetdeck.core.ir import (
    SkillIR, TranslationError, TranslationReport, WriteSet)
from assetdeck.core.model import (
    AssetInstance, AssetKind, Container, Framework)
from assetdeck.core.translate import from_ir, to_ir


def test_report_lines_include_issue_tags():
    r = TranslationReport()
    r.add("mapped", "description")
    r.add("dropped", "inclusion: fileMatch", issue="LOSSY-1")
    assert r.lines() == ["mapped: description",
                         "dropped: inclusion: fileMatch [LOSSY-1]"]


def test_to_ir_without_reader_for_unsupported_kind_framework_pair(tmp_path):
    # Kiro IDE has no COMMAND concept (prompts are Kiro CLI-only) — no
    # reader is ever registered for this (framework, kind) pair, so the
    # generic "no reader" message format applies.
    inst = AssetInstance(
        kind=AssetKind.COMMAND, name="whatever",
        container=Container.repo(tmp_path),
        frameworks=frozenset({Framework.KIRO_IDE}),
        path=tmp_path / ".kiro" / "commands" / "whatever.md", content_hash="h")
    with pytest.raises(TranslationError, match="no reader for kiro-ide/command"):
        to_ir(inst)
