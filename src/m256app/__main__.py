"""Entry point: python -m m256app [--config PATH]"""

import argparse
import logging
import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from .config import ConfigError, load_config
from .logsetup import setup_logging
from .version import APP_NAME


def main(argv=None):
    parser = argparse.ArgumentParser(prog="m256app", description=APP_NAME)
    parser.add_argument("--config", help="path to config.yaml (default: repository config.yaml)")
    parser.add_argument("--quit-after-ms", type=int, help="close the window after N ms (smoke tests)")
    args = parser.parse_args(argv)
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        QMessageBox.critical(None, APP_NAME, f"Invalid configuration:\n{exc}")
        return 2
    log = setup_logging(cfg)

    def hook(exc_type, exc, tb):
        log.error("Unhandled exception", exc_info=(exc_type, exc, tb))
        QMessageBox.critical(None, APP_NAME, f"Unexpected error:\n{exc}")
    sys.excepthook = hook

    from .gui.main_window import MainWindow     # imported late so config errors show a dialog first
    win = MainWindow(cfg)
    win.show()
    if args.quit_after_ms is not None:
        QTimer.singleShot(args.quit_after_ms, win.close)
    logging.getLogger("m256app").info("Started %s", APP_NAME)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
