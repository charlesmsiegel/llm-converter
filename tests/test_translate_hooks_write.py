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


def _kiro_ide_aggregated_source(tmp_path, hook, label):
    src = tmp_path / "src" / ".kiro" / "hooks" / "assetdeck.json"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(json.dumps({"version": "v1", "hooks": [hook]}))
    return _instance(src, f"{src.name}:{label}", Framework.KIRO_IDE,
                     Container.repo(tmp_path / "src"))


def _kiro_ide_legacy_source(tmp_path, data, name):
    src = tmp_path / "src" / ".kiro" / "hooks" / f"{name}.kiro.hook"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(json.dumps(data))
    return _instance(src, name, Framework.KIRO_IDE,
                     Container.repo(tmp_path / "src"))


def _kiro_cli_source(tmp_path, trigger, entry, index=0):
    src = tmp_path / "src" / ".kiro" / "agents" / "my-agent.json"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(json.dumps({"name": "my-agent", "hooks": {trigger: [entry]}}))
    return _instance(src, f"{src.name}:{trigger}[{index}]", Framework.KIRO_CLI,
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


def test_kiro_ide_aggregated_same_framework_fragment_identity(tmp_path):
    entry = {"name": "custom-hook", "trigger": "PreToolUse",
              "action": {"type": "command", "command": "echo hi"},
              "matcher": "Bash", "timeout": 30}
    inst = _kiro_ide_aggregated_source(tmp_path, entry, "custom-hook")
    dest_container = Container.repo(tmp_path / "dst")

    ws = from_ir(to_ir(inst), Framework.KIRO_IDE, dest_container)

    [dest_path] = ws.files.keys()
    written = json.loads(ws.files[dest_path].decode())["hooks"][0]
    assert hash_json_fragment(written) == hash_json_fragment(entry)
    assert ws.dest_name == f"{dest_path.name}:custom-hook"


def test_kiro_ide_legacy_same_framework_no_name_injected(tmp_path):
    data = {"when": {"type": "fileEdited"},
             "then": {"type": "askAgent", "prompt": "review"}}
    inst = _kiro_ide_legacy_source(tmp_path, data, "on-edit")
    dest_container = Container.repo(tmp_path / "dst")

    ws = from_ir(to_ir(inst), Framework.KIRO_IDE, dest_container)

    [dest_path] = ws.files.keys()
    # Legacy same-framework writes must land as a valid standalone
    # `.kiro.hook` file (raw fragment, verbatim) — not wrapped in the
    # aggregated {version, hooks[]} shape, which KiroIdeAdapter's legacy
    # discovery (`_legacy_hook`) never reads.
    assert dest_path.name.endswith(".kiro.hook")
    written = json.loads(ws.files[dest_path].decode())
    assert "name" not in written
    assert hash_json_fragment(written) == hash_json_fragment(data)

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_bytes(ws.files[dest_path])
    from assetdeck.core.adapters.kiro_ide import KiroIdeAdapter
    discovered = KiroIdeAdapter(home=tmp_path).discover(dest_container)
    [written_inst] = [i for i in discovered.instances if i.kind is AssetKind.HOOK]
    assert ws.dest_name == written_inst.name
    round_tripped = to_ir(written_inst)
    assert round_tripped.fragment == data


def test_kiro_ide_aggregated_to_claude_drops_unmapped_keys(tmp_path):
    entry = {"name": "custom-hook", "trigger": "PreToolUse",
              "action": {"type": "command", "command": "echo hi"},
              "matcher": "Bash", "timeout": 30, "enabled": True}
    inst = _kiro_ide_aggregated_source(tmp_path, entry, "custom-hook")
    dest_container = Container.repo(tmp_path / "dst")

    ws = from_ir(to_ir(inst), Framework.CLAUDE, dest_container)

    dest = dest_container.repo_path / ".claude" / "settings.json"
    written = json.loads(ws.files[dest].decode())["hooks"]["PreToolUse"][0]
    assert written == {"matcher": "Bash",
                        "hooks": [{"type": "command", "command": "echo hi",
                                   "timeout": 30}]}
    dropped = [n for n in ws.report.notes if n.level == "dropped"]
    assert any("enabled" in n.detail and "name" in n.detail for n in dropped)


def test_codex_command_windows_to_kiro_ide_tagged_lossy11(tmp_path):
    entry = {"matcher": "Bash", "hooks": [
        {"type": "command", "command": "echo hi", "commandWindows": "echo win"}]}
    inst = _codex_source(tmp_path, "PreToolUse", entry)
    dest_container = Container.repo(tmp_path / "dst")

    ws = from_ir(to_ir(inst), Framework.KIRO_IDE, dest_container)

    dropped = [n for n in ws.report.notes if n.issue == "LOSSY-11"]
    assert len(dropped) == 1
    assert "commandWindows" in dropped[0].detail


def test_degenerate_handler_skipped_never_writes_null_prompt(tmp_path):
    entry = {"matcher": "Bash", "hooks": [
        {"type": "command", "command": "echo hi"},
        {"type": "mystery"}]}
    inst = _claude_source(tmp_path, "PreToolUse", entry)
    dest_container = Container.repo(tmp_path / "dst")

    ws = from_ir(to_ir(inst), Framework.KIRO_IDE, dest_container)

    [dest_path] = ws.files.keys()
    raw = ws.files[dest_path].decode()
    assert "prompt" not in raw
    doc = json.loads(raw)
    assert len(doc["hooks"]) == 1
    assert doc["hooks"][0]["action"] == {"type": "command", "command": "echo hi"}
    assert any("neither command nor prompt" in n.detail for n in ws.report.notes)


def test_settings_local_json_source_promotion_note(tmp_path):
    entry = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo hi"}]}
    src = tmp_path / "src" / ".claude" / "settings.local.json"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(json.dumps({"hooks": {"PreToolUse": [entry]}}))
    inst = _instance(src, "settings.local.json:PreToolUse[0]", Framework.CLAUDE,
                     Container.repo(tmp_path / "src"))
    dest_container = Container.repo(tmp_path / "dst")

    ws = from_ir(to_ir(inst), Framework.CLAUDE, dest_container)

    dest = dest_container.repo_path / ".claude" / "settings.json"
    assert dest in ws.files
    assert any(
        "settings.local.json" in n.detail and "sharing scope" in n.detail
        for n in ws.report.notes)


def test_kiro_ide_legacy_file_edited_to_claude_refused_lossy3(tmp_path):
    data = {"when": {"type": "fileEdited"},
             "then": {"type": "askAgent", "prompt": "review"}}
    inst = _kiro_ide_legacy_source(tmp_path, data, "on-edit")
    dest_container = Container.repo(tmp_path / "dst")

    with pytest.raises(TranslationError, match="LOSSY-3"):
        from_ir(to_ir(inst), Framework.CLAUDE, dest_container)


def test_kiro_cli_agent_spawn_to_claude_notes_provenance(tmp_path):
    entry = {"command": "echo hi"}
    inst = _kiro_cli_source(tmp_path, "agentSpawn", entry)
    dest_container = Container.repo(tmp_path / "dst")

    ws = from_ir(to_ir(inst), Framework.CLAUDE, dest_container)

    assert any(n.level == "transformed" and "agentSpawn" in n.detail
              for n in ws.report.notes)
