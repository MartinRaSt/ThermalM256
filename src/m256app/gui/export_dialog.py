"""Export / Send dialog: scope, content and destination."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QGridLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QRadioButton, QVBoxLayout)

from .. import mailer
from ..db import STAMP_FORMAT
from ..exporters import ExportOptions

SCOPE_LABELS = {"current": "Current image", "selected": "Images selected in the browser",
                "all": "All images in the database"}
DEST_LABELS = {"dir": "Save to directory", "zip": "Save as ZIP file",
               "mapi": "E-mail via default mail client (Simple MAPI, Windows)",
               "smtp": "E-mail via SMTP"}


@dataclass
class ExportRequest:
    scope: str          # key of SCOPE_LABELS
    dest: str           # key of DEST_LABELS
    path: Path          # directory or ZIP file (dir / zip destinations)
    options: ExportOptions


class ExportDialog(QDialog):
    def __init__(self, cfg, counts, default_scope, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export / Send")
        default_dir = cfg.path("export", "default_dir")
        stamp = datetime.now().strftime(STAMP_FORMAT)
        self.scope_group, self.dest_group = QButtonGroup(self), QButtonGroup(self)
        self.scope_btns, self.dest_btns = {}, {}
        lay = QVBoxLayout(self)

        box = QGroupBox("What to export")
        v = QVBoxLayout(box)
        for key, label in SCOPE_LABELS.items():
            b = QRadioButton(f"{label} ({counts[key]})")
            b.setEnabled(counts[key] > 0)
            self.scope_group.addButton(b)
            self.scope_btns[key] = b
            v.addWidget(b)
        self.scope_btns[default_scope if counts[default_scope] else
                        next(k for k in counts if counts[k])].setChecked(True)
        lay.addWidget(box)

        box = QGroupBox("Content")
        grid = QGridLayout(box)
        self.checks = {}
        for i, (key, text, on) in enumerate((
                ("matrix", "Temperature matrix CSV", True), ("rois_csv", "ROI statistics CSV", True),
                ("only_marked", "Only ROIs marked in the ROI table (current image)", True),
                ("pixels", "Per-ROI pixel CSV (x, y, temperature)", False),
                ("overlay", "PNG in the displayed palette, with ROI overlay", True),
                ("clean", "Also PNG without overlay", False), ("colorbar", "Colorbar in PNG", True),
                ("sidecar", "JSON sidecar (enables re-import)", True),
                ("summary", "Summary rois_all.csv", True),
                ("extras", "Raw .bin frames and attachments", True))):
            c = QCheckBox(text)
            c.setChecked(on)
            self.checks[key] = c
            grid.addWidget(c, i // 2, i % 2)
        lay.addWidget(box)

        box = QGroupBox("Destination")
        v = QVBoxLayout(box)
        for key, label in DEST_LABELS.items():
            b = QRadioButton(label)
            self.dest_group.addButton(b)
            self.dest_btns[key] = b
            v.addWidget(b)
        self.dest_btns["mapi"].setEnabled(mailer.mapi_available())
        self.dest_btns["dir"].setChecked(True)
        self.dir_edit = QLineEdit(str(default_dir))
        self.zip_edit = QLineEdit(str(default_dir / f"{cfg['email']['zip_prefix']}_{stamp}.zip"))
        for edit, text, slot in ((self.dir_edit, "Directory:", self._browse_dir),
                                 (self.zip_edit, "ZIP file:", self._browse_zip)):
            row = QHBoxLayout()
            row.addWidget(QLabel(text))
            row.addWidget(edit, 1)
            btn = QPushButton("Browse...")
            btn.clicked.connect(slot)
            row.addWidget(btn)
            v.addLayout(row)
        lay.addWidget(box)
        self.dest_group.buttonToggled.connect(lambda *_: self._sync_paths())
        self._sync_paths()

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _sync_paths(self):
        self.dir_edit.setEnabled(self.destination() == "dir")
        self.zip_edit.setEnabled(self.destination() == "zip")

    def _browse_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Export directory", self.dir_edit.text())
        if d:
            self.dir_edit.setText(d)

    def _browse_zip(self):
        f, _ = QFileDialog.getSaveFileName(self, "ZIP file", self.zip_edit.text(), "ZIP archive (*.zip)")
        if f:
            self.zip_edit.setText(f)

    def scope(self):
        return next(k for k, b in self.scope_btns.items() if b.isChecked())

    def destination(self):
        return next(k for k, b in self.dest_btns.items() if b.isChecked())

    def options(self):
        return ExportOptions(**{k: c.isChecked() for k, c in self.checks.items()})

    def request(self):
        dest = self.destination()
        text = {"dir": self.dir_edit.text(), "zip": self.zip_edit.text()}.get(dest, "").strip()
        path = Path(text) if text else None
        if dest == "zip" and path is not None and path.suffix.lower() != ".zip":
            path = path.with_name(path.name + ".zip")
        return ExportRequest(self.scope(), dest, path, self.options())

    def accept(self):
        req = self.request()
        if req.dest in ("dir", "zip") and req.path is None:
            QMessageBox.warning(self, "Export / Send", "Choose a destination path.")
        elif not any(v for k, v in vars(req.options).items() if k != "only_marked" and k != "colorbar"):
            QMessageBox.warning(self, "Export / Send", "Tick at least one content option.")
        else:
            super().accept()
