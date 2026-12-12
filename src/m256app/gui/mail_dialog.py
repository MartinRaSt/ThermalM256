"""SMTP send dialog (the password is asked every time and never stored) and the background worker."""

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QMessageBox,
                               QPlainTextEdit, QSpinBox, QVBoxLayout)

from .. import mailer
from ..config import SMTP_SECURITY

MAX_PORT = 65535


class SmtpDialog(QDialog):
    def __init__(self, cfg, saved, subject, body, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Send by e-mail (SMTP)")
        self.ports = cfg["email"]["default_ports"]
        self.to = QLineEdit()
        self.to.setPlaceholderText("a@example.org, b@example.org")
        self.subject = QLineEdit(subject)
        self.body = QPlainTextEdit(body)
        self.host = QLineEdit(saved.get("host", ""))
        self.security = QComboBox()
        self.security.addItems(SMTP_SECURITY)
        self.security.setCurrentText(saved.get("security", "starttls"))
        self.port = QSpinBox()
        self.port.setRange(1, MAX_PORT)
        self.port.setValue(saved.get("port", self.ports[self.security.currentText()]))
        self.username = QLineEdit(saved.get("username", ""))
        self.sender = QLineEdit(saved.get("sender", ""))
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setPlaceholderText("asked every time, never stored")
        self._last_default = self.ports[self.security.currentText()]
        self.security.currentTextChanged.connect(self._security_changed)
        form = QFormLayout()
        for label, w in (("To", self.to), ("Subject", self.subject), ("Body", self.body),
                         ("SMTP host", self.host), ("Security", self.security), ("Port", self.port),
                         ("Username (empty = no login)", self.username), ("Sender address", self.sender),
                         ("Password", self.password)):
            form.addRow(label, w)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(buttons)

    def _security_changed(self, mode):
        if self.port.value() == self._last_default:      # keep a port the user typed
            self.port.setValue(self.ports[mode])
        self._last_default = self.ports[mode]

    def settings_values(self):
        """What may be stored in the user settings (no password)."""
        vals = {"host": self.host.text().strip(), "port": self.port.value(),
                "security": self.security.currentText(), "username": self.username.text().strip(),
                "sender": self.sender.text().strip()}
        return vals

    def values(self):
        return {**self.settings_values(), "recipients": mailer.parse_recipients(self.to.text()),
                "subject": self.subject.text(), "body": self.body.toPlainText()}

    def accept(self):
        try:
            vals = self.values()
            if not vals["host"] or not vals["sender"]:
                raise mailer.MailError("SMTP host and sender address are required")
            mailer.parse_recipients(vals["sender"])
        except mailer.MailError as exc:
            QMessageBox.warning(self, "Send by e-mail", str(exc))
            return
        super().accept()


class MailWorker(QThread):
    """Runs a prepared job (ZIP + SMTP) off the GUI thread; the job must not touch the database."""
    succeeded = Signal()
    failed = Signal(str)

    def __init__(self, job, parent=None):
        super().__init__(parent)
        self.job = job

    def run(self):
        try:
            self.job()
        except (mailer.MailError, OSError, ValueError) as exc:
            self.failed.emit(str(exc))
        except Exception as exc:        # report anything else too instead of dying silently in the thread
            self.failed.emit(f"Unexpected error: {exc!r}")
        else:
            self.succeeded.emit()
