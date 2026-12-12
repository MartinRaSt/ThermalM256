"""Right-hand panels: ROI table, metadata editor, display settings."""

import math

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QColorDialog, QComboBox, QDoubleSpinBox,
                               QFormLayout, QLabel, QLineEdit, QPlainTextEdit, QRadioButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import palette
from ..exporters import Display
from ..roi import full_stats

COLUMNS = ("Export", "Name", "Color", "Shape", "N", "Min", "Max", "Mean", "Std", "Median")
COL_EXPORT, COL_NAME, COL_COLOR, COL_SHAPE, COL_N = range(5)
_STAT_COLUMNS = {5: "min", 6: "max", 7: "mean", 8: "std", 9: "median"}
FULL_LABEL = "FULL"
EMISSIVITY_MIN_EXCLUSIVE = 0.0   # physical range (0, 1]
EMISSIVITY_MAX = 1.0


def _fmt(value, decimals):
    return "" if value is None or (isinstance(value, float) and math.isnan(value)) else f"{value:.{decimals}f}"


class RoiTable(QTableWidget):
    """Row 0 is the whole image (FULL); following rows are ROIs in list order."""

    nameEdited = Signal(object, str)
    colorEdited = Signal(object, str)
    exportToggled = Signal(object, bool)
    roisSelected = Signal(list)

    def __init__(self, cfg, parent=None):
        super().__init__(0, len(COLUMNS), parent)
        self.decimals = cfg["display"]["stats_decimals"]
        self._rois = []
        self._busy = False
        self._need_resize = False
        self.setHorizontalHeaderLabels(COLUMNS)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.verticalHeader().setVisible(False)
        self.itemChanged.connect(self._on_item_changed)
        self.cellDoubleClicked.connect(self._on_double_click)
        self.itemSelectionChanged.connect(self._on_selection)

    def set_rois(self, rois):
        self._busy = True
        self._rois = list(rois)
        self.setRowCount(len(rois) + 1)
        self._set_row(0, FULL_LABEL, None)
        for i, roi in enumerate(rois, start=1):
            self._set_row(i, roi.name, roi)
        self._need_resize = True    # widths are fitted once the numbers are filled in
        self._busy = False

    def _set_row(self, row, name, roi):
        def item(text, editable=False):
            it = QTableWidgetItem(text)
            flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable
            it.setFlags(flags | (Qt.ItemIsEditable if editable else Qt.NoItemFlags))
            return it
        exp = item("")
        if roi is not None:
            exp.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            exp.setCheckState(Qt.Checked if roi.export else Qt.Unchecked)
        self.setItem(row, COL_EXPORT, exp)
        self.setItem(row, COL_NAME, item(name, editable=roi is not None))
        color = item("")
        if roi is not None:
            color.setData(Qt.DecorationRole, QColor(roi.color))  # swatch stays visible in a selected row
        self.setItem(row, COL_COLOR, color)
        self.setItem(row, COL_SHAPE, item("image" if roi is None else roi.shape.kind))
        for c in range(COL_N, len(COLUMNS)):
            self.setItem(row, c, item(""))

    def update_stats(self, stats_by_roi, image_stats):
        """Refresh numeric cells only (no signals, no selection change)."""
        self._busy = True
        for row, stats in enumerate([image_stats] + [stats_by_roi[r] for r in self._rois]):
            self.item(row, COL_N).setText(str(stats["n_pixels"]))
            for col, key in _STAT_COLUMNS.items():
                self.item(row, col).setText(_fmt(stats[key], self.decimals))
        if self._need_resize:
            self.resizeColumnsToContents()
            self._need_resize = False
        self._busy = False

    def select_rois(self, rois):
        wanted = set(rois)
        with QSignalBlocker(self):
            self.clearSelection()
            for i, roi in enumerate(self._rois, start=1):
                if roi in wanted:
                    self.selectRow(i)   # ExtendedSelection: selectRow adds to the selection

    def _on_selection(self):
        if self._busy:
            return
        rows = {i.row() for i in self.selectedIndexes()}
        self.roisSelected.emit([r for i, r in enumerate(self._rois, start=1) if i in rows])

    def _on_item_changed(self, item):
        if self._busy or item.row() == 0:
            return
        roi = self._rois[item.row() - 1]
        if item.column() == COL_NAME:
            self.nameEdited.emit(roi, item.text())
        elif item.column() == COL_EXPORT:
            self.exportToggled.emit(roi, item.checkState() == Qt.Checked)

    def _on_double_click(self, row, col):
        if col != COL_COLOR or row == 0:
            return
        roi = self._rois[row - 1]
        color = QColorDialog.getColor(QColor(roi.color), self, "ROI color")
        if color.isValid():
            self.item(row, COL_COLOR).setData(Qt.DecorationRole, color)
            self.colorEdited.emit(roi, color.name().upper())


class MetadataPanel(QWidget):
    """Editor of image metadata. `get()` validates and raises ValueError on bad input."""

    changed = Signal()
    FLOAT_FIELDS = (("emissivity", "Emissivity"), ("reflected_temp_c", "Reflected temp. (C)"),
                    ("ambient_temp_c", "Ambient temp. (C)"), ("distance_m", "Distance (m)"))

    def __init__(self, parent=None):
        super().__init__(parent)
        self._busy = False
        form = QFormLayout()
        self.name = QLineEdit()
        self.captured_at = QLineEdit()
        self.captured_at.setPlaceholderText("ISO timestamp, e.g. 2026-05-12T22:52:35")
        self.floats = {key: QLineEdit() for key, _ in self.FLOAT_FIELDS}
        self.tags = QLineEdit()
        self.tags.setPlaceholderText("comma separated")
        self.note = QPlainTextEdit()
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        form.addRow("Name", self.name)
        form.addRow("Captured at", self.captured_at)
        for key, label in self.FLOAT_FIELDS:
            self.floats[key].setPlaceholderText("not set")
            form.addRow(label, self.floats[key])
        form.addRow("Tags", self.tags)
        form.addRow("Note", self.note)
        form.addRow("Info", self.info)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        for w in (self.name, self.captured_at, self.tags, *self.floats.values()):
            w.textEdited.connect(self._edited)
        self.note.textChanged.connect(self._edited)
        self.setEnabled(False)

    def _edited(self, *_):
        if not self._busy:
            self.changed.emit()

    def set_record(self, rec):
        """Fill from an ImageRecord (or None to clear and disable)."""
        self._busy = True
        self.setEnabled(rec is not None)
        if rec is None:
            for w in (self.name, self.captured_at, self.tags, *self.floats.values()):
                w.clear()
            self.note.clear()
            self.info.clear()
        else:
            self.name.setText(rec.name)
            self.captured_at.setText(rec.captured_at or "")
            self.tags.setText(rec.tags)
            self.note.setPlainText(rec.note)
            for key in self.floats:
                v = getattr(rec, key)
                self.floats[key].setText("" if v is None else repr(v))
            stored = "not saved" if rec.id is None else f"id {rec.id}, created {rec.created_at}"
            self.info.setText(f"{rec.source} | {stored}" + (f"\n{rec.source_path}" if rec.source_path else ""))
        self._busy = False

    def get(self):
        """dict of metadata fields (including name); empty numeric fields become None."""
        out = {"name": self.name.text().strip(), "captured_at": self.captured_at.text().strip() or None,
               "tags": self.tags.text().strip(), "note": self.note.toPlainText()}
        for key, label in self.FLOAT_FIELDS:
            text = self.floats[key].text().strip()
            if not text:
                out[key] = None
                continue
            try:
                out[key] = float(text)
            except ValueError:
                raise ValueError(f"{label}: '{text}' is not a number") from None
        e = out["emissivity"]
        if e is not None and not EMISSIVITY_MIN_EXCLUSIVE < e <= EMISSIVITY_MAX:
            raise ValueError(f"Emissivity must be in (0, 1], got {e}")
        return out


class DisplayPanel(QWidget):
    """Colormap and auto/manual temperature range."""

    changed = Signal()

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        d = cfg["display"]
        self.colormaps = d["colormaps"]
        self.combo = QComboBox()
        self.combo.addItems(list(self.colormaps))
        self.combo.setCurrentText(d["default_colormap"])
        self.auto = QRadioButton("Auto (image min / max)")
        self.manual = QRadioButton("Manual")
        self.auto.setChecked(True)
        group = QButtonGroup(self)
        group.addButton(self.auto)
        group.addButton(self.manual)
        self.vmin, self.vmax = QDoubleSpinBox(), QDoubleSpinBox()
        for sp in (self.vmin, self.vmax):
            sp.setRange(d["range_limit_min_c"], d["range_limit_max_c"])
            sp.setDecimals(d["range_decimals"])
            sp.setSuffix(" C")
            sp.setEnabled(False)
        self.vmin.setValue(d["range_limit_min_c"])
        self.vmax.setValue(d["range_limit_max_c"])
        form = QFormLayout()
        form.addRow("Palette", self.combo)
        form.addRow(self.auto)
        form.addRow(self.manual)
        form.addRow("Min", self.vmin)
        form.addRow("Max", self.vmax)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addStretch(1)
        self.combo.currentTextChanged.connect(lambda _: self.changed.emit())
        self.manual.toggled.connect(self._mode_changed)
        self.vmin.valueChanged.connect(self._range_edited)
        self.vmax.valueChanged.connect(self._range_edited)
        self._last_auto = None

    def _mode_changed(self, manual):
        for sp in (self.vmin, self.vmax):
            sp.setEnabled(manual)
        if manual and self._last_auto is not None:       # start from the range currently displayed
            self.set_manual_values(*self._last_auto)
        self.changed.emit()

    def _range_edited(self, _):
        # keep vmin <= vmax by pushing the other bound
        sender = self.sender()
        if self.vmin.value() > self.vmax.value():
            other = self.vmax if sender is self.vmin else self.vmin
            with QSignalBlocker(other):
                other.setValue(sender.value())
        self.changed.emit()

    def set_manual_values(self, vmin, vmax):
        with QSignalBlocker(self.vmin), QSignalBlocker(self.vmax):
            self.vmin.setValue(vmin)
            self.vmax.setValue(vmax)

    def resolve(self, temps):
        """Display (palette name, OpenCV constant, vmin, vmax) for a temperature matrix."""
        name = self.combo.currentText()
        if self.manual.isChecked():
            lo, hi = self.vmin.value(), self.vmax.value()
        else:
            lo, hi = palette.auto_range(temps)
            self._last_auto = (lo, hi)
        return Display(name, self.colormaps[name], lo, hi)
