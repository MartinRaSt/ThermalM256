"""SQLite storage of images, ROIs and attachments (no Qt).

Schema version lives in PRAGMA user_version; MIGRATIONS[i] upgrades version i to i+1.
Temperatures are stored as float32 C-order bytes and validated on read.
"""

import json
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
]


class DatabaseError(RuntimeError):
    """Corrupted data or unusable database."""


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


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
        self.con.execute("PRAGMA foreign_keys = ON")
        self.con.row_factory = sqlite3.Row
        self._migrate()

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
        version = self.con.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise DatabaseError(f"Database schema v{version} is newer than this application "
                                f"(supports up to v{len(MIGRATIONS)})")
        for v in range(version, len(MIGRATIONS)):
            self.con.executescript("BEGIN;" + MIGRATIONS[v] + f"PRAGMA user_version = {v + 1};COMMIT;")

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
