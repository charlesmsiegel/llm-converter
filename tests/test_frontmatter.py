import pytest

from assetdeck.core.frontmatter import (FrontmatterError, frontmatter_span,
                                         parse_frontmatter)


def test_parses_frontmatter_and_body():
    meta, body = parse_frontmatter("---\nname: x\ndescription: y\n---\nBody here.\n")
    assert meta == {"name": "x", "description": "y"}
    assert body == "Body here.\n"


def test_no_frontmatter_returns_empty_meta():
    meta, body = parse_frontmatter("Just a document.\n")
    assert meta == {}
    assert body == "Just a document.\n"


def test_crlf_frontmatter():
    meta, body = parse_frontmatter("---\r\nname: x\r\n---\r\nBody.\r\n")
    assert meta == {"name": "x"}
    assert body == "Body.\r\n"


def test_unclosed_frontmatter_raises():
    with pytest.raises(FrontmatterError):
        parse_frontmatter("---\nname: x\nBody with no closing fence.\n")


def test_non_mapping_frontmatter_raises():
    with pytest.raises(FrontmatterError):
        parse_frontmatter("---\n- just\n- a list\n---\nBody.\n")


def test_malformed_yaml_raises():
    with pytest.raises(FrontmatterError):
        parse_frontmatter("---\nname: [unclosed\n---\nBody.\n")


def test_frontmatter_span():
    text = "---\nname: x\n---\nBody.\n"
    start, end = frontmatter_span(text)
    assert text[start:end] == "name: x\n"
    assert frontmatter_span("no fence\n") is None
