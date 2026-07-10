import json

import pytest

from assetdeck.core.hashing import hash_json_fragment
from assetdeck.core.ir import TranslationError
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.translate import from_ir, to_ir


def _instance(path, name, fw, container):
    return AssetInstance(
        kind=AssetKind.HOOK, name=name, container=container,
        frameworks=frozenset({fw}), path=path.resolve(), content_hash="h")


def _claude_source(tmp_path, event, entry, index=0):
    src = tmp_path / "src" / ".claude" / "settings.json"
    src.parent.mkdir(parents=True, exist_ok=True)
    entries = [{}] * index + [entry]
    src.write_text(json.dumps({"hooks": {event: entries}}))
    return _instance(src, f"settings.json:{event}[{index}]", Framework.CLAUDE,
                     Container.repo(tmp_path / "src"))


def _codex_source(tmp_path, event, entry, index=0):
    src = tmp_path / "src" / ".codex" / "hooks.json"
    src.parent.mkdir(parents=True, exist_ok=True)
    entries = [{}] * index + [entry]
    src.write_text(json.dumps({event: entries}))
    return _instance(src, f"hooks.json:{event}[{index}]", Framework.CODEX,
                     Container.repo(tmp_path / "src"))


def test_claude_to_codex_fragment_identity(tmp_path):
    entry = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo hi"}]}
    inst = _claude_source(tmp_path, "PreToolUse", entry)
    dest_container = Container.repo(tmp_path / "dst")

    ws = from_ir(to_ir(inst), Framework.CODEX, dest_container)

    dest = dest_container.repo_path / ".codex" / "hooks.json"
    written = json.loads(ws.files[dest].decode())["PreToolUse"][0]
    assert hash_json_fragment(written) == hash_json_fragment(entry)
    assert ws.dest_kind is AssetKind.HOOK
    assert ws.dest_name == "hooks.json:PreToolUse[0]"


def test_codex_to_claude_fragment_identity(tmp_path):
    entry = {"matcher": "*", "hooks": [{"type": "command", "command": "notify"}]}
    inst = _codex_source(tmp_path, "PostToolUse", entry)
    dest_container = Container.repo(tmp_path / "dst")

    ws = from_ir(to_ir(inst), Framework.CLAUDE, dest_container)

    dest = dest_container.repo_path / ".claude" / "settings.json"
    written = json.loads(ws.files[dest].decode())["hooks"]["PostToolUse"][0]
    assert hash_json_fragment(written) == hash_json_fragment(entry)
    assert ws.dest_name == "settings.json:PostToolUse[0]"


def test_codex_only_event_refused_toward_claude_lossy2(tmp_path):
    # PreCompact IS canonical; PermissionRequest is the codex-only case.
    entry = {"matcher": "*", "hooks": [{"type": "command", "command": "x"}]}
    inst = _codex_source(tmp_path, "PermissionRequest", entry)
    dest_container = Container.repo(tmp_path / "dst")

    with pytest.raises(TranslationError, match="LOSSY-2"):
        from_ir(to_ir(inst), Framework.CLAUDE, dest_container)


def test_claude_to_kiro_ide_aggregated_file_shape(tmp_path):
    entry = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo hi"}]}
    inst = _claude_source(tmp_path, "PreToolUse", entry)
    dest_container = Container.repo(tmp_path / "dst")

    ws = from_ir(to_ir(inst), Framework.KIRO_IDE, dest_container)

    [dest_path] = ws.files.keys()
    assert dest_path.parent.name == "hooks"
    assert dest_path.name.startswith("assetdeck-")
    doc = json.loads(ws.files[dest_path].decode())
    assert doc["version"] == "v1"
    assert len(doc["hooks"]) == 1
    hook = doc["hooks"][0]
    assert hook["trigger"] == "PreToolUse"
    assert hook["action"] == {"type": "command", "command": "echo hi"}
    assert hook["matcher"] == "Bash"
    assert ws.dest_kind is AssetKind.HOOK
    assert ws.dest_name == f"{dest_path.name}:{hook['name']}"


def test_kiro_cli_write_refused_lossy8(tmp_path):
    entry = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo hi"}]}
    inst = _claude_source(tmp_path, "PreToolUse", entry)
    dest_container = Container.repo(tmp_path / "dst")

    with pytest.raises(TranslationError, match="LOSSY-8"):
        from_ir(to_ir(inst), Framework.KIRO_CLI, dest_container)


def test_append_index_when_target_already_has_entry(tmp_path):
    entry = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo new"}]}
    inst = _claude_source(tmp_path, "PreToolUse", entry)
    dest_container = Container.repo(tmp_path / "dst")
    dest_config = dest_container.repo_path / ".claude" / "settings.json"
    dest_config.parent.mkdir(parents=True)
    dest_config.write_text(json.dumps({"hooks": {"PreToolUse": [
        {"matcher": "*", "hooks": [{"type": "command", "command": "existing"}]}]}}))

    ws = from_ir(to_ir(inst), Framework.CLAUDE, dest_container)

    assert ws.dest_name == "settings.json:PreToolUse[1]"
    written = json.loads(ws.files[dest_config].decode())["hooks"]["PreToolUse"]
    assert len(written) == 2
    assert written[0]["hooks"][0]["command"] == "existing"
    assert written[1]["hooks"][0]["command"] == "echo new"
