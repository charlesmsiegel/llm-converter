from assetdeck.core.hashing import hash_bytes, hash_dir, hash_file, hash_json_fragment


def test_crlf_and_lf_hash_identically():
    assert hash_bytes(b"a\r\nb\r\n") == hash_bytes(b"a\nb\n")


def test_different_content_differs():
    assert hash_bytes(b"a") != hash_bytes(b"b")


def test_hash_file(tmp_path):
    f = tmp_path / "x.md"
    f.write_bytes(b"hello\r\n")
    g = tmp_path / "y.md"
    g.write_bytes(b"hello\n")
    assert hash_file(f) == hash_file(g)


def test_hash_dir_ignores_line_endings_and_orders_deterministically(tmp_path):
    d1 = tmp_path / "d1"
    d2 = tmp_path / "d2"
    for d, ending in ((d1, b"\r\n"), (d2, b"\n")):
        (d / "sub").mkdir(parents=True)
        (d / "SKILL.md").write_bytes(b"skill" + ending)
        (d / "sub" / "ref.md").write_bytes(b"ref" + ending)
    assert hash_dir(d1) == hash_dir(d2)


def test_hash_dir_sensitive_to_filenames(tmp_path):
    d1 = tmp_path / "d1"
    d2 = tmp_path / "d2"
    d1.mkdir()
    d2.mkdir()
    (d1 / "a.md").write_bytes(b"x")
    (d2 / "b.md").write_bytes(b"x")
    assert hash_dir(d1) != hash_dir(d2)


def test_hash_json_fragment_is_key_order_independent():
    assert hash_json_fragment({"a": 1, "b": [2]}) == hash_json_fragment({"b": [2], "a": 1})
    assert hash_json_fragment({"a": 1}) != hash_json_fragment({"a": 2})


def test_hash_dir_orders_by_posix_string_not_platform_path(tmp_path):
    # 'B.md' < 'a.md' in POSIX string order; a case-insensitive Path sort
    # would put a.md first. Pin the hash to the POSIX-string ordering.
    import hashlib

    d = tmp_path / "d"
    d.mkdir()
    (d / "a.md").write_bytes(b"alpha")
    (d / "B.md").write_bytes(b"beta")

    expected = hashlib.sha256()
    for rel, content in (("B.md", b"beta"), ("a.md", b"alpha")):
        expected.update(rel.encode())
        expected.update(b"\0")
        expected.update(content)
        expected.update(b"\0")
    assert hash_dir(d) == expected.hexdigest()


def test_hash_json_fragment_handles_toml_dates():
    import datetime

    frag = {"command": "npx", "created": datetime.date(2024, 1, 1)}
    assert hash_json_fragment(frag) == hash_json_fragment(dict(frag))
    assert hash_json_fragment(frag) != hash_json_fragment(
        {"command": "npx", "created": datetime.date(2024, 1, 2)})
