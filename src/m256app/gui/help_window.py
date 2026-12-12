"""Help -> User guide: renders docs/USER_GUIDE.md in a window."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTextBrowser

from ..version import APP_NAME


class HelpWindow(QTextBrowser):
    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        path = cfg.path("help", "guide_path")
        if not path.is_file():
            raise FileNotFoundError(f"User guide not found: {path} (config key help.guide_path)")
        self.setWindowFlag(Qt.Window)      # separate top-level window even though it has a parent
        self.setWindowTitle(f"{APP_NAME} - User guide")
        self.setOpenExternalLinks(True)
        self.setMarkdown(path.read_text(encoding="utf-8"))
        self.resize(cfg["help"]["window_width"], cfg["help"]["window_height"])
