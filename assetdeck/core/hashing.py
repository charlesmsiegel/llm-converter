"""Content-normalized hashing (spec §4): CRLF never reads as drift."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


def hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def hash_file(path: Path) -> str:
    return hash_bytes(path.read_bytes())


def hash_dir(path: Path) -> str:
    h = hashlib.sha256()
    files = (p for p in path.rglob("*") if p.is_file())
    # sort by POSIX relative path string, NOT Path objects — Path ordering is
    # case-insensitive on Windows, which would make hashes platform-dependent
    for f in sorted(files, key=lambda p: p.relative_to(path).as_posix()):
        rel = f.relative_to(path).as_posix()
        h.update(rel.encode())
        h.update(b"\0")
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
        h.update(b"\0")
    return h.hexdigest()


def hash_json_fragment(obj: object) -> str:
    # default=str: TOML sources yield date/datetime values JSON can't encode;
    # str() keeps hashing deterministic instead of crashing the scan.
    canonical = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()
