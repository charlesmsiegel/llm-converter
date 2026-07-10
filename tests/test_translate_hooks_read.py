import json

import pytest

from assetdeck.core.hashing import hash_json_fragment
from assetdeck.core.ir import HookIR, TranslationError
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.translate import to_ir


def _instance(path, name, fw, container):
    return AssetInstance(
        kind=AssetKind.HOOK, name=name, container=container,
        frameworks=frozenset({fw}), path=path.resolve(), content_hash="h")


def test_claude_read_event_and_fragment(tmp_path):
    entry = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo hi"}]}
    src = tmp_path / "src" / ".claude" / "settings.json"
    src.parent.mkdir(parents=True)
    src.write_text(json.dumps({"hooks": {"PreToolUse": [entry]}}))
    inst = _instance(src, "settings.json:PreToolUse[0]", Framework.CLAUDE,
                     Container.repo(tmp_path / "src"))

    ir = to_ir(inst)

    assert isinstance(ir, HookIR)
    assert ir.event == "PreToolUse"
    assert hash_json_fragment(ir.fragment) == hash_json_fragment(entry)
    assert ir.source_framework == Framework.CLAUDE.value
    assert ir.source_name == "settings.json:PreToolUse[0]"


def test_codex_read_top_level_event_array(tmp_path):
    entry = {"matcher": "*", "hooks": [{"type": "command", "command": "notify"}]}
    src = tmp_path / "src" / ".codex" / "hooks.json"
    src.parent.mkdir(parents=True)
    src.write_text(json.dumps({"PostToolUse": [entry]}))
    inst = _instance(src, "hooks.json:PostToolUse[0]", Framework.CODEX,
                     Container.repo(tmp_path / "src"))

    ir = to_ir(inst)

    assert ir.event == "PostToolUse"
    assert hash_json_fragment(ir.fragment) == hash_json_fragment(entry)
    assert ir.source_framework == Framework.CODEX.value


def test_kiro_cli_camelcase_trigger_mapped_to_canonical(tmp_path):
    entry = {"command": "echo hi"}
    src = tmp_path / "src" / ".kiro" / "agents" / "my-agent.json"
    src.parent.mkdir(parents=True)
    src.write_text(json.dumps(
        {"name": "my-agent", "hooks": {"preToolUse": [entry]}}))
    inst = _instance(src, "my-agent.json:preToolUse[0]", Framework.KIRO_CLI,
                     Container.repo(tmp_path / "src"))

    ir = to_ir(inst)

    assert ir.event == "PreToolUse"
    assert hash_json_fragment(ir.fragment) == hash_json_fragment(entry)
    assert ir.source_framework == Framework.KIRO_CLI.value


def test_kiro_ide_aggregated_read_by_label(tmp_path):
    hook = {"name": "on-save", "trigger": "PreToolUse",
           "action": {"type": "command", "command": "echo saved"}}
    src = tmp_path / "src" / ".kiro" / "hooks" / "assetdeck.json"
    src.parent.mkdir(parents=True)
    src.write_text(json.dumps({"version": "v1", "hooks": [hook]}))
    inst = _instance(src, "assetdeck.json:on-save", Framework.KIRO_IDE,
                     Container.repo(tmp_path / "src"))

    ir = to_ir(inst)

    assert ir.event == "PreToolUse"
    assert hash_json_fragment(ir.fragment) == hash_json_fragment(hook)
    assert ir.source_framework == Framework.KIRO_IDE.value


def test_kiro_ide_legacy_single_file_read(tmp_path):
    data = {"name": "on-edit", "when": {"type": "fileEdited"},
           "then": {"type": "askAgent", "prompt": "review"}}
    src = tmp_path / "src" / ".kiro" / "hooks" / "on-edit.kiro.hook"
    src.parent.mkdir(parents=True)
    src.write_text(json.dumps(data))
    inst = _instance(src, "on-edit", Framework.KIRO_IDE,
                     Container.repo(tmp_path / "src"))

    ir = to_ir(inst)

    # fileEdited has no claude equivalent — kept raw, write-side refuses
    assert ir.event == "fileEdited"
    assert hash_json_fragment(ir.fragment) == hash_json_fragment(data)


def test_bad_name_grammar_raises_translation_error(tmp_path):
    src = tmp_path / "src" / ".claude" / "settings.json"
    src.parent.mkdir(parents=True)
    src.write_text(json.dumps({"hooks": {"PreToolUse": [{}]}}))
    inst = _instance(src, "settings.json-not-a-valid-name", Framework.CLAUDE,
                     Container.repo(tmp_path / "src"))

    with pytest.raises(TranslationError):
        to_ir(inst)


def test_missing_fragment_raises_translation_error(tmp_path):
    src = tmp_path / "src" / ".claude" / "settings.json"
    src.parent.mkdir(parents=True)
    src.write_text(json.dumps({"hooks": {"PreToolUse": [{}]}}))
    inst = _instance(src, "settings.json:PreToolUse[5]", Framework.CLAUDE,
                     Container.repo(tmp_path / "src"))

    with pytest.raises(TranslationError):
        to_ir(inst)
