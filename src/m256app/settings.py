"""Small user settings file (JSON): last used database, recent databases, SMTP settings (no Qt).

The SMTP password is never part of the settings: only SMTP_FIELDS are accepted and stored.
"""

import json
import os
from pathlib import Path

SMTP_FIELDS = ("host", "port", "security", "username", "sender")


class SettingsError(RuntimeError):
    """The settings file is unreadable or malformed."""


class UserSettings:
    def __init__(self, path, recent_max):
        self.path = Path(path)
        self.recent_max = recent_max
        self.data = {}
        if self.path.is_file():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise SettingsError(f"Cannot read settings file {self.path}: {exc}. "
                                    "Fix or delete the file.") from exc
            if not isinstance(self.data, dict):
                raise SettingsError(f"Settings file {self.path} must contain a JSON object. "
                                    "Fix or delete the file.")

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    # --- databases ---
    def last_db(self):
        return self.data.get("last_db")

    def recent_dbs(self):
        return list(self.data.get("recent_dbs", []))

    def remember_db(self, path):
        """Make `path` the last used database and move it to the top of the recent list."""
        p = str(Path(path).resolve())
        recent = [p] + [r for r in self.recent_dbs() if r != p]
        self.data["last_db"], self.data["recent_dbs"] = p, recent[:self.recent_max]
        self._save()

    # --- SMTP ---
    def smtp(self):
        return dict(self.data.get("smtp", {}))

    def save_smtp(self, values):
        """Store host/port/security/username/sender; any other key (e.g. a password) is refused."""
        extra = set(values) - set(SMTP_FIELDS)
        if extra:
            raise ValueError(f"Refusing to store SMTP fields {sorted(extra)}")
        self.data["smtp"] = dict(values)
        self._save()


def resolve_startup_db(cfg, settings):
    """Database to open at start: the last used one if it still exists, else app.db_path.

    Returns (path, warning); warning is a user-facing text when the remembered file is gone.
    """
    last = settings.last_db()
    if last is None:
        return cfg.path("app", "db_path"), None
    if Path(last).is_file():
        return Path(last), None
    return cfg.path("app", "db_path"), (f"The last used database was not found:\n{last}\n\n"
                                        f"Opening the default database instead.")
