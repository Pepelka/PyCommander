from pycommander.config import AppConfig, DEFAULTS


def test_config_defaults(tmp_path, monkeypatch):
    """Defaults must not depend on the developer's real %APPDATA% settings."""
    from pycommander import config as cfg_mod

    monkeypatch.setattr(cfg_mod, "config_dir", lambda: tmp_path)
    c = AppConfig()
    assert c.get("show_hidden") == DEFAULTS["show_hidden"]


def test_config_roundtrip(tmp_path, monkeypatch):
    from pycommander import config as cfg_mod

    monkeypatch.setattr(cfg_mod, "config_dir", lambda: tmp_path)
    c = AppConfig()
    c.set("bookmarks", ["/tmp/a"])
    c.flush()
    c2 = AppConfig()
    assert c2.get("bookmarks") == ["/tmp/a"]


def test_dead_config_keys_removed():
    for key in ("column_widths", "open_with_recent"):
        assert key not in DEFAULTS
