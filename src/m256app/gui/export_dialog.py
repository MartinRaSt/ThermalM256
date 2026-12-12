"""Export options dialog."""

from pathlib import Path

from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QVBoxLayout)

from ..exporters import ExportOptions


class ExportDialog(QDialog):
    def __init__(self, default_dir, n_images, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export")
        self.dir = QLineEdit(str(default_dir))
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.dir)
        row.addWidget(browse)
        self.overlay = QCheckBox("View PNG with ROI overlay")
        self.overlay.setChecked(True)
        self.clean = QCheckBox("Also view PNG without overlay")
        self.colorbar = QCheckBox("Colorbar in PNG")
        self.colorbar.setChecked(True)
        self.pixels = QCheckBox("Per-ROI pixel CSV (x, y, temperature)")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Export {n_images} image(s) to directory:"))
        lay.addLayout(row)
        for w in (self.overlay, self.clean, self.colorbar, self.pixels):
            lay.addWidget(w)
        lay.addWidget(buttons)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Export directory", self.dir.text())
        if d:
            self.dir.setText(d)

    def out_dir(self):
        return Path(self.dir.text())

    def options(self):
        return ExportOptions(overlay=self.overlay.isChecked(), clean=self.clean.isChecked(),
                             colorbar=self.colorbar.isChecked(), pixels=self.pixels.isChecked())
