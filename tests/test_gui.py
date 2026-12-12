"""Offscreen GUI smoke tests (QT_QPA_PLATFORM=offscreen)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from m256app import exporters
from m256app import roi as R
from m256app.gui.about import AboutDialog
from m256app.gui.main_window import MainWindow
from conftest import SAMPLE_BIN, SAMPLE_CSV


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(qapp, cfg, monkeypatch):
    # dialogs must never block a test; unexpected error dialogs fail it
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Discard)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.Ok)

    def fail(*a, **k):
        raise AssertionError(f"unexpected error dialog: {a[1:]}")
    monkeypatch.setattr(QMessageBox, "critical", fail)
    w = MainWindow(cfg)
    w.show()
    qapp.processEvents()
    yield w
    w.dirty = False
    w.close()


def test_load_draw_move_stats_save_export(win, tmp_path):
    done, errors = win.import_files([SAMPLE_BIN])
    assert (done, errors) == (1, [])
    assert win.cur.id is not None and win.view.temps.shape == (192, 256)
    assert win.browser.list.count() == 1

    rect = win.add_roi_shape(R.Rect(10, 20, 30, 40))
    win.add_roi_shape(R.Polygon([(100, 50), (160, 50), (160, 100), (130, 80), (100, 100)]))
    assert len(win.rois) == 2 and win.table.rowCount() == 3
    expected = R.roi_stats(win.cur.temps, rect)["mean"]
    assert win.table.item(1, 7).text() == f"{expected:.2f}"

    # move the rectangle through the item API: statistics must follow
    win.view.item_for(rect).set_shape(R.Rect(50, 60, 30, 40))
    moved = R.roi_stats(win.cur.temps, rect)["mean"]
    assert win.table.item(1, 7).text() == f"{moved:.2f}" and moved != expected
    assert win.dirty

    # save, switch to another image and back: ROIs persist
    assert win.save() and not win.dirty
    bin_id = win.cur.id
    done, _ = win.import_files([SAMPLE_CSV])
    assert done == 1 and win.cur.source == "csv" and win.rois == []
    win.show_image(bin_id)
    assert [r.name for r in win.rois] == ["ROI 1", "ROI 2"]
    assert win.rois[0].shape == R.Rect(50, 60, 30, 40)

    out = tmp_path / "exp"
    n = win.run_export([win.cur.id], out, exporters.ExportOptions())
    assert n >= 6 and (out / "rois_all.csv").is_file()


def test_mouse_draw_drag_copy_paste_delete(win, qapp):
    win.import_files([SAMPLE_BIN])
    win.view.set_zoom(2.0)
    qapp.processEvents()
    vp = win.view.viewport()

    def at(x, y):
        return win.view.mapFromScene(QPointF(x, y))

    win.view.set_tool("rect")
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, at(20, 20))
    QTest.mouseMove(vp, at(60, 50))
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, at(60, 50))
    assert len(win.rois) == 1
    r = win.rois[0].shape
    assert (r.x, r.y, r.w, r.h) == pytest.approx((20, 20, 40, 30), abs=1.0)

    win.view.set_tool("polygon")
    for p in ((100, 100), (140, 100), (120, 140)):
        QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, at(*p))
    QTest.mouseDClick(vp, Qt.LeftButton, Qt.NoModifier, at(120, 140))
    assert len(win.rois) == 2 and win.rois[1].shape.kind == "polygon"

    win.view.set_tool("select")
    before = win.rois[0].shape
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, at(40, 35))
    QTest.mouseMove(vp, at(50, 45))
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, at(50, 45))
    after = win.rois[0].shape
    assert after.x == pytest.approx(before.x + 10, abs=1.0) and after.y == pytest.approx(before.y + 10, abs=1.0)

    win.view.select_rois([win.rois[0]])
    win.copy_rois()
    win.paste_rois()
    assert len(win.rois) == 3 and win.rois[2].name.endswith("copy")
    win.view.select_rois([win.rois[2]])
    win.delete_selected_rois()
    assert len(win.rois) == 2


def test_rect_handle_resize_and_polygon_vertex_edit(win):
    win.import_files([SAMPLE_BIN])
    rect = win.add_roi_shape(R.Rect(10, 10, 20, 20))
    win.view.item_for(rect).drag_handle(4, QPointF(50, 60))      # bottom-right corner
    assert rect.shape == R.Rect(10, 10, 40, 50)
    win.view.item_for(rect).drag_handle(4, QPointF(9999, 9999))  # clamped to the image
    assert (rect.shape.x + rect.shape.w, rect.shape.y + rect.shape.h) == (256, 192)
    poly = win.add_roi_shape(R.Polygon([(100, 50), (160, 50), (130, 100)]))
    item = win.view.item_for(poly)
    item.remove_vertex(0)                                        # a triangle keeps its 3 vertices
    assert len(poly.shape.points) == 3


def test_zoom_and_crosshair_signal(win):
    win.import_files([SAMPLE_BIN])
    z0 = win.view.zoom()
    win.view.zoom_in()
    assert win.view.zoom() > z0
    win.view.one_to_one()
    assert win.view.zoom() == pytest.approx(1.0)
    win.view.fit()
    assert win.view.zoom() > 0
    win.view.set_zoom(2.0)
    seen = []
    win.view.cursorMoved.connect(seen.append)
    QTest.mouseMove(win.view.viewport(), win.view.mapFromScene(QPointF(10.5, 20.5)))
    assert seen and seen[-1][:2] == (10, 20)
    assert seen[-1][2] == pytest.approx(float(win.cur.temps[20, 10]))
    assert win.view.grab().width() > 0       # foreground (crosshair) painting works


def test_display_panel_manual_range(win):
    win.import_files([SAMPLE_BIN])
    win.display.manual.setChecked(True)
    assert (win.display.vmin.value(), win.display.vmax.value()) == pytest.approx(
        (float(win.cur.temps.min()), float(win.cur.temps.max())), abs=0.06)
    win.display.vmin.setValue(win.display.vmax.value() + 5)
    assert win.display.vmin.value() <= win.display.vmax.value()


def test_invalid_metadata_is_reported(win, monkeypatch):
    win.import_files([SAMPLE_BIN])
    win.meta.floats["emissivity"].setText("abc")
    seen = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: seen.append(a[2]))
    assert win.save() is False and "not a number" in seen[0]
    win.meta.floats["emissivity"].setText("0.9")
    win.meta.note.setPlainText("hello")
    assert win.save()
    rec = win.db.get_image(win.cur.id)
    assert rec.note == "hello" and rec.emissivity == 0.9


def test_import_errors_summarised(win, monkeypatch, tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("1,2\n")
    seen = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: seen.append(a[2]))
    done, errors = win.import_files([bad, SAMPLE_CSV])
    assert done == 1 and len(errors) == 1 and "bad.csv" in seen[0]


def test_rename_delete(win, monkeypatch):
    win.import_files([SAMPLE_BIN])
    iid = win.cur.id
    monkeypatch.setattr("m256app.gui.main_window.QInputDialog.getText", lambda *a, **k: ("renamed", True))
    win.rename_image(iid)
    assert win.db.get_image(iid).name == "renamed"
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    win.delete_images([iid])
    assert win.cur is None and win.browser.list.count() == 0


def test_frozen_frame_is_saved_as_capture(win):
    """Camera code path without hardware: an unsaved frame is stored as a camera image."""
    from m256app.db import ImageRecord
    win.import_files([SAMPLE_BIN])
    temps = win.cur.temps.copy()
    rec = ImageRecord(None, "", "t", None, "camera", None, temps, SAMPLE_BIN.read_bytes(), None, None, None,
                      None, "", "", "")
    win._set_current(rec, [])
    win.add_roi_shape(R.Rect(0, 0, 10, 10))
    assert win.save() and win.cur.id is not None and win.cur.source == "camera"
    saved = win.db.get_image(win.cur.id)
    assert saved.raw == SAMPLE_BIN.read_bytes() and saved.name.startswith("M256 ")
    assert len(win.db.list_rois(saved.id)) == 1


def test_about_dialog_opens(win, qapp):
    dlg = AboutDialog(win.cfg, win.db, win)
    dlg.show()
    qapp.processEvents()
    assert dlg.isVisible()
    dlg.close()


class FakeCap:
    """Stands in for cv2.VideoCapture: always returns the sample raw frame."""

    def read(self):
        import numpy as np
        return True, np.frombuffer(SAMPLE_BIN.read_bytes(), np.uint8).reshape(1, -1)

    def release(self):
        pass


def _wait_for(cond, qapp, timeout_ms=5000, step_ms=20):
    waited = 0
    while not cond() and waited < timeout_ms:
        QTest.qWait(step_ms)
        waited += step_ms
    assert cond(), "condition not reached"


def test_live_camera_with_fake_device_and_capture(win, qapp, monkeypatch):
    monkeypatch.setattr("m256app.camera.open_camera", lambda index: (FakeCap(), "FAKE"))
    win.connect_camera()
    _wait_for(lambda: win.cur is not None, qapp)
    assert win.cur.id is None and win.cur.raw == SAMPLE_BIN.read_bytes()
    win.add_roi_shape(R.Rect(5, 5, 20, 20))                 # drawn in live mode
    assert win.save()                                        # capture keeps streaming
    assert win.camera is not None and win.cur.id is None
    rows = win.db.list_images()
    assert len(rows) == 1 and rows[0]["source"] == "camera"
    assert len(win.db.list_rois(rows[0]["id"])) == 1         # live ROI carried over to the capture
    win.disconnect_camera()
    assert win.camera is None


def test_camera_failure_shows_dialog(win, qapp, monkeypatch):
    def boom(index):
        raise RuntimeError("No M256 camera found at index 9")
    shown = []
    monkeypatch.setattr("m256app.camera.open_camera", boom)
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: shown.append(a[2]))
    win.connect_camera()
    _wait_for(lambda: shown, qapp)
    assert "No M256 camera" in shown[0] and win.camera is None


def test_toolbar_actions_have_icons(win):
    from PySide6.QtWidgets import QToolBar
    tb = win.findChild(QToolBar)
    acts = [a for a in tb.actions() if not a.isSeparator() and a.text()]
    assert len(acts) >= 15
    missing = [a.text() for a in acts if a.icon().isNull()]
    assert not missing, f"toolbar actions without icon: {missing}"


def test_toolbar_palette_combo_synced_with_display_tab(win):
    combo, tab = win.combo_palette, win.display.combo
    assert combo.count() == tab.count() > 1
    combo.setCurrentIndex(1)
    assert tab.currentIndex() == 1
    tab.setCurrentIndex(0)
    assert combo.currentIndex() == 0


def test_roi_label_background_behind_text(win):
    from PySide6.QtWidgets import QGraphicsItem
    from m256app.gui.roi_items import RoiItem
    win.import_files([SAMPLE_BIN])
    roi = win.add_roi_shape(R.Rect(10, 20, 30, 40))
    items = [i for i in win.view.scene().items() if isinstance(i, RoiItem)]
    assert len(items) == 1 and win.view.item_for(roi) is items[0]
    for it in items:
        assert it.label_bg.flags() & QGraphicsItem.ItemStacksBehindParent
