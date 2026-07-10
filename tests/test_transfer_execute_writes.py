from assetdeck.core.hashing import hash_bytes
from assetdeck.core.provenance import ProvenanceStore
from assetdeck.core.transfer import execute_writes


def test_execute_writes_creates_files_and_records(tmp_path):
    dest_a = tmp_path / "dst" / "a.md"
    dest_b = tmp_path / "dst" / "sub" / "b.md"
    files = {dest_a: b"content a", dest_b: b"content b"}
    store = ProvenanceStore(home=tmp_path / "home")
    result = execute_writes(files, store=store, action="translate",
                            source_id="src", dest_id="dst", warnings=["w"])
    assert result.ok, result.error
    assert dest_a.read_bytes() == b"content a"
    assert dest_b.read_bytes() == b"content b"
    expected_hash = hash_bytes(b"content a" + b"content b")
    rec = store.deployment("dst")
    assert rec is not None and rec.content_hash == expected_hash
    ops = store.operations()
    assert [o.action for o in ops] == ["translate"]
    assert ops[0].source == "src"
    store.close()


def test_execute_writes_overwrite_replaces_content(tmp_path):
    dest = tmp_path / "dst" / "a.md"
    dest.parent.mkdir(parents=True)
    dest.write_text("old content\n")
    result = execute_writes({dest: b"new content"})
    assert result.ok
    assert dest.read_bytes() == b"new content"


def test_execute_writes_failure_rolls_back_overwrite(tmp_path, monkeypatch):
    dest = tmp_path / "dst" / "a.md"
    dest.parent.mkdir(parents=True)
    dest.write_text("precious original\n")

    from assetdeck.core import transfer as transfer_mod

    real_write_bytes_method = None
    import pathlib
    real_write_bytes_method = pathlib.Path.write_bytes

    def explode(self, data, *a, **kw):
        raise OSError("disk full")

    monkeypatch.setattr(pathlib.Path, "write_bytes", explode)
    result = execute_writes({dest: b"new content"})
    monkeypatch.setattr(pathlib.Path, "write_bytes", real_write_bytes_method)
    assert not result.ok
    assert dest.read_text() == "precious original\n"


def test_execute_writes_no_store_ok(tmp_path):
    dest = tmp_path / "dst" / "a.md"
    result = execute_writes({dest: b"x"})
    assert result.ok
    assert dest.read_bytes() == b"x"
