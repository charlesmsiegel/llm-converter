"""Round-trip-safe config file surgery (spec: config surgery is minimal and
round-trip-safe; never regenerate a config file's content wholesale). Each
function parses the existing bytes, inserts/replaces exactly one owned key,
and re-emits — unknown keys, sibling entries, and (for TOML) comments and
ordering all survive untouched. Files that fail to parse are refused via
SurgeryError rather than clobbered.

JSON has no comments to preserve; re-emit uses `indent=2` with existing key
order kept and the new key appended — a documented formatting-only
limitation. TOML uses tomlkit, which preserves comments and layout exactly."""
from __future__ import annotations

import json

import tomlkit
from tomlkit.exceptions import TOMLKitError


class SurgeryError(ValueError):
    pass


def _load_json_doc(original: bytes | None) -> dict:
    if original is None:
        return {}
    try:
        doc = json.loads(original)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise SurgeryError(f"malformed JSON: {e}") from e
    if not isinstance(doc, dict):
        raise SurgeryError("top-level JSON value is not an object")
    return doc


def _navigate_json(doc: dict, key_path: list[str]) -> dict:
    node = doc
    for step in key_path:
        nxt = node.setdefault(step, {})
        if not isinstance(nxt, dict):
            raise SurgeryError(f"{step!r} is not an object")
        node = nxt
    return node


def _dump_json(doc: dict) -> bytes:
    return (json.dumps(doc, indent=2) + "\n").encode("utf-8")


def json_upsert(original: bytes | None, key_path: list[str], key: str,
                fragment: object) -> bytes:
    doc = _load_json_doc(original)
    node = _navigate_json(doc, key_path)
    node[key] = fragment
    return _dump_json(doc)


def json_append(original: bytes | None, key_path: list[str],
                entry: object) -> tuple[bytes, int]:
    if not key_path:
        raise SurgeryError("key_path must not be empty")
    doc = _load_json_doc(original)
    node = _navigate_json(doc, key_path[:-1])
    last = key_path[-1]
    arr = node.setdefault(last, [])
    if not isinstance(arr, list):
        raise SurgeryError(f"{last!r} is not an array")
    arr.append(entry)
    return _dump_json(doc), len(arr) - 1


def _navigate_toml(node, table_path: list[str]):
    for step in table_path:
        if step not in node:
            node[step] = tomlkit.table()
        nxt = node[step]
        if not isinstance(nxt, dict):
            raise SurgeryError(f"{step!r} is not a table")
        node = nxt
    return node


def toml_upsert(original: bytes | None, table_path: list[str], key: str,
                fragment: dict) -> bytes:
    if original is None:
        doc = tomlkit.document()
    else:
        try:
            doc = tomlkit.parse(original.decode("utf-8"))
        except (TOMLKitError, UnicodeDecodeError) as e:
            raise SurgeryError(f"malformed TOML: {e}") from e
    node = _navigate_toml(doc, table_path)
    tbl = tomlkit.table()
    for k, v in fragment.items():
        tbl[k] = v
    node[key] = tbl
    return tomlkit.dumps(doc).encode("utf-8")
