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
