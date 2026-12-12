"""SQLite storage of images, ROIs and attachments (no Qt).

Schema version lives in PRAGMA user_version; MIGRATIONS[i] upgrades version i to i+1.
Temperatures are stored as float32 C-order bytes and validated on read.
Also: verified online backup, restore, read-only inspection of database files, key/value meta table.
"""

import json
import os
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

from .roi import Roi, shape_from_geometry
from .version import __version__

SOURCES = ("camera", "csv", "bin", "png")
META_FIELDS = ("name", "captured_at", "emissivity", "reflected_temp_c", "ambient_temp_c",
               "distance_m", "note", "tags")
_FLOAT_META = ("emissivity", "reflected_temp_c", "ambient_temp_c", "distance_m")

MIGRATIONS = [
    """
    CREATE TABLE images (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        created_at TEXT NOT NULL,
        captured_at TEXT,
        source TEXT NOT NULL CHECK (source IN ('camera','csv','bin','png')),
        source_path TEXT,
        height INTEGER NOT NULL,
        width INTEGER NOT NULL,
        temps BLOB NOT NULL,
        raw BLOB,
        emissivity REAL,
        reflected_temp_c REAL,
        ambient_temp_c REAL,
        distance_m REAL,
        note TEXT NOT NULL DEFAULT '',
        tags TEXT NOT NULL DEFAULT '',
        app_version TEXT NOT NULL
    );
    CREATE TABLE rois (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        image_id INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        shape TEXT NOT NULL,   -- validated against the ROI shape registry
        geometry TEXT NOT NULL,
        color TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX idx_rois_image ON rois(image_id);
    CREATE TABLE attachments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        image_id INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
        filename TEXT NOT NULL,
        mime TEXT NOT NULL,
        data BLOB NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE INDEX idx_attachments_image ON attachments(image_id);
    """,
    # v2: key/value table (last backup time, ...)
    """
    CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """,
]
TABLES = ("images", "rois", "attachments")      # tables that carry user data (compared by backups)
STAMP_FORMAT = "%Y%m%d-%H%M%S"                  # timestamp in generated file names
PART_SUFFIX = ".part"                           # backups are written under this name, then renamed
META_LAST_BACKUP = "last_backup"


class DatabaseError(RuntimeError):
    """Corrupted data or unusable database."""


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def stamp():
    return datetime.now().strftime(STAMP_FORMAT)


def app_schema_version():
    """Newest schema version this application can read and write."""
    return len(MIGRATIONS)


@dataclass
class FileInfo:
    """Read-only facts about a database file (see inspect_file)."""
    path: Path
    schema_version: int
    integrity: list         # rows of PRAGMA integrity_check (["ok"] when healthy)
    counts: dict            # TABLES -> row count, None when the M256 tables are missing


def inspect_file(path):
    """Open a database file read-only and report schema version, integrity and row counts."""
    path = Path(path)
    if not path.is_file():
        raise DatabaseError(f"File not found: {path}")
    try:
        con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            integrity = [r[0] for r in con.execute("PRAGMA integrity_check")]
            version = con.execute("PRAGMA user_version").fetchone()[0]
            names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            counts = ({t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}
                      if set(TABLES) <= names else None)
        finally:
            con.close()
    except sqlite3.DatabaseError as exc:
        raise DatabaseError(f"{path} is not a readable SQLite database: {exc}") from exc
    return FileInfo(path, version, integrity, counts)


def validate_file(path):
    """Check that `path` is a healthy M256 database this application can open/restore; returns FileInfo."""
    info = inspect_file(path)
    if info.integrity != ["ok"]:
        raise DatabaseError(f"{path} failed the integrity check: {'; '.join(info.integrity[:3])}")
    if info.counts is None:
        raise DatabaseError(f"{path} is a SQLite file but not an M256 Thermal Studio database")
    if info.schema_version > app_schema_version():
        raise DatabaseError(f"{path} has schema v{info.schema_version}, newer than this application "
                            f"(supports up to v{app_schema_version()}); update the application")
    return info


@dataclass
class ImageRecord:
    """One stored image (full record including the temperature matrix)."""
    id: int
    name: str
    created_at: str
    captured_at: str
    source: str
    source_path: str
    temps: np.ndarray
    raw: bytes
    emissivity: float
    reflected_temp_c: float
    ambient_temp_c: float
    distance_m: float
    note: str
    tags: str
    app_version: str

    def metadata(self):
        return {k: getattr(self, k) for k in META_FIELDS}


def _decode_temps(blob, h, w):
    if blob is None or len(blob) != h * w * 4:
        got = None if blob is None else len(blob)
        raise DatabaseError(f"Corrupted temperature blob: expected {h * w * 4} bytes, got {got}")
    return np.frombuffer(blob, dtype=np.float32).reshape(h, w).copy()


def _clean_meta(meta):
    unknown = set(meta) - set(META_FIELDS)
    if unknown:
        raise ValueError(f"Unknown metadata fields: {sorted(unknown)}")
    out = dict(meta)
    for k in _FLOAT_META:
        if out.get(k) is not None:
            out[k] = float(out[k])
    return out


class Database:
    """Thin SQLite wrapper. Single-threaded use (GUI thread)."""

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(self.path, isolation_level=None)  # explicit transactions
        try:
            self.con.execute("PRAGMA foreign_keys = ON")
            self.con.row_factory = sqlite3.Row
            self._migrate()
        except sqlite3.DatabaseError as exc:
            self.con.close()
            raise DatabaseError(f"{self.path} is not a usable SQLite database: {exc}") from exc
        except BaseException:
            self.con.close()        # release the file (Windows keeps it locked otherwise)
            raise

    def close(self):
        self.con.close()

    @contextmanager
    def transaction(self):
        self.con.execute("BEGIN")
        try:
            yield
        except BaseException:
            self.con.execute("ROLLBACK")
            raise
        self.con.execute("COMMIT")

    def _migrate(self):
        """Upgrade an older schema: backup first, then all steps in ONE transaction (all or nothing)."""
        version, target = self.schema_version(), app_schema_version()
        if version > target:
            raise DatabaseError(f"Database schema v{version} is newer than this application "
                                f"(supports up to v{target})")
        if version == target:
            return
        if version > 0:     # v0 = brand new file, nothing to lose
            self.backup(self.path.with_name(f"{self.path.stem}.pre_v{version}_{stamp()}.sqlite"),
                        record=False)
        script = "BEGIN;" + "".join(MIGRATIONS[v] + f"PRAGMA user_version = {v + 1};"
                                    for v in range(version, target)) + "COMMIT;"
        try:
            self.con.executescript(script)
        except sqlite3.Error as exc:
            if self.con.in_transaction:
                self.con.execute("ROLLBACK")
            raise DatabaseError(f"Migration v{version} -> v{target} failed, database left unchanged: "
                                f"{exc}") from exc

    # --- backup / restore / info ---
    def counts(self):
        return {t: self.con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}

    def get_meta(self, key):
        row = self.con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return None if row is None else row["value"]

    def set_meta(self, key, value):
        with self.transaction():
            self.con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))

    def backup(self, target, record=True):
        """Consistent copy via the SQLite online backup API, verified before it gets its final name.

        Verification (failure = DatabaseError, nothing is left at `target`): integrity_check is ok and
        the image/ROI/attachment counts equal the source. `record` stores the time in the meta table.
        """
        target = Path(target)
        if target.resolve() == self.path.resolve():
            raise DatabaseError("The backup target must differ from the open database file")
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + PART_SUFFIX)
        part.unlink(missing_ok=True)
        try:
            dst = sqlite3.connect(part)
            try:
                self.con.backup(dst)
            finally:
                dst.close()
            info = inspect_file(part)
            if info.integrity != ["ok"] or info.counts != self.counts() \
                    or info.schema_version != self.schema_version():
                raise DatabaseError(f"Backup verification failed for {target}: integrity={info.integrity[:3]}, "
                                    f"counts={info.counts} (source {self.counts()})")
            os.replace(part, target)
        except sqlite3.Error as exc:
            raise DatabaseError(f"Backup to {target} failed: {exc}") from exc
        finally:
            part.unlink(missing_ok=True)
        if record:
            self.set_meta(META_LAST_BACKUP, now_iso())
        return info

    def restore_from(self, backup_path, safety_path):
        """Replace the content of this database by a validated backup; returns the backup's FileInfo.

        The current content is saved to `safety_path` first (a failing safety copy aborts the restore).
        """
        info = validate_file(backup_path)
        if Path(backup_path).resolve() == self.path.resolve():
            raise DatabaseError("Cannot restore the open database from itself")
        self.backup(safety_path)
        src = sqlite3.connect(f"{Path(backup_path).resolve().as_uri()}?mode=ro", uri=True)
        try:
            src.backup(self.con)
        except sqlite3.Error as exc:
            raise DatabaseError(f"Restore from {backup_path} failed (current database kept, safety copy "
                                f"at {safety_path}): {exc}") from exc
        finally:
            src.close()
        if self.counts() != info.counts:
            raise DatabaseError(f"Restore verification failed: counts {self.counts()} != {info.counts}; "
                                f"safety copy at {safety_path}")
        self._migrate()
        return info

    def info(self):
        """Facts shown in the database info dialog."""
        return {"path": self.path, "size_bytes": self.path.stat().st_size,
                "schema_version": self.schema_version(), "app_schema_version": app_schema_version(),
                "counts": self.counts(), "sqlite_version": sqlite3.sqlite_version,
                "last_backup": self.get_meta(META_LAST_BACKUP)}

    def schema_version(self):
        return self.con.execute("PRAGMA user_version").fetchone()[0]

    # --- images ---
    def add_image(self, temps, source, name, source_path=None, raw=None, **meta):
        """Insert an image; `meta` may contain META_FIELDS (except name). Returns the new id."""
        if source not in SOURCES:
            raise ValueError(f"Unknown source '{source}'")
        temps = np.ascontiguousarray(temps, dtype=np.float32)
        if temps.ndim != 2:
            raise ValueError(f"Temperature matrix must be 2-D, got shape {temps.shape}")
        m = _clean_meta(meta)
        h, w = temps.shape
        with self.transaction():
            cur = self.con.execute(
                "INSERT INTO images (name, created_at, captured_at, source, source_path, height, width,"
                " temps, raw, emissivity, reflected_temp_c, ambient_temp_c, distance_m, note, tags,"
                " app_version) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (name, now_iso(), m.get("captured_at"), source, source_path and str(source_path),
                 h, w, temps.tobytes(), raw, m.get("emissivity"), m.get("reflected_temp_c"),
                 m.get("ambient_temp_c"), m.get("distance_m"), m.get("note", ""), m.get("tags", ""),
                 __version__))
        return cur.lastrowid

    def get_image(self, image_id):
        row = self.con.execute("SELECT * FROM images WHERE id=?", (image_id,)).fetchone()
        if row is None:
            raise KeyError(f"No image with id {image_id}")
        return ImageRecord(
            id=row["id"], name=row["name"], created_at=row["created_at"],
            captured_at=row["captured_at"], source=row["source"], source_path=row["source_path"],
            temps=_decode_temps(row["temps"], row["height"], row["width"]), raw=row["raw"],
            emissivity=row["emissivity"], reflected_temp_c=row["reflected_temp_c"],
            ambient_temp_c=row["ambient_temp_c"], distance_m=row["distance_m"], note=row["note"],
            tags=row["tags"], app_version=row["app_version"])

    def get_temps(self, image_id):
        row = self.con.execute("SELECT temps, height, width FROM images WHERE id=?",
                               (image_id,)).fetchone()
        if row is None:
            raise KeyError(f"No image with id {image_id}")
        return _decode_temps(row["temps"], row["height"], row["width"])

    def list_images(self, search=""):
        """Rows (id, name, created_at, source, tags) newest first, filtered by name/tags/note substring."""
        sql = "SELECT id, name, created_at, source, tags FROM images"
        args = ()
        if search:
            like = f"%{search}%"
            sql += " WHERE name LIKE ? OR tags LIKE ? OR note LIKE ?"
            args = (like, like, like)
        return self.con.execute(sql + " ORDER BY id DESC", args).fetchall()

    def update_metadata(self, image_id, **meta):
        """Update any of META_FIELDS."""
        m = _clean_meta(meta)
        if not m:
            return
        with self.transaction():
            cur = self.con.execute(
                f"UPDATE images SET {', '.join(f'{k}=?' for k in m)} WHERE id=?", (*m.values(), image_id))
        if cur.rowcount != 1:
            raise KeyError(f"No image with id {image_id}")

    def delete_image(self, image_id):
        with self.transaction():
            self.con.execute("DELETE FROM images WHERE id=?", (image_id,))

    # --- ROIs ---
    def list_rois(self, image_id):
        rows = self.con.execute("SELECT * FROM rois WHERE image_id=? ORDER BY id", (image_id,)).fetchall()
        return [Roi(shape_from_geometry(r["shape"], json.loads(r["geometry"])), r["name"], r["color"],
                    id=r["id"]) for r in rows]

    def save_rois(self, image_id, rois):
        """Make the stored ROIs of an image equal to `rois` (update/insert/delete); sets new ids."""
        ts = now_iso()
        with self.transaction():
            existing = {r["id"] for r in self.con.execute("SELECT id FROM rois WHERE image_id=?", (image_id,))}
            keep = {r.id for r in rois if r.id is not None}
            if not keep <= existing:
                raise DatabaseError(f"ROI ids {sorted(keep - existing)} do not belong to image {image_id}")
            for rid in existing - keep:
                self.con.execute("DELETE FROM rois WHERE id=?", (rid,))
            for r in rois:
                geom = json.dumps(r.shape.to_geometry())
                if r.id is None:
                    r.id = self.con.execute(
                        "INSERT INTO rois (image_id, name, shape, geometry, color, created_at, updated_at)"
                        " VALUES (?,?,?,?,?,?,?)",
                        (image_id, r.name, r.shape.kind, geom, r.color, ts, ts)).lastrowid
                else:
                    self.con.execute("UPDATE rois SET name=?, shape=?, geometry=?, color=?, updated_at=?"
                                     " WHERE id=?", (r.name, r.shape.kind, geom, r.color, ts, r.id))

    # --- attachments ---
    def add_attachment(self, image_id, filename, mime, data):
        with self.transaction():
            cur = self.con.execute(
                "INSERT INTO attachments (image_id, filename, mime, data, created_at) VALUES (?,?,?,?,?)",
                (image_id, filename, mime, data, now_iso()))
        return cur.lastrowid

    def list_attachments(self, image_id):
        """Rows (id, filename, mime, data) of an image."""
        return self.con.execute("SELECT id, filename, mime, data FROM attachments WHERE image_id=?"
                                " ORDER BY id", (image_id,)).fetchall()
