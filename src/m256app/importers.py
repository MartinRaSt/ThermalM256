"""Import of temperature data (CSV, raw .bin, app-exported PNG sidecar) and image attachments (no Qt)."""

import json
import mimetypes
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

from .frame import HEIGHT, RAW_SIZE, WIDTH, raw_bytes_to_celsius
from .roi import Roi, shape_from_geometry

SIDECAR_SCHEMA = 1
VIEW_SUFFIXES = ("_view_clean", "_view")   # suffixes of PNG stems written by the exporter
_STAMP = re.compile(r"(\d{8})-(\d{6})")    # M256_*_YYYYMMDD-HHMMSS naming of camera dumps


class ImportFailure(Exception):
    """A file could not be imported (message is user-facing)."""


class NoTemperatureData(ImportFailure):
    """A file carries no temperatures (plain image or PNG without sidecar); may be attached instead."""

    def __init__(self, path, message):
        super().__init__(message)
        self.path = Path(path)


@dataclass
class ImportedImage:
    temps: np.ndarray
    source: str
    name: str
    source_path: str
    raw: bytes = None
    metadata: dict = field(default_factory=dict)   # subset of db.META_FIELDS (without name)
    rois: list = field(default_factory=list)


def _stamp_to_iso(stem):
    m = _STAMP.search(stem)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").isoformat(timespec="seconds")
    except ValueError:
        return None


def load_matrix_csv(path):
    """Read a comma separated (HEIGHT x WIDTH) Celsius matrix; strict shape and finiteness checks."""
    try:
        temps = np.loadtxt(path, delimiter=",", dtype=np.float32, ndmin=2)
    except (ValueError, OSError) as exc:
        raise ImportFailure(f"{Path(path).name}: cannot read matrix CSV ({exc})") from exc
    if temps.shape != (HEIGHT, WIDTH):
        raise ImportFailure(f"{Path(path).name}: expected {HEIGHT}x{WIDTH} matrix, got "
                            f"{temps.shape[0]}x{temps.shape[1]}")
    if not np.all(np.isfinite(temps)):
        raise ImportFailure(f"{Path(path).name}: matrix contains non-finite values")
    return temps


def import_csv(path):
    path = Path(path)
    return ImportedImage(load_matrix_csv(path), "csv", path.stem, str(path),
                         metadata={"captured_at": _stamp_to_iso(path.stem)})


def import_bin(path):
    path = Path(path)
    data = path.read_bytes()
    if len(data) != RAW_SIZE:
        raise ImportFailure(f"{path.name}: raw dump must be {RAW_SIZE} bytes, got {len(data)}")
    return ImportedImage(raw_bytes_to_celsius(data), "bin", path.stem, str(path), raw=data,
                         metadata={"captured_at": _stamp_to_iso(path.stem)})


def sidecar_prefix(png_path):
    """Prefix shared by the files of one export: PNG stem without the exporter's view suffix."""
    stem = Path(png_path).stem
    for suffix in VIEW_SUFFIXES:
        if stem.endswith(suffix):
            return stem[:-len(suffix)]
    return stem


def import_png(path):
    """Import a PNG exported by this app via its `<prefix>.json` and `<prefix>_matrix.csv` files."""
    path = Path(path)
    prefix = path.with_name(sidecar_prefix(path))
    sidecar, matrix = (prefix.with_name(prefix.name + ".json"),
                       prefix.with_name(prefix.name + "_matrix.csv"))
    if not (sidecar.is_file() and matrix.is_file()):
        raise NoTemperatureData(path, f"{path.name}: no sidecar ({sidecar.name} + {matrix.name}); "
                                      "a plain image carries no temperatures")
    try:
        doc = json.loads(sidecar.read_text(encoding="utf-8"))
        if doc["schema"] != SIDECAR_SCHEMA:
            raise ImportFailure(f"{sidecar.name}: unsupported sidecar schema {doc['schema']}")
        image = doc["image"]
        rois = [Roi(shape_from_geometry(r["shape"], r["geometry"]), r["name"], r["color"])
                for r in doc["rois"]]
    except (KeyError, TypeError, ValueError) as exc:   # JSONDecodeError is a ValueError
        raise ImportFailure(f"{sidecar.name}: invalid sidecar ({exc!r})") from exc
    meta = {k: image.get(k) for k in ("captured_at", "emissivity", "reflected_temp_c",
                                      "ambient_temp_c", "distance_m", "note", "tags")}
    meta = {k: v for k, v in meta.items() if v is not None}
    return ImportedImage(load_matrix_csv(matrix), "png", image.get("name", prefix.name), str(path),
                         metadata=meta, rois=rois)


def import_path(path):
    """Dispatch by suffix; raises ImportFailure / NoTemperatureData."""
    path = Path(path)
    if not path.is_file():
        raise ImportFailure(f"{path}: file not found")
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return import_csv(path)
    if suffix == ".bin":
        return import_bin(path)
    if suffix == ".png":
        return import_png(path)
    if suffix in (".jpg", ".jpeg"):
        raise NoTemperatureData(path, f"{path.name}: a plain image carries no temperatures")
    raise ImportFailure(f"{path.name}: unsupported file type '{suffix}'")


def read_attachment(path):
    """(filename, mime, bytes) of an image file to be stored as an attachment."""
    path = Path(path)
    mime = mimetypes.guess_type(path.name)[0]
    if mime is None or not mime.startswith("image/"):
        raise ImportFailure(f"{path.name}: only image files can be attached")
    return path.name, mime, path.read_bytes()
