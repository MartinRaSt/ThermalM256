"""ZIP packing, e-mail message building, SMTP and Simple MAPI sending (no Qt).

Passwords are only passed as call arguments; they are never stored, logged or put in exceptions.
"""

import ctypes
import logging
import re
import smtplib
import ssl
import sys
import zipfile
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path

from .config import SMTP_SECURITY

log = logging.getLogger("m256app.mail")
_ADDRESS = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")
BYTES_PER_MB = 1024 * 1024
ZIP_MIME = ("application", "zip")

# Simple MAPI constants (mapi.h)
MAPI_LOGON_UI, MAPI_DIALOG = 0x1, 0x8
MAPI_TO = 1
MAPI_USER_ABORT = 1
MAPI_NO_POSITION = 0xFFFFFFFF       # attachment is not rendered inline in the body
MAPI_ERRORS = {2: "general failure", 3: "logon failure", 4: "disk full", 5: "insufficient memory",
               6: "access denied", 8: "too many sessions", 9: "too many files", 10: "too many recipients",
               11: "attachment not found", 12: "attachment open failure", 13: "attachment write failure",
               14: "unknown recipient", 15: "bad recipient type", 25: "invalid recipients",
               26: "not supported"}


class MailError(RuntimeError):
    """Packing or sending failed (message is user-facing)."""


# ---------------------------------------------------------------- ZIP and message
def zip_directory(src_dir, zip_path):
    """Zip all files below `src_dir` (sorted, relative names). Returns the ZIP path."""
    src_dir, zip_path = Path(src_dir), Path(zip_path)
    files = sorted(p for p in src_dir.rglob("*") if p.is_file())
    if not files:
        raise MailError(f"Nothing to pack: {src_dir} contains no files")
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in files:
            zf.write(p, p.relative_to(src_dir).as_posix())
    return zip_path


def parse_recipients(text):
    """Comma separated addresses -> list; every address is validated (MailError otherwise)."""
    # an unparsable piece is kept as is so that it fails the check below
    addrs = [parseaddr(p)[1] or p.strip() for p in text.split(",") if p.strip()]
    bad = [a for a in addrs if not _ADDRESS.match(a)]
    if not addrs or bad:
        raise MailError("Invalid recipient address(es): " + (", ".join(bad) if bad else "none given"))
    return addrs


def check_size(path, max_mb):
    size = Path(path).stat().st_size
    if size > max_mb * BYTES_PER_MB:
        raise MailError(f"The ZIP is {size / BYTES_PER_MB:.1f} MB, above the limit of {max_mb} MB "
                        f"(email.max_attachment_mb). Reduce the content or save it to disk instead.")


def default_body(image_names, n_rois, app_name, app_version):
    names = "\n".join(f"  - {n}" for n in image_names)
    return (f"Thermal data exported from {app_name} {app_version}.\n\n"
            f"Images ({len(image_names)}):\n{names}\nROIs in total: {n_rois}\n")


def build_message(sender, recipients, subject, body, zip_path):
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = sender, ", ".join(recipients), subject
    msg.set_content(body)
    zip_path = Path(zip_path)
    msg.add_attachment(zip_path.read_bytes(), maintype=ZIP_MIME[0], subtype=ZIP_MIME[1],
                       filename=zip_path.name)
    return msg


# ---------------------------------------------------------------- SMTP
def send_smtp(msg, host, port, security, username, password, timeout_s):
    """Send via SMTP. security in config.SMTP_SECURITY; username empty = no authentication."""
    if security not in SMTP_SECURITY:
        raise MailError(f"Unknown SMTP security '{security}' (expected one of {SMTP_SECURITY})")
    if not host:
        raise MailError("SMTP host is empty")
    log.info("SMTP send to %s via %s:%s (%s), auth=%s", msg["To"], host, port, security, bool(username))
    try:
        if security == "ssl":
            server = smtplib.SMTP_SSL(host, port, timeout=timeout_s, context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(host, port, timeout=timeout_s)
        with server:
            if security == "starttls":
                server.starttls(context=ssl.create_default_context())
            if username:
                server.login(username, password)
            server.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        raise MailError(f"SMTP send failed ({host}:{port}, {security}): {exc}") from exc


# ---------------------------------------------------------------- Simple MAPI
class MapiFileDesc(ctypes.Structure):
    _fields_ = [("ulReserved", ctypes.c_uint32), ("flFlags", ctypes.c_uint32),
                ("nPosition", ctypes.c_uint32), ("lpszPathName", ctypes.c_char_p),
                ("lpszFileName", ctypes.c_char_p), ("lpFileType", ctypes.c_void_p)]


class MapiRecipDesc(ctypes.Structure):
    _fields_ = [("ulReserved", ctypes.c_uint32), ("ulRecipClass", ctypes.c_uint32),
                ("lpszName", ctypes.c_char_p), ("lpszAddress", ctypes.c_char_p),
                ("ulEIDSize", ctypes.c_uint32), ("lpEntryID", ctypes.c_void_p)]


class MapiMessage(ctypes.Structure):
    _fields_ = [("ulReserved", ctypes.c_uint32), ("lpszSubject", ctypes.c_char_p),
                ("lpszNoteText", ctypes.c_char_p), ("lpszMessageType", ctypes.c_char_p),
                ("lpszDateReceived", ctypes.c_char_p), ("lpszConversationID", ctypes.c_char_p),
                ("flFlags", ctypes.c_uint32), ("lpOriginator", ctypes.POINTER(MapiRecipDesc)),
                ("nRecipCount", ctypes.c_uint32), ("lpRecips", ctypes.POINTER(MapiRecipDesc)),
                ("nFileCount", ctypes.c_uint32), ("lpFiles", ctypes.POINTER(MapiFileDesc))]


def mapi_available():
    return sys.platform == "win32"


def load_mapi():
    """The real mapi32.dll with the MAPISendMail prototype set; MailError when unavailable."""
    if not mapi_available():
        raise MailError("Simple MAPI is available on Windows only")
    try:
        dll = ctypes.WinDLL("mapi32.dll")
        fn = dll.MAPISendMail
    except (OSError, AttributeError) as exc:
        raise MailError(f"No MAPI mail client is installed (mapi32.dll / MAPISendMail unavailable: "
                        f"{exc}). Use SMTP or save the ZIP to disk.") from exc
    fn.argtypes = [ctypes.c_size_t, ctypes.c_size_t, ctypes.POINTER(MapiMessage), ctypes.c_uint32,
                   ctypes.c_uint32]
    fn.restype = ctypes.c_uint32
    return dll


def _ansi(text, what):
    try:
        return text.encode("mbcs" if sys.platform == "win32" else "utf-8")
    except UnicodeEncodeError as exc:
        raise MailError(f"{what} contains characters the ANSI MAPI interface cannot carry: {text!r}") from exc


def send_mapi(zip_path, subject, body, recipients=(), dll=None):
    """Open the default mail client's compose window with the ZIP attached.

    `dll` (anything with MAPISendMail) is injectable for tests. Returns False when the user cancelled.
    """
    zip_path = Path(zip_path).resolve()
    dll = dll if dll is not None else load_mapi()
    f = MapiFileDesc(0, 0, MAPI_NO_POSITION, _ansi(str(zip_path), "ZIP path"),
                     _ansi(zip_path.name, "ZIP name"), None)
    recips = (MapiRecipDesc * max(len(recipients), 1))()
    for r, addr in zip(recips, recipients):
        r.ulRecipClass, r.lpszName = MAPI_TO, _ansi(addr, "address")
        r.lpszAddress = _ansi("SMTP:" + addr, "address")
    msg = MapiMessage(0, _ansi(subject, "Subject"), _ansi(body, "Body"), None, None, None, 0, None,
                      len(recipients), recips, 1, ctypes.pointer(f))
    code = dll.MAPISendMail(0, 0, ctypes.byref(msg), MAPI_DIALOG | MAPI_LOGON_UI, 0)
    if code == 0:
        return True
    if code == MAPI_USER_ABORT:
        return False
    raise MailError(f"MAPI mail client refused the message: {MAPI_ERRORS.get(code, 'error')} (code {code})")
