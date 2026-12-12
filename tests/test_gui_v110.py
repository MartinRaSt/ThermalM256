"""v1.1.0 GUI features: database management, About/help, export scopes, e-mail (offscreen, no real mail)."""

import sqlite3
import zipfile

import pytest
from PySide6.QtWidgets import QMessageBox

from m256app import db as D
from m256app import mailer
from m256app import roi as R
from m256app.gui import main_window as MW
from m256app.gui.about import AboutDialog, db_info_text
from m256app.gui.export_dialog import ExportDialog, ExportRequest
from m256app.gui.mail_dialog import SmtpDialog
from m256app.exporters import ExportOptions
from conftest import SAMPLE_BIN, SAMPLE_CSV, make_v1_db
from test_gui import qapp, win          # noqa: F401  (fixtures)
from test_mailer import FakeDll, SmtpStub


@pytest.fixture
def msgs(monkeypatch):
    """Record information/critical dialogs instead of showing them."""
    seen = {"info": [], "critical": []}
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: seen["info"].append(a[2]))
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: seen["critical"].append(a[2]))
    return seen


def test_about_shows_paths_and_versions(win):
    dlg = AboutDialog(win.cfg, win.db, win)
    text = dlg.text
    assert str(win.db.path) in text and "1.1.0" in text
    assert f"v{win.db.schema_version()} (this application supports up to v{D.app_schema_version()})" in text
    for word in ("Python", "PySide6", "OpenCV", "NumPy", "SQLite"):
        assert word in text
    dlg.show()
    assert dlg.isVisible()
    dlg.close()
    assert str(win.db.path) in db_info_text(win.db.info())


def test_help_window_opens_and_shortcuts_listed(win, qapp):
    win.show_help()
    qapp.processEvents()
    assert win.help_win.isVisible() and "M256 Thermal Studio" in win.help_win.toPlainText()
    assert "Database" in win.help_win.toPlainText()
    assert win.help_win is not None and win.act_help.shortcut().toString() == "F1"
    text = win.shortcuts_text()
    assert "Ctrl+S" in text and "F1" in text and "Ctrl+E" in text
    win.help_win.close()


def test_missing_guide_is_an_error_dialog(win, msgs):
    win.cfg.data["help"]["guide_path"] = "no/such/guide.md"
    win.show_help()
    assert win.help_win is None and "not found" in msgs["critical"][0]


def test_menus_exist(win):
    titles = [a.text().replace("&", "") for a in win.menuBar().actions()]
    assert titles == ["File", "Database", "Edit", "View", "Tools", "Camera", "Help"]


def test_switch_db_saves_unsaved_changes_and_remembers(win, tmp_path, qapp):
    win.import_files([SAMPLE_BIN])
    first = win.db.path
    win.add_roi_shape(R.Rect(1, 1, 10, 10))
    assert win.dirty
    new = tmp_path / "second.sqlite"
    assert win.switch_database(new, create=True)
    assert win.db.path == new and win.browser.list.count() == 0 and win.cur is None
    assert win.settings.last_db() == str(new.resolve())
    check = D.Database(first)                      # the pending ROI was saved into the old database
    assert [r.name for r in check.list_rois(1)] == ["ROI 1"]
    check.close()
    win._fill_recent()
    assert [a.text() for a in win.menu_recent.actions()] == [str(new.resolve()), str(first.resolve())]
    assert win.switch_database(first, create=False)
    assert win.browser.list.count() == 1
    assert "test.sqlite" in win.windowTitle()
    win.show_image(1)
    assert len(win.rois) == 1


def test_switch_db_cancel_keeps_everything(win, tmp_path, monkeypatch):
    from m256app.db import ImageRecord
    win.import_files([SAMPLE_BIN])
    win._set_current(ImageRecord(None, "", "t", None, "camera", None, win.cur.temps.copy(), None, None, None,
                                 None, None, "", "", ""), [])
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Cancel)
    before = win.db.path
    assert win.switch_database(tmp_path / "x.sqlite", create=True) is False
    assert win.db.path == before and win.cur.id is None and not (tmp_path / "x.sqlite").exists()


def test_switch_db_refusals(win, tmp_path, msgs):
    other = tmp_path / "o.sqlite"
    other.touch()
    assert win.switch_database(other, create=True) is False and "already exists" in msgs["critical"][-1]
    assert win.switch_database(other, create=False) is False and "not an M256" in msgs["critical"][-1]
    foreign = tmp_path / "f.sqlite"
    con = sqlite3.connect(foreign)
    con.execute("CREATE TABLE t (a)")
    con.commit()
    con.close()
    assert win.switch_database(foreign, create=False) is False
    newer = tmp_path / "n.sqlite"
    D.Database(newer).close()
    con = sqlite3.connect(newer)
    con.execute("PRAGMA user_version = 99")
    con.close()
    assert win.switch_database(newer, create=False) is False and "newer" in msgs["critical"][-1]
    assert win.switch_database(tmp_path / "missing.sqlite", create=False) is False
    assert win.db.path.name == "test.sqlite" and len(msgs["critical"]) == 5


def test_open_v1_database_migrates_with_backup(win, tmp_path, temps):
    p = tmp_path / "v1.sqlite"
    make_v1_db(p, temps)
    assert win.switch_database(p, create=False)
    assert win.db.schema_version() == 2 and win.browser.list.count() == 1
    assert len(list(tmp_path.glob("v1.pre_v1_*.sqlite"))) == 1


def test_backup_restore_flow(win, tmp_path, monkeypatch, msgs):
    win.import_files([SAMPLE_BIN])
    out = tmp_path / "mybackup.sqlite"
    assert win.run_backup(out) == out and out.is_file() and "verified" in msgs["info"][-1]
    assert "Last backup" in db_info_text(win.db.info()) and win.db.info()["last_backup"]
    win.import_files([SAMPLE_CSV])
    assert win.browser.list.count() == 2
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.No)
    assert win.run_restore(out) is False and win.browser.list.count() == 2        # declined
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    assert win.run_restore(out) is True
    assert win.browser.list.count() == 1 and win.cur is None
    safety = list((tmp_path / "backups").glob("m256_before_restore_*.sqlite"))
    assert len(safety) == 1 and D.inspect_file(safety[0]).counts["images"] == 2


def test_restore_refuses_corrupt_file_in_gui(win, tmp_path, msgs):
    win.import_files([SAMPLE_BIN])
    bad = tmp_path / "bad.sqlite"
    bad.write_bytes(b"junk" * 1000)
    assert win.run_restore(bad) is False and "not a readable" in msgs["critical"][-1]
    assert win.browser.list.count() == 1 and not (tmp_path / "backups").exists()


# ---------------------------------------------------------------- export / send
def _req(dest, path=None, scope="all", **opts):
    return ExportRequest(scope, dest, path, ExportOptions(**opts))


def test_export_dialog_scopes_and_destinations(win):
    dlg = ExportDialog(win.cfg, {"current": 1, "selected": 0, "all": 3}, "selected", win)
    assert dlg.scope() == "current" and not dlg.scope_btns["selected"].isEnabled()   # empty scope disabled
    assert dlg.destination() == "dir" and dlg.dir_edit.isEnabled() and not dlg.zip_edit.isEnabled()
    dlg.dest_btns["zip"].setChecked(True)
    dlg.zip_edit.setText(str(win.cfg.path("export", "default_dir") / "e"))
    req = dlg.request()
    assert req.dest == "zip" and req.path.suffix == ".zip" and req.options.matrix
    assert dlg.dest_btns["mapi"].isEnabled() == mailer.mapi_available()
    assert dlg.dest_btns["smtp"].isEnabled()


def test_export_dialog_requires_content_and_path(win, monkeypatch):
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[2]))
    dlg = ExportDialog(win.cfg, {"current": 1, "selected": 0, "all": 1}, "current", win)
    for c in dlg.checks.values():
        c.setChecked(False)
    dlg.accept()
    assert "content" in warned[-1] and dlg.result() == 0
    dlg.checks["matrix"].setChecked(True)
    dlg.dir_edit.setText("")
    dlg.accept()
    assert "destination" in warned[-1]


def test_export_scopes_to_directory_and_zip(win, tmp_path, msgs):
    win.import_files([SAMPLE_BIN])
    win.add_roi_shape(R.Rect(5, 5, 10, 10))
    win.add_roi_shape(R.Rect(30, 30, 10, 10))
    win.rois[1].export = False                              # unticked in the ROI table
    win.import_files([SAMPLE_CSV])                          # current image is now the CSV one
    ids = sorted(r["id"] for r in win.db.list_images())
    assert len(ids) == 2
    win.perform_export(_req("dir", tmp_path / "cur", scope="current", pixels=True), [])
    assert len(list((tmp_path / "cur").glob("*_matrix.csv"))) == 1
    win.perform_export(_req("dir", tmp_path / "sel", scope="selected"), [ids[0]])
    assert len(list((tmp_path / "sel").glob("*_matrix.csv"))) == 1
    win.perform_export(_req("zip", tmp_path / "all.zip", scope="all", matrix=False, overlay=False), [])
    with zipfile.ZipFile(tmp_path / "all.zip") as z:
        names = z.namelist()
    assert len(names) == len(set(names)) and "rois_all.csv" in names
    assert sum(n.endswith("_rois.csv") for n in names) == 2 and not any(n.endswith("_matrix.csv") for n in names)
    assert len(msgs["info"]) == 3 and not msgs["critical"]


def test_export_marked_rois_only(win, tmp_path, msgs):
    import csv
    win.import_files([SAMPLE_BIN])
    win.add_roi_shape(R.Rect(5, 5, 10, 10))
    win.add_roi_shape(R.Rect(30, 30, 10, 10))
    win.rois[1].export = False
    win.perform_export(_req("dir", tmp_path / "m", scope="current", only_marked=True), [])
    rows = list(csv.DictReader(next((tmp_path / "m").glob("*_rois.csv")).open(encoding="utf-8")))
    assert [r["roi_name"] for r in rows] == ["FULL", "ROI 1"]
    win.perform_export(_req("dir", tmp_path / "m2", scope="current", only_marked=False), [])
    rows = list(csv.DictReader(next((tmp_path / "m2").glob("*_rois.csv")).open(encoding="utf-8")))
    assert [r["roi_name"] for r in rows] == ["FULL", "ROI 1", "ROI 2"]


def test_export_nothing_selected_is_error(win, tmp_path, msgs):
    win.import_files([SAMPLE_BIN])
    none = dict(matrix=False, overlay=False, rois_csv=False, sidecar=False, summary=False, extras=False)
    win.perform_export(_req("dir", tmp_path / "e", scope="current", **none), [])
    assert "Nothing selected" in msgs["critical"][-1]
    win.perform_export(_req("dir", tmp_path / "e2", scope="selected"), [])        # empty selection
    assert "No images in the chosen scope" in msgs["critical"][-1]


def test_send_mapi_with_mocked_dll(win, tmp_path, msgs, monkeypatch):
    win.import_files([SAMPLE_BIN])
    dll = FakeDll()
    monkeypatch.setattr(mailer, "load_mapi", lambda: dll)
    win.perform_export(_req("mapi", scope="current"), [])
    assert dll.seen["subject"].startswith(b"M256 Thermal Studio export")
    zips = list((tmp_path / "outbox").glob("m256_export_*.zip"))
    assert len(zips) == 1 and dll.seen["files"][0][1] == zips[0].name.encode()
    assert not msgs["critical"]
    dll.code = mailer.MAPI_USER_ABORT                        # user closes the compose window
    win.perform_export(_req("mapi", scope="current"), [])
    assert "cancelled" in win.statusBar().currentMessage()
    monkeypatch.setattr(mailer, "load_mapi", lambda: (_ for _ in ()).throw(mailer.MailError("No MAPI mail client")))
    win.perform_export(_req("mapi", scope="current"), [])
    assert "No MAPI" in msgs["critical"][-1]


def _fill_smtp(monkeypatch, port, password="pw-secret"):
    def fake_exec(self):
        self.to.setText("a@x.org, b@y.cz")
        self.host.setText("127.0.0.1")
        self.security.setCurrentText("none")
        self.port.setValue(port)
        self.username.setText("user")
        self.sender.setText("me@x.org")
        self.password.setText(password)
        return SmtpDialog.Accepted
    monkeypatch.setattr(SmtpDialog, "exec", fake_exec)


def test_send_smtp_worker_to_stub_and_password_not_stored(win, tmp_path, msgs, monkeypatch, qapp, caplog):
    import email
    caplog.set_level("INFO")
    from email import policy
    win.import_files([SAMPLE_BIN])
    stub = SmtpStub()
    _fill_smtp(monkeypatch, stub.port)
    win.perform_export(_req("smtp", scope="current"), [])
    assert win.mail_worker.wait(15000)
    qapp.processEvents()
    stub.close()
    assert msgs["info"][-1].startswith("Sent to a@x.org, b@y.cz") and not msgs["critical"]
    assert stub.rcpts == ["a@x.org", "b@y.cz"] and stub.auth == [b"user", b"pw-secret"]
    parsed = email.message_from_bytes(stub.data, policy=policy.default)
    assert "Images (1)" in parsed.get_body().get_content()
    att = next(parsed.iter_attachments())
    import io
    with zipfile.ZipFile(io.BytesIO(att.get_content())) as z:
        assert any(n.endswith("_matrix.csv") for n in z.namelist())
    stored = (tmp_path / "user_settings.json").read_text()
    assert "127.0.0.1" in stored and "pw-secret" not in stored and "password" not in stored.lower()
    assert "SMTP send" in caplog.text and "pw-secret" not in caplog.text


def test_send_smtp_failure_and_size_limit_reported(win, tmp_path, msgs, monkeypatch, qapp):
    win.import_files([SAMPLE_BIN])
    _fill_smtp(monkeypatch, 1)                                # nothing listens on port 1
    win.cfg.data["email"]["smtp_timeout_s"] = 2
    win.perform_export(_req("smtp", scope="current"), [])
    assert win.mail_worker.wait(15000)
    qapp.processEvents()
    assert "SMTP send failed" in msgs["critical"][-1]
    monkeypatch.setattr(mailer, "BYTES_PER_MB", 1)            # any ZIP exceeds a 1-byte "MB"
    win.perform_export(_req("smtp", scope="current"), [])
    assert win.mail_worker.wait(15000)
    qapp.processEvents()
    assert "above the limit" in msgs["critical"][-1] and "save it to disk" in msgs["critical"][-1]


def test_smtp_dialog_validation_and_port_default(win, monkeypatch):
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[2]))
    dlg = SmtpDialog(win.cfg, {}, "S", "B", win)
    assert dlg.port.value() == win.cfg["email"]["default_ports"]["starttls"]
    dlg.security.setCurrentText("ssl")
    assert dlg.port.value() == win.cfg["email"]["default_ports"]["ssl"]
    dlg.to.setText("not-an-address")
    dlg.accept()
    assert "Invalid recipient" in warned[-1]
    dlg.to.setText("a@x.org")
    dlg.accept()
    assert "host and sender" in warned[-1]
    assert "password" not in dlg.settings_values()
