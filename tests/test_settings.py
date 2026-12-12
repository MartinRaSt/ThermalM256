import json

import pytest

from m256app.settings import SMTP_FIELDS, SettingsError, UserSettings, resolve_startup_db


def test_remember_recent_and_persist(tmp_path):
    s = UserSettings(tmp_path / "s.json", recent_max=2)
    assert s.last_db() is None and s.recent_dbs() == []
    for n in ("a", "b", "a", "c"):
        (tmp_path / f"{n}.sqlite").touch()
        s.remember_db(tmp_path / f"{n}.sqlite")
    again = UserSettings(tmp_path / "s.json", recent_max=2)
    assert again.last_db().endswith("c.sqlite")
    assert [p[-8:] for p in again.recent_dbs()] == ["c.sqlite", "a.sqlite"]       # capped, deduplicated


def test_smtp_whitelist_never_stores_password(tmp_path):
    s = UserSettings(tmp_path / "s.json", 3)
    with pytest.raises(ValueError, match="password"):
        s.save_smtp({"host": "h", "password": "secret"})
    s.save_smtp({k: "x" for k in SMTP_FIELDS})
    assert "secret" not in (tmp_path / "s.json").read_text()
    assert set(s.smtp()) == set(SMTP_FIELDS)


def test_corrupt_settings_fail_loud(tmp_path):
    p = tmp_path / "s.json"
    p.write_text("{not json")
    with pytest.raises(SettingsError, match="delete"):
        UserSettings(p, 3)
    p.write_text(json.dumps([1]))
    with pytest.raises(SettingsError):
        UserSettings(p, 3)


def test_startup_db_priority_and_missing(cfg, tmp_path):
    s = UserSettings(tmp_path / "s.json", 3)
    assert resolve_startup_db(cfg, s) == (cfg.path("app", "db_path"), None)
    other = tmp_path / "other.sqlite"
    other.touch()
    s.remember_db(other)
    assert resolve_startup_db(cfg, s)[0] == other.resolve()          # settings win over app.db_path
    other.unlink()
    path, warning = resolve_startup_db(cfg, s)
    assert path == cfg.path("app", "db_path") and "not found" in warning
