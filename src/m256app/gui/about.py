"""Help -> About, Database info and other plain text dialogs with a Copy button."""

import platform
import sqlite3

import cv2
import numpy as np
import PySide6
from PySide6.QtCore import Qt, qVersion
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QLabel, QPushButton, QVBoxLayout)

from ..db import app_schema_version
from ..version import APP_NAME, __version__

CREDITS = ("Based on PyThermalCamera by Les Wright and the Raspberry Pi M256 adaptation by Ivan Gordeyev.\n"
           "License: Apache License 2.0 (upstream components, see original/LICENSE).")


def about_text(cfg, db):
    """Plain text of the About dialog (also what the Copy button puts on the clipboard)."""
    return "\n".join([
        f"{APP_NAME} {__version__}",
        f"Database file: {db.path}",
        f"Database schema: v{db.schema_version()} (this application supports up to v{app_schema_version()})",
        f"Python {platform.python_version()}",
        f"PySide6 {PySide6.__version__} (Qt {qVersion()})",
        f"OpenCV {cv2.__version__}",
        f"NumPy {np.__version__}",
        f"SQLite {sqlite3.sqlite_version}",
        f"Log file: {cfg.path('app', 'log_path')}",
        "", CREDITS])


def db_info_text(info):
    c = info["counts"]
    return "\n".join([
        f"Path: {info['path']}",
        f"File size: {info['size_bytes'] / 1024 / 1024:.2f} MB ({info['size_bytes']} bytes)",
        f"Schema version: v{info['schema_version']} (application supports up to v{info['app_schema_version']})",
        f"Images: {c['images']}",
        f"ROIs: {c['rois']}",
        f"Attachments: {c['attachments']}",
        f"SQLite version: {info['sqlite_version']}",
        f"Last backup: {info['last_backup'] or 'never'}"])


class TextDialog(QDialog):
    """Selectable plain text with a 'Copy to clipboard' button."""

    def __init__(self, title, text, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.text = text
        label = QLabel(text)
        label.setTextFormat(Qt.PlainText)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        copy = QPushButton("Copy to clipboard")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.text))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok)
        buttons.addButton(copy, QDialogButtonBox.ActionRole)
        buttons.accepted.connect(self.accept)
        lay = QVBoxLayout(self)
        lay.addWidget(label)
        lay.addWidget(buttons)


class AboutDialog(TextDialog):
    def __init__(self, cfg, db, parent=None):
        super().__init__(f"About {APP_NAME}", about_text(cfg, db), parent)
