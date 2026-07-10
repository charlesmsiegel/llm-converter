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


def test_to_ir_without_reader_names_plan_5(tmp_path):
    hook = AssetInstance(
        kind=AssetKind.HOOK, name="settings.json:Stop[0]",
        container=Container.repo(tmp_path),
        frameworks=frozenset({Framework.CLAUDE}),
        path=tmp_path / ".claude" / "settings.json", content_hash="h")
    with pytest.raises(TranslationError, match="Plan 5"):
        to_ir(hook)


def test_to_ir_without_reader_for_unsupported_kind(tmp_path):
    # HOOK readers arrive with Plan 5 Task 3 — until then this is the
    # generic "no reader" message format (kind/framework unsupported).
    hook = AssetInstance(
        kind=AssetKind.HOOK, name="hooks.json:Stop[0]",
        container=Container.repo(tmp_path),
        frameworks=frozenset({Framework.CODEX}),
        path=tmp_path / ".codex" / "hooks.json", content_hash="h")
    with pytest.raises(TranslationError, match="no reader for codex/hook"):
        to_ir(hook)
