"""Entry point: python -m m256app [--config PATH]"""

import argparse
import logging
import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from .config import ConfigError, load_config
from .db import Database, DatabaseError
from .logsetup import setup_logging
from .settings import SettingsError, UserSettings, resolve_startup_db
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

    try:
        settings = UserSettings(cfg.path("app", "user_settings_path"), cfg["app"]["recent_dbs_max"])
    except SettingsError as exc:
        QMessageBox.critical(None, APP_NAME, str(exc))
        return 2
    db_path, warning = resolve_startup_db(cfg, settings)
    if warning:
        QMessageBox.warning(None, APP_NAME, warning)
    try:
        db = Database(db_path)
    except (DatabaseError, OSError) as exc:
        if db_path == cfg.path("app", "db_path"):
            QMessageBox.critical(None, APP_NAME, f"Cannot open the database:\n{exc}")
            return 2
        QMessageBox.critical(None, APP_NAME, f"Cannot open the last used database:\n{exc}\n\n"
                                             "The default database is opened instead.")
        try:
            db = Database(cfg.path("app", "db_path"))
        except (DatabaseError, OSError) as exc2:
            QMessageBox.critical(None, APP_NAME, f"Cannot open the database:\n{exc2}")
            return 2

    from .gui.main_window import MainWindow     # imported late so config errors show a dialog first
    win = MainWindow(cfg, db, settings)
    win.show()
    if args.quit_after_ms is not None:
        QTimer.singleShot(args.quit_after_ms, win.close)
    logging.getLogger("m256app").info("Started %s", APP_NAME)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
