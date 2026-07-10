"""YAML frontmatter parsing for skills, agents, commands, steering."""
from __future__ import annotations

import re

import yaml

_FENCE = re.compile(r"^---\r?\n(.*?)^---\r?\n", re.DOTALL | re.MULTILINE)


class FrontmatterError(ValueError):
    pass


def parse_frontmatter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    m = _FENCE.match(text)
    if m is None:
        raise FrontmatterError("frontmatter fence opened but never closed")
    try:
        meta = yaml.safe_load(m.group(1))
    except yaml.YAMLError as e:
        raise FrontmatterError(f"invalid YAML in frontmatter: {e}") from e
    if meta is None:
        meta = {}
    if not isinstance(meta, dict):
        raise FrontmatterError("frontmatter must be a YAML mapping")
    return meta, text[m.end():]


def frontmatter_span(text: str) -> tuple[int, int] | None:
    """Character span of the frontmatter block (between the fences), or None."""
    if not text.startswith("---"):
        return None
    m = _FENCE.match(text)
    if m is None:
        return None
    return m.start(1), m.end(1)
