"""Main window: wires browser, thermal view, panels, camera, database, import and export."""

import logging
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QInputDialog, QLabel, QMainWindow, QMessageBox,
                               QSpinBox, QSplitter, QTabWidget, QToolBar, QWidget)

from .. import exporters, importers, palette
from ..camera import CameraWorker
from ..db import Database, DatabaseError, ImageRecord, now_iso
from ..roi import Roi, full_stats, roi_stats, translate_within
from ..version import APP_NAME
from .about import AboutDialog
from .browser import ImageBrowser
from .export_dialog import ExportDialog
from .panels import DisplayPanel, MetadataPanel, RoiTable
from .thermal_view import ColorbarWidget, ThermalView

log = logging.getLogger("m256app.gui")
STAMP_FORMAT = "%Y%m%d-%H%M%S"
IMPORT_FILTER = "Thermal data (*.csv *.bin *.png *.jpg *.jpeg);;All files (*)"
STATUS_MS = 4000          # duration of transient status bar messages
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg")


class MainWindow(QMainWindow):
    def __init__(self, cfg, db=None):
        super().__init__()
        self.cfg = cfg
        self.db = db or Database(cfg.path("app", "db_path"))
        self.cur = None           # ImageRecord shown (id None = unsaved camera frame)
        self.rois = []
        self.dirty = False
        self.camera = None
        self._clip, self._clip_token, self._token = [], None, 0
        self._syncing = False
        self._build_ui()
        self.browser.refresh()
        self._update_title()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        a = self.cfg["app"]
        self.resize(a["window_width"], a["window_height"])
        self.setAcceptDrops(True)
        self.view = ThermalView(self.cfg)
        self.colorbar = ColorbarWidget(self.cfg)
        self.browser = ImageBrowser(self.cfg, self.db)
        self.table = RoiTable(self.cfg)
        self.meta = MetadataPanel()
        self.display = DisplayPanel(self.cfg)
        tabs = QTabWidget()
        tabs.addTab(self.table, "ROIs")
        tabs.addTab(self.meta, "Metadata")
        tabs.addTab(self.display, "Display")
        center = QWidget()
        lay = QHBoxLayout(center)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.view, 1)
        lay.addWidget(self.colorbar)
        split = QSplitter()
        split.addWidget(self.browser)
        split.addWidget(center)
        split.addWidget(tabs)
        split.setStretchFactor(1, 1)
        split.setSizes([a["left_panel_width"],
                        a["window_width"] - a["left_panel_width"] - a["right_panel_width"],
                        a["right_panel_width"]])
        self.setCentralWidget(split)
        self.lbl_pixel, self.lbl_zoom = QLabel(), QLabel("Zoom -")
        self.statusBar().addPermanentWidget(self.lbl_pixel)
        self.statusBar().addPermanentWidget(self.lbl_zoom)
        self._build_actions()
        self._build_menus()
        self._build_toolbar()
        self.view.cursorMoved.connect(self._on_cursor)
        self.view.zoomChanged.connect(lambda z: self.lbl_zoom.setText(f"Zoom {z * 100:.0f}%"))
        self.view.roiDrawn.connect(self._on_roi_drawn)
        self.view.roiEdited.connect(self._on_roi_edited)
        self.view.roiSelectionChanged.connect(self._on_view_selection)
        self.table.roisSelected.connect(self._on_table_selection)
        self.table.nameEdited.connect(self._on_name_edited)
        self.table.colorEdited.connect(self._on_color_edited)
        self.table.exportToggled.connect(lambda roi, on: setattr(roi, "export", on))
        self.meta.changed.connect(self._mark_dirty)
        self.display.changed.connect(self._render)
        self.browser.imageSelected.connect(self.show_image)
        self.browser.renameRequested.connect(self.rename_image)
        self.browser.deleteRequested.connect(self.delete_images)
        self.browser.exportRequested.connect(self.export_images)

    def _act(self, text, slot, shortcut=None, checkable=False, view_scoped=False):
        act = QAction(text, self)
        if shortcut:
            keys = [shortcut] if isinstance(shortcut, str) else shortcut
            act.setShortcuts([QKeySequence(k) for k in keys])
        if view_scoped:   # shortcut active only while the thermal view has focus (keeps text editing intact)
            act.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            self.view.addAction(act)
        act.setCheckable(checkable)
        act.triggered.connect(slot)
        return act

    def _build_actions(self):
        self.act_import = self._act("Import...", self.import_dialog, "Ctrl+O")
        self.act_export = self._act("Export...", lambda: self.export_images(None), "Ctrl+E")
        self.act_save = self._act("Save", self.save, "Ctrl+S")
        self.act_quit = self._act("Quit", self.close, "Ctrl+Q")
        self.act_copy = self._act("Copy ROIs", self.copy_rois, "Ctrl+C", view_scoped=True)
        self.act_paste = self._act("Paste ROIs", self.paste_rois, "Ctrl+V", view_scoped=True)
        self.act_delete = self._act("Delete ROIs", self.delete_selected_rois, "Delete", view_scoped=True)
        self.act_all = self._act("Select all ROIs", lambda: self.view.select_all(), "Ctrl+A", view_scoped=True)
        self.act_zin = self._act("Zoom in", lambda: self.view.zoom_in(), ["Ctrl+=", "Ctrl++"])
        self.act_zout = self._act("Zoom out", lambda: self.view.zoom_out(), "Ctrl+-")
        self.act_fit = self._act("Fit to window", lambda: self.view.fit(), "Ctrl+0")
        self.act_1to1 = self._act("Zoom 1:1", lambda: self.view.one_to_one(), "Ctrl+1")
        self.tool_group = QActionGroup(self)
        self.tool_actions = {}
        for tool, text, key in (("select", "Select / Edit", "V"), ("pan", "Pan (hand)", "H"),
                                ("rect", "Rectangle", "R"), ("polygon", "Polygon", "P")):
            act = self._act(text, lambda _=False, t=tool: self.view.set_tool(t), key, checkable=True,
                            view_scoped=True)
            self.tool_group.addAction(act)
            self.tool_actions[tool] = act
        self.tool_actions["select"].setChecked(True)
        self.act_connect = self._act("Connect camera", self.toggle_camera, "Ctrl+K")
        self.act_freeze = self._act("Freeze", lambda: None, "F", checkable=True, view_scoped=True)
        self.act_capture = self._act("Capture to DB", self.save, "Ctrl+Return")
        self.act_about = self._act("About", lambda: AboutDialog(self.cfg, self).exec())

    def _build_menus(self):
        mb = self.menuBar()
        menu = mb.addMenu("&File")
        for act in (self.act_import, self.act_export, self.act_save):
            menu.addAction(act)
        menu.addSeparator()
        menu.addAction(self.act_quit)
        menu = mb.addMenu("&Edit")
        for act in (self.act_copy, self.act_paste, self.act_delete, self.act_all):
            menu.addAction(act)
        menu = mb.addMenu("&View")
        for act in (self.act_zin, self.act_zout, self.act_fit, self.act_1to1):
            menu.addAction(act)
        menu = mb.addMenu("&Tools")
        for act in self.tool_actions.values():
            menu.addAction(act)
        menu = mb.addMenu("&Camera")
        for act in (self.act_connect, self.act_freeze, self.act_capture):
            menu.addAction(act)
        mb.addMenu("&Help").addAction(self.act_about)

    def _build_toolbar(self):
        tb = QToolBar("Main")
        tb.setMovable(False)
        self.addToolBar(tb)
        for act in self.tool_actions.values():
            tb.addAction(act)
        tb.addSeparator()
        for act in (self.act_zin, self.act_zout, self.act_fit, self.act_1to1):
            tb.addAction(act)
        tb.addSeparator()
        tb.addWidget(QLabel(" Camera index "))
        self.spin_index = QSpinBox()
        self.spin_index.setRange(0, self.cfg["camera"]["max_index"])
        self.spin_index.setValue(self.cfg["camera"]["default_index"])
        tb.addWidget(self.spin_index)
        for act in (self.act_connect, self.act_freeze, self.act_capture):
            tb.addAction(act)

    # ------------------------------------------------------------ helpers
    def _error(self, title, exc):
        expected = isinstance(exc, (importers.ImportFailure, ValueError))
        log.error("%s: %s", title, exc, exc_info=not expected)
        QMessageBox.critical(self, title, str(exc))

    def _mark_dirty(self):
        self.dirty = True
        self._update_title()

    def _update_title(self):
        name = self.cur.name if self.cur is not None and self.cur.name else ""
        self.setWindowTitle(APP_NAME + (f" - {name}" if name else "") + (" *" if self.dirty else ""))

    def _on_cursor(self, px):
        self.lbl_pixel.setText("" if px is None else f"Pixel ({px[0]}, {px[1]}): {px[2]:.2f} C")

    # ------------------------------------------------------------ rendering
    def _render(self):
        """Redraw the image with the current display settings and refresh statistics."""
        if self.cur is not None:
            self._draw()
            self._update_stats()

    def _draw(self):
        disp = self.display.resolve(self.cur.temps)
        rgb = palette.colorize(self.cur.temps, palette.colormap_code(disp.cmap_constant),
                               disp.vmin, disp.vmax)
        self.view.set_frame(rgb, self.cur.temps)
        self.colorbar.set_scale(disp.cmap_constant, disp.vmin, disp.vmax)

    def _update_stats(self):
        if self.cur is None:
            return
        stats = {r: roi_stats(self.cur.temps, r) for r in self.rois}
        self.table.update_stats(stats, full_stats(self.cur.temps))
        dec = self.cfg["display"]["stats_decimals"]
        self.view.set_labels({r: (f"{r.name} {s['mean']:.{dec}f}" if s["n_pixels"] else f"{r.name} (empty)")
                              for r, s in stats.items()})

    def _set_current(self, rec, rois):
        """Make `rec` (or nothing) the shown image with the given ROI list; clears the dirty flag."""
        self.cur, self.rois, self.dirty = rec, rois, False
        self._token += 1
        self.meta.set_record(rec)
        self.table.set_rois(rois)
        if rec is None:
            self.view.clear_image()
        else:
            self.view.set_rois([])
            self._draw()
            self.view.set_rois(rois)
            self._update_stats()
        self._update_title()

    # ------------------------------------------------------------ switching images
    def _leave_current(self):
        """Auto-save / confirm before replacing the current image. False = cancelled."""
        if self.cur is None:
            return True
        if self.cur.id is not None:
            if self.dirty:
                try:
                    self._save_existing()
                except (ValueError, DatabaseError, KeyError, OSError) as exc:
                    self._error("Save", exc)
                    return False
            return True
        if self.camera is not None:
            return True      # live frames are not kept
        choice = QMessageBox.question(self, "Unsaved frame", "Save the frozen camera frame to the database?",
                                      QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if choice == QMessageBox.Cancel:
            return False
        return self.save() if choice == QMessageBox.Save else True

    def show_image(self, image_id):
        if self.cur is not None and self.cur.id == image_id:
            return
        if not self._leave_current():
            if self.cur is not None and self.cur.id is not None:
                self.browser.select(self.cur.id)
            return
        self.disconnect_camera()
        try:
            rec = self.db.get_image(image_id)
            rois = self.db.list_rois(image_id)
        except (DatabaseError, KeyError, ValueError) as exc:
            self._error("Open image", exc)
            return
        self._set_current(rec, rois)
        self.browser.select(image_id)

    # ------------------------------------------------------------ save
    def _save_existing(self):
        meta = self.meta.get()
        if not meta["name"]:
            raise ValueError("Image name must not be empty")
        self.db.update_metadata(self.cur.id, **meta)
        for k, v in meta.items():
            setattr(self.cur, k, v)
        self.db.save_rois(self.cur.id, self.rois)
        self.dirty = False
        self.browser.invalidate_thumbnail(self.cur.id)
        self.browser.refresh()
        self._update_title()

    def save(self):
        """Save changes of a stored image, or capture the current camera frame as a new image."""
        if self.cur is None:
            QMessageBox.information(self, "Save", "There is nothing to save.")
            return False
        try:
            if self.cur.id is not None:
                self._save_existing()
                self.statusBar().showMessage(f"Saved image {self.cur.id}.", STATUS_MS)
                return True
            meta = self.meta.get()
            name = meta.pop("name") or (f"{self.cfg['camera']['capture_name_prefix']} "
                                        f"{datetime.now().strftime(STAMP_FORMAT)}")
            meta["captured_at"] = meta["captured_at"] or now_iso()
            new_id = self.db.add_image(self.cur.temps, "camera", name, raw=self.cur.raw, **meta)
            live = self.camera is not None
            rois = [r.copy() for r in self.rois] if live else self.rois
            self.db.save_rois(new_id, rois)
            self.browser.refresh()
            self.statusBar().showMessage(f"Captured image {new_id} ({name}).", STATUS_MS)
            if not live:
                self._set_current(self.db.get_image(new_id), rois)
                self.browser.select(new_id)
            return True
        except (ValueError, DatabaseError, KeyError, OSError) as exc:
            self._error("Save", exc)
            return False

    # ------------------------------------------------------------ ROI handling
    def _new_roi_name(self):
        prefix, taken, k = self.cfg["roi"]["name_prefix"], {r.name for r in self.rois}, 1
        while f"{prefix} {k}" in taken:
            k += 1
        return f"{prefix} {k}"

    def _add_roi(self, roi):
        self.rois.append(roi)
        self.view.add_roi(roi)
        self.table.set_rois(self.rois)
        self._mark_dirty()
        self._update_stats()

    def _on_roi_drawn(self, shape):
        if self.cur is None:
            return
        pal = self.cfg["roi"]["palette"]
        roi = Roi(shape, self._new_roi_name(), pal[len(self.rois) % len(pal)])
        self._add_roi(roi)
        self.view.select_rois([roi])
        self.table.select_rois([roi])

    def add_roi_shape(self, shape):
        """Programmatic equivalent of drawing a ROI (used by tests and scripting)."""
        self._on_roi_drawn(shape)
        return self.rois[-1]

    def _on_roi_edited(self, roi):
        self._mark_dirty()
        self._update_stats()

    def _sync_selection(self, target_select, rois):
        if not self._syncing:
            self._syncing = True
            target_select(rois)
            self._syncing = False

    def _on_view_selection(self, rois):
        self._sync_selection(self.table.select_rois, rois)

    def _on_table_selection(self, rois):
        self._sync_selection(self.view.select_rois, rois)

    def _on_name_edited(self, roi, name):
        roi.name = name.strip() or roi.name
        self._mark_dirty()
        self._update_stats()

    def _on_color_edited(self, roi, color):
        roi.color = color
        self.view.refresh_roi_style(roi)
        self._mark_dirty()

    def delete_selected_rois(self):
        doomed = self.view.selected_rois()
        if not doomed:
            return
        self.view.remove_rois(doomed)
        self.rois = [r for r in self.rois if r not in doomed]
        self.table.set_rois(self.rois)
        self._mark_dirty()
        self._update_stats()

    def copy_rois(self):
        sel = self.view.selected_rois()
        if sel:
            self._clip, self._clip_token = [r.copy() for r in sel], self._token
            self.statusBar().showMessage(f"Copied {len(sel)} ROI(s).", STATUS_MS)

    def paste_rois(self):
        if self.cur is None or not self._clip:
            return
        h, w = self.cur.temps.shape
        off = self.cfg["roi"]["paste_offset_px"] if self._clip_token == self._token else 0.0
        new = []
        for src in self._clip:
            roi = src.copy()
            roi.shape = translate_within(roi.shape, off, off, w, h).clamped(w, h)
            names = {r.name for r in self.rois}
            while roi.name in names:
                roi.name += " copy"
            self._add_roi(roi)
            new.append(roi)
        self.view.select_rois(new)
        self.table.select_rois(new)

    # ------------------------------------------------------------ camera
    def toggle_camera(self):
        if self.camera is not None:
            self.disconnect_camera()
        else:
            self.connect_camera()

    def connect_camera(self):
        if not self._leave_current():
            return
        self._set_current(None, [])
        self.browser.clear_selection()
        self.camera = CameraWorker(self.spin_index.value(), self.cfg["camera"]["poll_interval_ms"], self)
        self.camera.opened.connect(lambda b: self.statusBar().showMessage(
            f"Camera {self.spin_index.value()} connected ({b}).", STATUS_MS))
        self.camera.failed.connect(self._camera_failed)
        self.camera.frameReady.connect(self._on_frame)
        self.camera.start()
        self.act_connect.setText("Disconnect camera")
        self.statusBar().showMessage("Connecting to the camera...")

    def disconnect_camera(self):
        cam, self.camera = self.camera, None
        if cam is None:
            return
        cam.stop()
        if not cam.wait(self.cfg["camera"]["stop_timeout_ms"]):
            log.error("Camera thread did not stop in time")
        self.act_connect.setText("Connect camera")
        self.act_freeze.setChecked(False)

    def _camera_failed(self, message):
        self.disconnect_camera()
        QMessageBox.critical(self, "Camera", message)

    def _on_frame(self):
        if self.camera is None or self.act_freeze.isChecked():
            return
        frame = self.camera.take()
        if frame is None:
            return
        temps, raw = frame
        if self.cur is None:
            rec = ImageRecord(None, "", now_iso(), None, "camera", None, temps, raw, None, None, None,
                              None, "", "", "")
            self._set_current(rec, self.rois)
        else:
            self.cur.temps, self.cur.raw = temps, raw
            self._render()

    # ------------------------------------------------------------ import / export
    def import_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Import", "", IMPORT_FILTER)
        if paths:
            self.import_files(paths)

    def import_files(self, paths):
        """Import files; per-file errors are collected and shown in one summary dialog."""
        errors, last_id, done = [], None, 0
        for p in map(Path, paths):
            try:
                imp = importers.import_path(p)
                last_id = self.db.add_image(imp.temps, imp.source, imp.name, source_path=imp.source_path,
                                            raw=imp.raw, **imp.metadata)
                if imp.rois:
                    self.db.save_rois(last_id, imp.rois)
                done += 1
            except importers.NoTemperatureData as exc:
                if self._offer_attach(p):
                    done += 1
                else:
                    errors.append(str(exc))
            except (importers.ImportFailure, DatabaseError, OSError) as exc:
                log.error("Import failed: %s", exc)
                errors.append(str(exc))
        self.browser.refresh()
        if last_id is not None:
            self.show_image(last_id)
        msg = f"Imported {done} of {len(paths)} file(s)."
        if errors:
            QMessageBox.warning(self, "Import", msg + "\n\nProblems:\n" + "\n".join(errors))
        else:
            self.statusBar().showMessage(msg, STATUS_MS)
        return done, errors

    def _offer_attach(self, path):
        """Offer to store a temperature-less image as attachment of the current stored image."""
        if self.cur is None or self.cur.id is None or path.suffix.lower() not in IMAGE_SUFFIXES:
            return False
        ans = QMessageBox.question(self, "Attach image",
                                   f"{path.name} carries no temperatures.\nAttach it to the current image "
                                   f"('{self.cur.name}') as an attachment?")
        if ans != QMessageBox.Yes:
            return False
        try:
            self.db.add_attachment(self.cur.id, *importers.read_attachment(path))
        except (importers.ImportFailure, OSError) as exc:
            self._error("Attach", exc)
            return False
        return True

    def export_images(self, ids):
        """Export the given image ids (None = current image) after asking for options."""
        if ids is None:
            if self.cur is None:
                return
            if self.cur.id is None and not self.save():
                return
            ids = [self.cur.id]
        if self.cur is not None and self.cur.id in ids and self.dirty and not self.save():
            return
        dlg = ExportDialog(self.cfg.path("export", "default_dir"), len(ids), self)
        if dlg.exec() != ExportDialog.Accepted:
            return
        try:
            n = self.run_export(ids, dlg.out_dir(), dlg.options())
        except (OSError, DatabaseError, KeyError, ValueError) as exc:
            self._error("Export", exc)
            return
        QMessageBox.information(self, "Export",
                                f"Exported {len(ids)} image(s) ({n} files) to\n{dlg.out_dir()}")

    def run_export(self, ids, out_dir, options):
        """Export stored images with the current display settings; returns the number of files written."""
        items = []
        for iid in ids:
            rec = self.db.get_image(iid)
            if self.cur is not None and self.cur.id == iid:
                rois = [r for r in self.rois if r.export]
            else:
                rois = self.db.list_rois(iid)
            items.append(exporters.ExportItem(rec, rois, self.db.list_attachments(iid),
                                              self.display.resolve(rec.temps)))
        return len(exporters.export_items(items, options, self.cfg["export"], out_dir))

    # ------------------------------------------------------------ browser actions
    def rename_image(self, image_id):
        rec = self.db.get_image(image_id)
        name, ok = QInputDialog.getText(self, "Rename", "New name:", text=rec.name)
        if ok and name.strip():
            self.db.update_metadata(image_id, name=name.strip())
            if self.cur is not None and self.cur.id == image_id:
                self.cur.name = name.strip()
                self.meta.name.setText(self.cur.name)
            self.browser.refresh()
            self._update_title()

    def delete_images(self, ids):
        ans = QMessageBox.question(self, "Delete",
                                   f"Delete {len(ids)} image(s) with their ROIs and attachments?")
        if ans != QMessageBox.Yes:
            return
        for iid in ids:
            self.db.delete_image(iid)
        if self.cur is not None and self.cur.id in ids:
            self._set_current(None, [])
        self.browser.refresh()

    # ------------------------------------------------------------ drag & drop, close
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.import_files(paths)
            event.acceptProposedAction()

    def closeEvent(self, event):
        unsaved_frame = self.cur is not None and self.cur.id is None and self.camera is None
        if (self.cur is not None and self.cur.id is not None and self.dirty) or unsaved_frame:
            choice = QMessageBox.question(self, "Unsaved changes", "Save changes before closing?",
                                          QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if choice == QMessageBox.Cancel or (choice == QMessageBox.Save and not self.save()):
                event.ignore()
                return
        self.disconnect_camera()
        self.db.close()
        event.accept()
