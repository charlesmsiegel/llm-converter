import pytest

from assetdeck.core.settings import (
    Settings, SettingsError, add_root, load_settings, remove_root,
    save_settings, settings_path)


def test_missing_file_gives_defaults(tmp_path):
    s = load_settings(home=tmp_path)
    assert s.roots == []
    assert s.port == 8437


def test_round_trip(tmp_path):
    save_settings(Settings(roots=[tmp_path / "github"], port=9000), home=tmp_path)
    s = load_settings(home=tmp_path)
    assert s.roots == [tmp_path / "github"]
    assert s.port == 9000
    assert settings_path(home=tmp_path).is_file()


def test_malformed_file_raises(tmp_path):
    p = settings_path(home=tmp_path)
    p.parent.mkdir(parents=True)
    p.write_text("{broken")
    with pytest.raises(SettingsError):
        load_settings(home=tmp_path)


def test_non_dict_json_raises(tmp_path):
    p = settings_path(home=tmp_path)
    p.parent.mkdir(parents=True)
    p.write_text("[1, 2, 3]")
    with pytest.raises(SettingsError):
        load_settings(home=tmp_path)


def test_non_list_roots_raises(tmp_path):
    p = settings_path(home=tmp_path)
    p.parent.mkdir(parents=True)
    p.write_text('{"roots": "abc"}')
    with pytest.raises(SettingsError):
        load_settings(home=tmp_path)


def test_non_int_port_raises(tmp_path):
    p = settings_path(home=tmp_path)
    p.parent.mkdir(parents=True)
    p.write_text('{"roots": [], "port": "9000"}')
    with pytest.raises(SettingsError):
        load_settings(home=tmp_path)


def test_add_root_appends_and_persists(tmp_path):
    root = tmp_path / "github"
    settings = add_root(root, home=tmp_path)
    assert settings.roots == [root.resolve()]
    assert load_settings(home=tmp_path).roots == [root.resolve()]


def test_add_root_is_idempotent(tmp_path):
    add_root(tmp_path / "github", home=tmp_path)
    add_root(tmp_path / "github", home=tmp_path)
    assert load_settings(home=tmp_path).roots == [(tmp_path / "github").resolve()]


def test_add_root_must_exist_rejects_missing_dir(tmp_path):
    with pytest.raises(SettingsError):
        add_root(tmp_path / "nope", home=tmp_path, must_exist=True)
    assert load_settings(home=tmp_path).roots == []


def test_add_root_must_exist_rejects_a_file(tmp_path):
    f = tmp_path / "a-file"
    f.write_text("x")
    with pytest.raises(SettingsError):
        add_root(f, home=tmp_path, must_exist=True)


def test_add_root_must_exist_accepts_dir(tmp_path):
    d = tmp_path / "github"
    d.mkdir()
    settings = add_root(d, home=tmp_path, must_exist=True)
    assert settings.roots == [d.resolve()]


def test_remove_root_by_served_string(tmp_path):
    """The web UI removes by exactly the string /api/state served — a POSIX
    string round-tripped through Path — even when the directory is gone."""
    gone = tmp_path / "deleted-later"
    add_root(gone, home=tmp_path)
    settings = remove_root(
        type(gone)(gone.resolve().as_posix()), home=tmp_path)
    assert settings.roots == []
    assert load_settings(home=tmp_path).roots == []


def test_remove_root_unknown_raises_and_preserves(tmp_path):
    add_root(tmp_path / "keep", home=tmp_path)
    with pytest.raises(SettingsError):
        remove_root(tmp_path / "other", home=tmp_path)
    assert load_settings(home=tmp_path).roots == [(tmp_path / "keep").resolve()]


def test_save_settings_atomic_on_replace_failure(tmp_path, monkeypatch):
    """save_settings writes to a temp file and os.replace()s it into place;
    if the replace itself fails, the original file must be left completely
    intact (never truncated or half-written)."""
    p = settings_path(home=tmp_path)
    p.parent.mkdir(parents=True)
    original_text = '{"roots": ["C:\\\\keep"], "port": 1234}'
    p.write_text(original_text, encoding="utf-8")

    import os as os_module

    def explode(*a, **kw):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(os_module, "replace", explode)
    with pytest.raises(OSError):
        save_settings(Settings(roots=[tmp_path / "new"], port=9999), home=tmp_path)
    monkeypatch.undo()

    assert p.read_text(encoding="utf-8") == original_text
    # no leftover temp files
    leftovers = [f for f in p.parent.iterdir() if f.name != p.name]
    assert leftovers == []
