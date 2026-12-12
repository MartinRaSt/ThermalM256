"""ZIP packing, message building, SMTP against a local stub server, MAPI with a mocked DLL."""

import base64
import ctypes
import email
import socket
import threading
import zipfile
from email import policy

import pytest

from m256app import mailer as M


class SmtpStub:
    """Minimal single-connection SMTP server (EHLO, AUTH PLAIN, MAIL, RCPT, DATA, QUIT)."""

    def __init__(self, auth_ok=True):
        self.auth_ok, self.data, self.rcpts, self.auth = auth_ok, b"", [], None
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        conn, _ = self.sock.accept()
        with conn, conn.makefile("rwb") as f:
            def say(line):
                f.write(line.encode() + b"\r\n")
                f.flush()
            say("220 stub ready")
            while True:
                line = f.readline().decode().strip()
                cmd = line.upper()
                if cmd.startswith("EHLO"):
                    f.write(b"250-stub\r\n250 AUTH PLAIN\r\n")
                    f.flush()
                elif cmd.startswith("AUTH PLAIN"):
                    self.auth = base64.b64decode(line.split()[2]).split(b"\0")[1:]
                    say("235 ok" if self.auth_ok else "535 bad credentials")
                elif cmd.startswith("RCPT TO"):
                    self.rcpts.append(line.split(":", 1)[1].strip(" <>"))
                    say("250 ok")
                elif cmd.startswith(("MAIL FROM", "RSET", "NOOP")):
                    say("250 ok")
                elif cmd == "DATA":
                    say("354 go")
                    chunks = []
                    while (row := f.readline()) != b".\r\n":
                        chunks.append(row)
                    self.data = b"".join(chunks)
                    say("250 queued")
                elif cmd == "QUIT":
                    say("221 bye")
                    return
                elif not line:
                    return
                else:
                    say("502 unsupported")

    def close(self):
        self.thread.join(timeout=5)
        self.sock.close()


@pytest.fixture
def zip_file(tmp_path):
    src = tmp_path / "src"
    (src / "sub").mkdir(parents=True)
    (src / "b.csv").write_bytes(b"1,2\n")
    (src / "sub" / "a.json").write_text("{}")
    return M.zip_directory(src, tmp_path / "out" / "x.zip")


def test_zip_content_sorted_relative(zip_file):
    with zipfile.ZipFile(zip_file) as z:
        assert z.namelist() == ["b.csv", "sub/a.json"] and z.read("b.csv") == b"1,2\n"


def test_zip_empty_dir_is_error(tmp_path):
    with pytest.raises(M.MailError, match="Nothing to pack"):
        M.zip_directory(tmp_path, tmp_path / "z.zip")


def test_recipients_validation():
    assert M.parse_recipients("a@x.org, B <b@y.cz>") == ["a@x.org", "b@y.cz"]
    for bad in ("", "nobody", "a@x.org, broken@", "a@x"):
        with pytest.raises(M.MailError):
            M.parse_recipients(bad)


def test_size_limit(tmp_path):
    p = tmp_path / "big.zip"
    p.write_bytes(b"0" * (2 * M.BYTES_PER_MB))
    M.check_size(p, 3)
    with pytest.raises(M.MailError, match="above the limit"):
        M.check_size(p, 1)


def test_build_message(zip_file):
    body = M.default_body(["img1", "img2"], 5, "App", "9.9")
    assert "img1" in body and "ROIs in total: 5" in body and "9.9" in body
    msg = M.build_message("me@x.org", ["a@x.org", "b@y.cz"], "Subj", body, zip_file)
    parsed = email.message_from_bytes(msg.as_bytes(), policy=policy.default)
    assert parsed["To"] == "a@x.org, b@y.cz" and parsed["Subject"] == "Subj"
    att = next(parsed.iter_attachments())
    assert att.get_filename() == "x.zip" and att.get_content() == zip_file.read_bytes()


@pytest.mark.parametrize("security", ["none"])
def test_smtp_send_to_stub(zip_file, security):
    stub = SmtpStub()
    msg = M.build_message("me@x.org", ["a@x.org", "b@y.cz"], "S", "B", zip_file)
    M.send_smtp(msg, "127.0.0.1", stub.port, security, "user", "pw-secret", 5)
    stub.close()
    assert stub.rcpts == ["a@x.org", "b@y.cz"] and stub.auth == [b"user", b"pw-secret"]
    got = email.message_from_bytes(stub.data, policy=policy.default)
    assert next(got.iter_attachments()).get_content() == zip_file.read_bytes()


def test_smtp_errors_are_mail_errors_without_password(zip_file):
    stub = SmtpStub(auth_ok=False)
    msg = M.build_message("me@x.org", ["a@x.org"], "S", "B", zip_file)
    with pytest.raises(M.MailError, match="535") as ei:
        M.send_smtp(msg, "127.0.0.1", stub.port, "none", "user", "pw-secret", 5)
    stub.close()
    assert "pw-secret" not in str(ei.value)
    with socket.socket() as s:                       # a port nobody listens on
        s.bind(("127.0.0.1", 0))
        free = s.getsockname()[1]
    with pytest.raises(M.MailError, match="SMTP send failed"):
        M.send_smtp(msg, "127.0.0.1", free, "none", "", "", 2)
    with pytest.raises(M.MailError, match="security"):
        M.send_smtp(msg, "h", 25, "tls13", "", "", 2)


class FakeDll:
    def __init__(self, code=0):
        self.code, self.seen = code, None

    def MAPISendMail(self, session, ui, msg_ref, flags, reserved):
        m = msg_ref._obj
        self.seen = {"flags": flags, "subject": m.lpszSubject, "body": m.lpszNoteText,
                     "files": [(m.lpFiles[i].lpszPathName, m.lpFiles[i].lpszFileName) for i in range(m.nFileCount)],
                     "to": [m.lpRecips[i].lpszAddress for i in range(m.nRecipCount)]}
        return self.code


def test_mapi_with_mocked_dll(zip_file):
    dll = FakeDll()
    assert M.send_mapi(zip_file, "Subj", "Body text", ["a@x.org"], dll=dll) is True
    s = dll.seen
    assert s["flags"] == M.MAPI_DIALOG | M.MAPI_LOGON_UI
    assert (s["subject"], s["body"]) == (b"Subj", b"Body text")
    assert s["files"] == [(str(zip_file.resolve()).encode("mbcs" if M.mapi_available() else "utf-8"), b"x.zip")]
    assert s["to"] == [b"SMTP:a@x.org"]


def test_mapi_cancel_and_errors(zip_file):
    assert M.send_mapi(zip_file, "S", "B", dll=FakeDll(M.MAPI_USER_ABORT)) is False
    with pytest.raises(M.MailError, match="attachment not found"):
        M.send_mapi(zip_file, "S", "B", dll=FakeDll(11))
    with pytest.raises(M.MailError, match="code 77"):
        M.send_mapi(zip_file, "S", "B", dll=FakeDll(77))


def test_mapi_missing_client_is_clear_error(zip_file, monkeypatch):
    def no_dll(name):
        raise OSError("not found")
    monkeypatch.setattr(M, "mapi_available", lambda: True)
    monkeypatch.setattr(ctypes, "WinDLL", no_dll, raising=False)
    with pytest.raises(M.MailError, match="No MAPI mail client"):
        M.load_mapi()
    monkeypatch.setattr(M, "mapi_available", lambda: False)
    with pytest.raises(M.MailError, match="Windows only"):
        M.load_mapi()
