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
