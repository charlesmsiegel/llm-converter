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


def test_execute_writes_refuses_when_dest_changed_since_plan(tmp_path):
    # Two dests: preimages captured "at plan time" for both. One (dest_b)
    # drifts before execute runs -- the whole write must be refused, and
    # the untouched dest (dest_a) must stay exactly as it was.
    dest_a = tmp_path / "dst" / "a.md"
    dest_b = tmp_path / "dst" / "b.md"
    dest_a.parent.mkdir(parents=True)
    dest_a.write_text("a original\n")
    dest_b.write_text("b original\n")
    preimages = {dest_a: hash_bytes(dest_a.read_bytes()),
                dest_b: hash_bytes(dest_b.read_bytes())}

    dest_b.write_text("b mutated after the plan was built\n")

    result = execute_writes(
        {dest_a: b"a new", dest_b: b"b new"}, preimages=preimages)

    assert not result.ok
    assert "b.md" in result.error
    assert "changed on disk since the plan was built — rebuild the plan" in result.error
    assert dest_a.read_text() == "a original\n"  # untouched, no partial writes
    assert dest_b.read_text() == "b mutated after the plan was built\n"


def test_execute_writes_refuses_when_expected_absent_file_appeared(tmp_path):
    dest = tmp_path / "dst" / "a.md"
    preimages = {dest: ""}  # expected absent at plan time
    dest.parent.mkdir(parents=True)
    dest.write_text("appeared out of nowhere\n")  # now exists

    result = execute_writes({dest: b"new content"}, preimages=preimages)

    assert not result.ok
    assert str(dest) in result.error
    assert "rebuild the plan" in result.error
    assert dest.read_text() == "appeared out of nowhere\n"


def test_execute_writes_happy_path_with_matching_preimages_succeeds(tmp_path):
    dest_a = tmp_path / "dst" / "a.md"
    dest_b = tmp_path / "dst" / "b.md"  # expected absent, stays absent
    dest_a.parent.mkdir(parents=True)
    dest_a.write_text("a original\n")
    preimages = {dest_a: hash_bytes(dest_a.read_bytes()), dest_b: ""}

    result = execute_writes(
        {dest_a: b"a new", dest_b: b"b new"}, preimages=preimages)

    assert result.ok, result.error
    assert dest_a.read_bytes() == b"a new"
    assert dest_b.read_bytes() == b"b new"
