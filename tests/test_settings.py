import pytest

from assetdeck.core.settings import Settings, SettingsError, load_settings, save_settings, settings_path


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
