"""Help -> About dialog."""

import platform

import cv2
import numpy as np
import PySide6
from PySide6.QtCore import Qt, qVersion
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QVBoxLayout

from ..version import APP_NAME, __version__


class AboutDialog(QDialog):
    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"About {APP_NAME}")
        text = (f"<h3>{APP_NAME} {__version__}</h3>"
                "<p>Desktop application for AMPBANK M256 thermograms: camera capture, database, "
                "import, ROI analysis and export.</p>"
                f"<p>Python {platform.python_version()}<br>PySide6 {PySide6.__version__} (Qt {qVersion()})<br>"
                f"OpenCV {cv2.__version__}<br>NumPy {np.__version__}</p>"
                f"<p>Database: {cfg.path('app', 'db_path')}<br>Log: {cfg.path('app', 'log_path')}</p>"
                "<p>Based on PyThermalCamera by Les Wright and the Raspberry Pi M256 adaptation by "
                "Ivan Gordeyev, both licensed under the Apache License 2.0.</p>")
        label = QLabel(text)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok)
        buttons.accepted.connect(self.accept)
        lay = QVBoxLayout(self)
        lay.addWidget(label)
        lay.addWidget(buttons)
