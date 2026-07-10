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
from tomlkit.exceptions import ConvertError, TOMLKitError


class SurgeryError(ValueError):
    pass


# Longest/most specific prefixes first: a UTF-32 BOM starts with the same two
# bytes as the corresponding UTF-16 BOM, so the 4-byte forms must be checked
# before the 2-byte ones.
_BOM_PREFIXES = (
    b"\x00\x00\xfe\xff",  # UTF-32 BE
    b"\xff\xfe\x00\x00",  # UTF-32 LE
    b"\xfe\xff",          # UTF-16 BE
    b"\xff\xfe",          # UTF-16 LE
    b"\xef\xbb\xbf",      # UTF-8
)


def _load_json_doc(original: bytes | None) -> dict:
    if original is None:
        return {}
    if original.startswith(_BOM_PREFIXES):
        raise SurgeryError(
            "not plain UTF-8 — refusing to rewrite its encoding")
    try:
        text = original.decode("utf-8")
    except UnicodeDecodeError as e:
        raise SurgeryError(
            f"not plain UTF-8 — refusing to rewrite its encoding: {e}") from e
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as e:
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
        try:
            tbl[k] = v
        except (ConvertError, TOMLKitError) as e:
            raise SurgeryError(
                f"{key}.{k}: cannot represent in TOML — {e}") from e
    try:
        node[key] = tbl
        return tomlkit.dumps(doc).encode("utf-8")
    except (ConvertError, TOMLKitError) as e:
        raise SurgeryError(f"{key}: cannot represent in TOML — {e}") from e
