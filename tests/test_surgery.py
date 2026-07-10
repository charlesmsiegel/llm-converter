import pytest

from assetdeck.core.surgery import SurgeryError, json_append, json_upsert, toml_upsert


def test_json_upsert_preserves_siblings_and_order():
    original = (
        b'{\n'
        b'  "mcpServers": {\n'
        b'    "existing": {\n'
        b'      "command": "foo"\n'
        b'    }\n'
        b'  },\n'
        b'  "unrelated": "keep-me"\n'
        b'}'
    )
    expected = (
        b'{\n'
        b'  "mcpServers": {\n'
        b'    "existing": {\n'
        b'      "command": "foo"\n'
        b'    },\n'
        b'    "new": {\n'
        b'      "command": "bar"\n'
        b'    }\n'
        b'  },\n'
        b'  "unrelated": "keep-me"\n'
        b'}\n'
    )
    result = json_upsert(original, ["mcpServers"], "new", {"command": "bar"})
    assert result == expected


def test_json_upsert_skeleton_when_original_none():
    result = json_upsert(None, ["mcpServers"], "github", {"command": "npx"})
    assert result == b'{\n  "mcpServers": {\n    "github": {\n      "command": "npx"\n    }\n  }\n}\n'


def test_json_upsert_malformed_json_raises():
    with pytest.raises(SurgeryError):
        json_upsert(b"{not valid json", ["mcpServers"], "github", {"command": "npx"})


def test_json_append_returns_correct_index_on_existing_array():
    original = (
        b'{\n'
        b'  "hooks": {\n'
        b'    "PreToolUse": [\n'
        b'      {"command": "a"},\n'
        b'      {"command": "b"}\n'
        b'    ]\n'
        b'  }\n'
        b'}'
    )
    result, index = json_append(original, ["hooks", "PreToolUse"], {"command": "c"})
    assert index == 2
    import json as _json
    doc = _json.loads(result)
    assert doc["hooks"]["PreToolUse"] == [
        {"command": "a"}, {"command": "b"}, {"command": "c"},
    ]


def test_toml_upsert_preserves_comment_and_siblings():
    original = (
        b'# repo mcp servers\n'
        b'[mcp_servers.existing]\n'
        b'command = "foo"\n'
    )
    result = toml_upsert(original, ["mcp_servers"], "new", {"command": "bar"})
    text = result.decode("utf-8")
    assert "# repo mcp servers" in text
    assert '[mcp_servers.existing]\ncommand = "foo"' in text
    assert '[mcp_servers.new]' in text
    assert 'command = "bar"' in text


def test_toml_upsert_skeleton_when_original_none():
    result = toml_upsert(None, ["mcp_servers"], "github", {"command": "npx"})
    assert result == b'[mcp_servers.github]\ncommand = "npx"\n'


def test_toml_upsert_malformed_toml_raises():
    with pytest.raises(SurgeryError):
        toml_upsert(b"this is not [[[ valid toml", ["mcp_servers"], "github", {"command": "npx"})


def test_toml_upsert_null_value_raises_surgery_error_naming_key():
    with pytest.raises(SurgeryError, match="env"):
        toml_upsert(None, ["mcp_servers"], "github",
                    {"command": "npx", "env": {"A": None}})


def test_invalid_encoding_raises_surgery_error():
    with pytest.raises(SurgeryError):
        json_upsert(b'{"a": "caf\xc3', ["a"], "b", {})


def test_json_upsert_refuses_utf16_encoded_bytes():
    original = json_upsert(None, ["mcpServers"], "x", {}).decode()
    utf16 = original.encode("utf-16")  # includes a UTF-16 BOM by default
    with pytest.raises(SurgeryError, match="not plain UTF-8"):
        json_upsert(utf16, ["mcpServers"], "github", {"command": "npx"})


def test_json_upsert_refuses_utf8_bom():
    bommed = b"\xef\xbb\xbf" + b'{"mcpServers": {}}'
    with pytest.raises(SurgeryError, match="not plain UTF-8"):
        json_upsert(bommed, ["mcpServers"], "github", {"command": "npx"})


def test_json_upsert_replacing_key_preserves_sibling_order():
    original = b'{\n  "mcpServers": {\n    "a": {"command": "x"},\n    "b": {"command": "old"},\n    "c": {"command": "z"}\n  }\n}\n'
    out = json_upsert(original, ["mcpServers"], "b", {"command": "new"})
    keys_order = out.index(b'"a"') < out.index(b'"b"') < out.index(b'"c"')
    assert keys_order
    assert b'"new"' in out and b'"old"' not in out
