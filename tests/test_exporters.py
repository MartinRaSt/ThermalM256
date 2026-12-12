import csv
import json

import cv2
import numpy as np
import pytest

from m256app import exporters as E
from m256app import importers as I
from m256app.db import Database
from m256app.roi import Polygon, Rect, Roi, roi_stats


@pytest.fixture
def setup(cfg, tmp_path):
    t = np.arange(192 * 256, dtype=np.float32).reshape(192, 256) / 1000.0 + 20
    db = Database(tmp_path / "e.sqlite")
    iid = db.add_image(t, "bin", "My image/1", raw=b"\x01\x02", emissivity=0.95, note="n", tags="a,b",
                       captured_at="2026-01-02T03:04:05")
    rois = [Roi(Rect(10, 20, 30, 40), "box", "#E69F00"),
            Roi(Polygon([(100, 50), (160, 50), (130, 120)]), "tri", "#56B4E9")]
    db.save_rois(iid, rois)
    db.add_attachment(iid, "photo.png", "image/png", b"PNGDATA")
    rec = db.get_image(iid)
    disp = E.Display("Inferno", "COLORMAP_INFERNO", 20.0, 70.0)
    item = E.ExportItem(rec, rois, db.list_attachments(iid), disp)
    yield cfg, db, rec, item, disp
    db.close()


def test_safe_name():
    assert E.safe_name("My image/1") == "My_image_1" and E.safe_name("///") == "unnamed"


def test_export_files_and_contents(setup, tmp_path):
    cfg, db, rec, item, disp = setup
    out = tmp_path / "out"
    files = E.export_items([item], E.ExportOptions(clean=True, pixels=True), cfg["export"], out)
    names = sorted(p.name for p in files)
    pre = f"{rec.id}_My_image_1"
    assert names == sorted([f"{pre}_matrix.csv", f"{pre}_view.png", f"{pre}_view_clean.png",
                            f"{pre}_rois.csv", f"{pre}_roi_box_pixels.csv", f"{pre}_roi_tri_pixels.csv",
                            f"{pre}.json", f"{pre}.bin", f"{pre}_attachment_photo.png", "rois_all.csv"])
    assert all((out / n).is_file() for n in names)
    assert (out / f"{pre}.bin").read_bytes() == b"\x01\x02"
    m = np.loadtxt(out / f"{pre}_matrix.csv", delimiter=",")
    assert np.abs(m - rec.temps).max() <= 0.0005
    rows = list(csv.DictReader(open(out / f"{pre}_rois.csv", encoding="utf-8")))
    assert [r["roi_name"] for r in rows] == ["FULL", "box", "tri"]
    st = roi_stats(rec.temps, item.rois[0])
    assert int(rows[1]["n_pixels"]) == st["n_pixels"] == 30 * 40
    assert float(rows[1]["mean"]) == pytest.approx(st["mean"], abs=1e-3)
    assert rows[1]["emissivity"] == "0.95" and rows[1]["tags"] == "a,b"
    pix = list(csv.reader(open(out / f"{pre}_roi_box_pixels.csv", encoding="utf-8")))
    assert len(pix) == 1 + 1200 and pix[0] == ["x", "y", "temperature_c"]
    assert len(list(csv.DictReader(open(out / "rois_all.csv", encoding="utf-8")))) == 3


def test_png_size_overlay_and_colorbar(setup, tmp_path):
    cfg, db, rec, item, disp = setup
    e = cfg["export"]
    plain = E.render_view(rec.temps, disp, [], False, False, e)
    assert plain.shape == (192 * e["upscale"], 256 * e["upscale"], 3)
    bar = E.render_view(rec.temps, disp, [], False, True, e)
    assert bar.shape[1] == plain.shape[1] + e["colorbar_gap_px"] + e["colorbar_width_px"] + e["colorbar_label_px"]
    ov = E.render_view(rec.temps, disp, item.rois, True, False, e)
    assert (ov != plain).any() and ov.shape == plain.shape
    # displayed palette: plain pixel equals the colorized value at the nearest-neighbour upscale
    from m256app import palette
    exp = palette.colorize(rec.temps, palette.colormap_code("COLORMAP_INFERNO"), 20.0, 70.0)
    assert np.array_equal(plain[0, 0], exp[0, 0][::-1])


def test_roundtrip_via_png_sidecar(setup, tmp_path):
    cfg, db, rec, item, disp = setup
    out = tmp_path / "rt"
    E.export_items([item], E.ExportOptions(), cfg["export"], out)
    png = out / f"{rec.id}_My_image_1_view.png"
    assert cv2.imread(str(png)) is not None
    imp = I.import_path(png)
    assert imp.source == "png" and imp.name == "My image/1"
    assert np.abs(imp.temps - rec.temps).max() <= 0.0005
    assert [(r.name, r.shape.kind, r.color) for r in imp.rois] == [("box", "rect", "#E69F00"),
                                                                    ("tri", "polygon", "#56B4E9")]
    assert imp.rois[0].shape == Rect(10, 20, 30, 40)
    assert imp.metadata["emissivity"] == 0.95 and imp.metadata["tags"] == "a,b"
    doc = json.loads((out / f"{rec.id}_My_image_1.json").read_text())
    assert doc["display"] == {"colormap": "Inferno", "vmin": 20.0, "vmax": 70.0}


def test_unsaved_image_rejected(setup, tmp_path):
    cfg, db, rec, item, disp = setup
    rec.id = None
    with pytest.raises(ValueError):
        E.export_items([E.ExportItem(rec, [], [], disp)], E.ExportOptions(), cfg["export"], tmp_path)
