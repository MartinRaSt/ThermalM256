"""Image browser: database list with thumbnails, search, rename, delete, multi-select."""

import cv2
import numpy as np
from PySide6.QtCore import QItemSelectionModel, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QLineEdit, QListWidget, QListWidgetItem, QMenu,
                               QVBoxLayout, QWidget)

from .. import palette

DATE_CHARS = 16     # "YYYY-MM-DDTHH:MM"


class ImageBrowser(QWidget):
    imageSelected = Signal(int)       # exactly one image selected by the user
    renameRequested = Signal(int)
    deleteRequested = Signal(list)
    exportRequested = Signal(list)

    def __init__(self, cfg, db, parent=None):
        super().__init__(parent)
        self.db = db
        self.thumb_w = cfg["thumbnail"]["width_px"]
        d = cfg["display"]
        self.cmap = palette.colormap_code(d["colormaps"][d["default_colormap"]])
        self._thumbs = {}
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search name, tags, note")
        self.search.setClearButtonEnabled(True)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.search)
        lay.addWidget(self.list)
        self.search.textChanged.connect(lambda _: self.refresh())
        self.list.itemSelectionChanged.connect(self._on_selection)
        self.list.customContextMenuRequested.connect(self._menu)

    def set_db(self, db):
        """Switch to another database (thumbnail cache is keyed by ids, so it must be dropped)."""
        self.db = db
        self._thumbs.clear()
        self.refresh()

    def _icon(self, image_id):
        if image_id not in self._thumbs:
            t = self.db.get_temps(image_id)
            rgb = palette.colorize(t, self.cmap, *palette.auto_range(t))
            h = max(1, round(self.thumb_w * t.shape[0] / t.shape[1]))
            small = np.ascontiguousarray(cv2.resize(rgb, (self.thumb_w, h), interpolation=cv2.INTER_AREA))
            qimg = QImage(small.data, self.thumb_w, h, 3 * self.thumb_w, QImage.Format_RGB888).copy()
            self._thumbs[image_id] = QIcon(QPixmap.fromImage(qimg))
        return self._thumbs[image_id]

    def invalidate_thumbnail(self, image_id):
        self._thumbs.pop(image_id, None)

    def refresh(self, select_id=None):
        """Reload the list (keeping the selection unless `select_id` is given); emits no signals."""
        keep = [select_id] if select_id is not None else self.selected_ids()
        with QSignalBlocker(self.list):
            self.list.clear()
            self.list.setIconSize(QSize(self.thumb_w, self.thumb_w))
            for row in self.db.list_images(self.search.text().strip()):
                text = f"{row['name']}\n{row['created_at'][:DATE_CHARS]}  [{row['source']}]"
                if row["tags"]:
                    text += f"\n{row['tags']}"
                it = QListWidgetItem(self._icon(row["id"]), text)
                it.setData(Qt.UserRole, row["id"])
                self.list.addItem(it)
                if row["id"] in keep:
                    it.setSelected(True)
                    self.list.setCurrentItem(it, QItemSelectionModel.NoUpdate)

    def selected_ids(self):
        return [it.data(Qt.UserRole) for it in self.list.selectedItems()]

    def select(self, image_id):
        """Select one image without emitting imageSelected."""
        with QSignalBlocker(self.list):
            self.list.clearSelection()
            for i in range(self.list.count()):
                it = self.list.item(i)
                if it.data(Qt.UserRole) == image_id:
                    it.setSelected(True)
                    self.list.setCurrentItem(it)
                    self.list.scrollToItem(it)

    def clear_selection(self):
        with QSignalBlocker(self.list):
            self.list.clearSelection()

    def _on_selection(self):
        ids = self.selected_ids()
        if len(ids) == 1:
            self.imageSelected.emit(ids[0])

    def _menu(self, pos):
        ids = self.selected_ids()
        if not ids:
            return
        menu = QMenu(self)
        rename = menu.addAction("Rename...")
        rename.setEnabled(len(ids) == 1)
        export = menu.addAction(f"Export {len(ids)} image(s)...")
        delete = menu.addAction(f"Delete {len(ids)} image(s)...")
        chosen = menu.exec(self.list.viewport().mapToGlobal(pos))
        if chosen is rename:
            self.renameRequested.emit(ids[0])
        elif chosen is export:
            self.exportRequested.emit(ids)
        elif chosen is delete:
            self.deleteRequested.emit(ids)
