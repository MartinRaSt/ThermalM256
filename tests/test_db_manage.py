"""Backup, restore, migration and info of the database (no Qt)."""

import sqlite3

import numpy as np
import pytest

from conftest import make_v1_db
from m256app import db as D
from m256app.roi import Rect, Roi


@pytest.fixture
def filled(tmp_path, temps):
    d = D.Database(tmp_path / "live.sqlite")
    iid = d.add_image(temps, "csv", "a", note="n")
    d.save_rois(iid, [Roi(Rect(1, 2, 3, 4), "R", "#112233")])
    d.add_attachment(iid, "f.png", "image/png", b"xx")
    yield d
    d.close()


def test_backup_is_verified_and_consistent(filled, tmp_path, temps):
    target = tmp_path / "bk" / "b.sqlite"
    info = filled.backup(target)
    assert info.counts == {"images": 1, "rois": 1, "attachments": 1} and info.integrity == ["ok"]
    assert not list(target.parent.glob("*.part"))
    copy = D.Database(target)
    assert np.array_equal(copy.get_temps(1), temps)
    copy.close()
    assert filled.get_meta(D.META_LAST_BACKUP) is not None
    assert filled.info()["last_backup"] == filled.get_meta(D.META_LAST_BACKUP)


def test_backup_verification_failure_is_an_error(filled, tmp_path, monkeypatch):
    real = D.inspect_file

    def lying(path):
        info = real(path)
        info.counts = {**info.counts, "images": 99}
        return info
    monkeypatch.setattr(D, "inspect_file", lying)
    target = tmp_path / "b.sqlite"
    with pytest.raises(D.DatabaseError, match="verification failed"):
        filled.backup(target)
    assert not target.exists() and not list(tmp_path.glob("*.part"))


def test_backup_onto_open_db_refused(filled):
    with pytest.raises(D.DatabaseError, match="differ"):
        filled.backup(filled.path)


def test_restore_makes_safety_copy_and_replaces_content(filled, tmp_path, temps):
    bk = tmp_path / "b.sqlite"
    filled.backup(bk)
    filled.add_image(temps, "csv", "later")          # change after the backup
    assert filled.counts()["images"] == 2
    safety = tmp_path / "safety.sqlite"
    info = filled.restore_from(bk, safety)
    assert info.counts["images"] == 1 and filled.counts() == {"images": 1, "rois": 1, "attachments": 1}
    assert D.inspect_file(safety).counts["images"] == 2          # the pre-restore state is kept
    assert filled.list_images()[0]["name"] == "a" and filled.schema_version() == D.app_schema_version()


def test_restore_refuses_corrupt_foreign_and_newer(filled, tmp_path):
    garbage = tmp_path / "g.sqlite"
    garbage.write_bytes(b"this is not a database" * 200)
    foreign = tmp_path / "f.sqlite"
    con = sqlite3.connect(foreign)
    con.execute("CREATE TABLE t (a)")
    con.commit()
    con.close()
    newer = tmp_path / "n.sqlite"
    filled.backup(newer)
    con = sqlite3.connect(newer)
    con.execute(f"PRAGMA user_version = {D.app_schema_version() + 1}")
    con.close()
    for bad, msg in ((garbage, "not a readable"), (foreign, "not an M256"), (newer, "newer"),
                     (tmp_path / "missing.sqlite", "not found")):
        with pytest.raises(D.DatabaseError, match=msg):
            filled.restore_from(bad, tmp_path / "safety.sqlite")
    assert not (tmp_path / "safety.sqlite").exists()              # refused before anything was touched
    assert filled.counts()["images"] == 1


def test_restore_refuses_truncated_backup(filled, tmp_path):
    bk = tmp_path / "b.sqlite"
    filled.backup(bk)
    data = bk.read_bytes()
    bk.write_bytes(data[:len(data) // 2])
    with pytest.raises(D.DatabaseError):
        filled.restore_from(bk, tmp_path / "safety.sqlite")
    assert filled.counts()["images"] == 1


def test_migration_v1_to_v2_keeps_data_and_makes_backup(tmp_path, temps):
    p = tmp_path / "old.sqlite"
    make_v1_db(p, temps)
    d = D.Database(p)
    assert d.schema_version() == D.app_schema_version() == 2
    assert d.counts() == {"images": 1, "rois": 1, "attachments": 1}
    rec = d.get_image(1)
    assert rec.name == "old image" and rec.note == "keep me" and np.array_equal(rec.temps, temps)
    assert d.list_rois(1)[0].shape == Rect(1, 2, 3, 4) and d.list_attachments(1)[0]["data"] == b"\x01\x02"
    assert d.get_meta("nothing") is None
    d.set_meta("k", "v")
    assert d.get_meta("k") == "v"
    d.close()
    backups = list(tmp_path.glob("old.pre_v1_*.sqlite"))
    assert len(backups) == 1
    old = D.inspect_file(backups[0])
    assert old.schema_version == 1 and old.counts == {"images": 1, "rois": 1, "attachments": 1}
    D.Database(p).close()                                   # reopening does not migrate or back up again
    assert len(list(tmp_path.glob("old.pre_v*.sqlite"))) == 1


def test_new_database_gets_no_pre_migration_backup(tmp_path):
    D.Database(tmp_path / "new.sqlite").close()
    assert list(tmp_path.glob("*.pre_v*")) == []


def test_failed_migration_rolls_back_and_keeps_original(tmp_path, temps, monkeypatch):
    p = tmp_path / "old.sqlite"
    make_v1_db(p, temps)
    before = p.read_bytes()
    broken = D.MIGRATIONS + ["CREATE TABLE half_done (a); INSERT INTO no_such_table VALUES (1);"]
    monkeypatch.setattr(D, "MIGRATIONS", broken)
    with pytest.raises(D.DatabaseError, match="left unchanged"):
        D.Database(p)
    assert p.read_bytes() == before                         # not even the v1 -> v2 step survived
    con = sqlite3.connect(p)
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert con.execute("PRAGMA user_version").fetchone()[0] == 1
    con.close()
    assert "half_done" not in tables and "meta" not in tables
    assert len(list(tmp_path.glob("old.pre_v1_*.sqlite"))) == 1     # the safety backup exists


def test_garbage_file_is_a_database_error_and_not_locked(tmp_path):
    p = tmp_path / "g.sqlite"
    p.write_bytes(b"garbage" * 500)
    with pytest.raises(D.DatabaseError):
        D.Database(p)
    p.unlink()                                              # would fail on Windows if the handle leaked


def test_info(filled):
    i = filled.info()
    assert i["schema_version"] == i["app_schema_version"] == 2
    assert i["counts"] == {"images": 1, "rois": 1, "attachments": 1}
    assert i["size_bytes"] > 0 and i["sqlite_version"] and i["last_backup"] is None
