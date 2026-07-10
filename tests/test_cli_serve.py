"""Task 6: `assetdeck serve` argument parsing + app-factory wiring. NEVER
binds a real port here — _build_server_config is the seam that lets us
assert what serve *would* launch without calling uvicorn.run."""
from __future__ import annotations

from pathlib import Path

from assetdeck.cli import _build_server_config, main
from assetdeck.core.settings import Settings, save_settings


def _parse(argv):
    import argparse
    from assetdeck.cli import _build_parser
    parser = _build_parser()
    return parser.parse_args(argv)


def test_serve_help_works(capsys):
    try:
        main(["serve", "--help"])
    except SystemExit as e:
        assert e.code == 0
    else:
        raise AssertionError("--help should exit")
    out = capsys.readouterr().out
    assert "--port" in out
    assert "--no-browser" in out


def test_build_server_config_defaults(tmp_path):
    save_settings(Settings(roots=[], port=9999), home=tmp_path)
    args = _parse(["--home", str(tmp_path), "serve"])
    app, host, port, open_browser = _build_server_config(args)
    assert host == "127.0.0.1"
    assert port == 9999
    assert open_browser is True
    # the app is a real FastAPI app wired to this home, not a stub
    resp_client_home_matches = app.state if hasattr(app, "state") else None
    assert app.title == "assetdeck"


def test_build_server_config_port_override(tmp_path):
    save_settings(Settings(roots=[], port=9999), home=tmp_path)
    args = _parse(["--home", str(tmp_path), "serve", "--port", "12345"])
    _app, host, port, _open_browser = _build_server_config(args)
    assert port == 12345


def test_build_server_config_no_browser_flag(tmp_path):
    args = _parse(["--home", str(tmp_path), "serve", "--no-browser"])
    _app, _host, _port, open_browser = _build_server_config(args)
    assert open_browser is False


def test_build_server_config_app_uses_home(tmp_path):
    """The app returned by _build_server_config must be create_app(args.home)
    — same object create_app would build, scanning against this --home."""
    from assetdeck.core.model import AssetKind
    d = tmp_path / "code" / "repo-a" / ".claude" / "skills" / "my-skill"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: my-skill\ndescription: d\n---\nX.\n")
    save_settings(Settings(roots=[tmp_path / "code"]), home=tmp_path)

    args = _parse(["--home", str(tmp_path), "serve", "--no-browser"])
    app, *_rest = _build_server_config(args)

    from fastapi.testclient import TestClient
    # base_url must resolve to a host TrustedHostMiddleware allows — the
    # default "testserver" would 400 this request.
    client = TestClient(app, base_url="http://localhost")
    resp = client.get("/api/inventory")
    assert resp.status_code == 200
    names = [i["name"] for i in resp.json()["instances"]]
    assert "my-skill" in names
