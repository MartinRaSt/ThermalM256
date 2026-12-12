import sqlite3

import numpy as np
import pytest

from m256app import db as D
from m256app.roi import Polygon, Rect, Roi


@pytest.fixture
def database(tmp_path):
    d = D.Database(tmp_path / "x.sqlite")
    yield d
    d.close()


def test_roundtrip_image_and_metadata(database, temps):
    iid = database.add_image(temps, "bin", "a", source_path="p", raw=b"xyz", emissivity=0.9,
                             note="n", tags="t1,t2", captured_at="2026-01-01T00:00:00")
    rec = database.get_image(iid)
    assert np.array_equal(rec.temps, temps) and rec.raw == b"xyz"
    assert (rec.emissivity, rec.note, rec.tags, rec.reflected_temp_c) == (0.9, "n", "t1,t2", None)
    assert rec.app_version
    database.update_metadata(iid, name="b", distance_m=2)
    assert database.get_image(iid).name == "b" and database.get_image(iid).distance_m == 2.0
    assert np.array_equal(database.get_temps(iid), temps)
    assert database.schema_version() == len(D.MIGRATIONS)


def test_validation(database, temps):
    with pytest.raises(ValueError):
        database.add_image(temps, "web", "a")
    with pytest.raises(ValueError):
        database.add_image(temps, "csv", "a", bogus=1)
    with pytest.raises(KeyError):
        database.get_image(999)
    with pytest.raises(KeyError):
        database.update_metadata(999, note="x")


def test_corrupted_blob_detected(database, temps):
    iid = database.add_image(temps, "csv", "a")
    database.con.execute("UPDATE images SET temps = ? WHERE id = ?", (b"short", iid))
    with pytest.raises(D.DatabaseError, match="Corrupted"):
        database.get_image(iid)


def test_rois_sync_and_cascade(database, temps):
    iid = database.add_image(temps, "csv", "a")
    a = Roi(Rect(1, 2, 3, 4), "A", "#112233")
    b = Roi(Polygon([(0, 0), (4, 0), (0, 4)]), "B", "#445566")
    database.save_rois(iid, [a, b])
    assert a.id and b.id and a.id != b.id
    a.name, a.shape = "A2", Rect(0, 0, 1, 1)
    c = Roi(Rect(5, 5, 1, 1), "C", "#000000")
    database.save_rois(iid, [a, c])            # b deleted, a updated, c inserted
    got = database.list_rois(iid)
    assert [(r.name, r.shape.kind) for r in got] == [("A2", "rect"), ("C", "rect")]
    assert got[0].shape == Rect(0, 0, 1, 1)
    other = database.add_image(temps, "csv", "o")
    with pytest.raises(D.DatabaseError):
        database.save_rois(other, [a])          # foreign ROI id
    database.add_attachment(iid, "f.png", "image/png", b"123")
    assert database.list_attachments(iid)[0]["data"] == b"123"
    database.delete_image(iid)
    assert database.list_rois(iid) == [] and database.list_attachments(iid) == []
    assert database.con.execute("SELECT COUNT(*) FROM rois").fetchone()[0] == 0


def test_search_and_order(database, temps):
    database.add_image(temps, "csv", "alpha", tags="warm")
    database.add_image(temps, "csv", "beta", note="hotspot")
    assert [r["name"] for r in database.list_images()] == ["beta", "alpha"]
    assert [r["name"] for r in database.list_images("warm")] == ["alpha"]
    assert [r["name"] for r in database.list_images("hotspot")] == ["beta"]


def test_transaction_rolls_back(database, temps):
    with pytest.raises(RuntimeError):
        with database.transaction():
            database.con.execute("INSERT INTO images (name, created_at, source, height, width, temps,"
                                 " app_version) VALUES ('x','t','csv',1,1,x'00000000','v')")
            raise RuntimeError
    assert database.list_images() == []


def test_future_schema_rejected(tmp_path):
    p = tmp_path / "f.sqlite"
    con = sqlite3.connect(p)
    con.execute(f"PRAGMA user_version = {len(D.MIGRATIONS) + 5}")
    con.close()
    with pytest.raises(D.DatabaseError, match="newer"):
        D.Database(p)


def test_reopen_keeps_data(tmp_path, temps):
    d = D.Database(tmp_path / "r.sqlite")
    d.add_image(temps, "csv", "a")
    d.close()
    d2 = D.Database(tmp_path / "r.sqlite")
    assert len(d2.list_images()) == 1
    d2.close()
