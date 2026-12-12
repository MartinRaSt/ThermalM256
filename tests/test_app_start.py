"""Start the real entry point offscreen and quit immediately."""

import os
import subprocess
import sys
from pathlib import Path

import yaml

from conftest import ROOT


def test_main_starts_and_quits(tmp_path):
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    cfg["app"]["db_path"] = str(tmp_path / "db.sqlite")
    cfg["app"]["log_path"] = str(tmp_path / "log" / "app.log")
    cfg["app"]["user_settings_path"] = str(tmp_path / "settings.json")
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(cfg))
    code = ("import m256app.__main__ as m; "
            f"raise SystemExit(m.main(['--config', r'{path}', '--quit-after-ms', '300']))")
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(ROOT / "src")}
    res = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    assert (tmp_path / "log" / "app.log").is_file() and (tmp_path / "db.sqlite").is_file()


def test_bad_config_fails_loud(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("app: {}\n")
    code = f"import m256app.__main__ as m; raise SystemExit(m.main(['--config', r'{bad}']))"
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(ROOT / "src")}
    # QMessageBox.critical would block: run with a timer that closes any modal dialog
    code = ("from PySide6.QtWidgets import QMessageBox; "
            "QMessageBox.critical = lambda *a, **k: print('DIALOG', a[2]); " + code)
    res = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    assert res.returncode == 2 and "DIALOG" in res.stdout and "app.db_path" in res.stdout
