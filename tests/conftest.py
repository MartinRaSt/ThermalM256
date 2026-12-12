import copy
from pathlib import Path

import numpy as np
import pytest

from m256app.config import load_config

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "data" / "samples"
SAMPLE_BIN = SAMPLES / "M256_raw_dump_20260512-225235.bin"
SAMPLE_CSV = SAMPLES / "M256_matrix_20260512-225235.csv"


@pytest.fixture
def cfg(tmp_path):
    """Real config.yaml with DB and log redirected into tmp_path."""
    c = load_config()
    c.data = copy.deepcopy(c.data)
    c.data["app"]["db_path"] = str(tmp_path / "test.sqlite")
    c.data["app"]["log_path"] = str(tmp_path / "logs" / "test.log")
    c.data["app"]["user_settings_path"] = str(tmp_path / "user_settings.json")
    c.data["database"]["backup_dir"] = str(tmp_path / "backups")
    c.data["email"]["outbox_dir"] = str(tmp_path / "outbox")
    c.data["export"]["default_dir"] = str(tmp_path / "exports")
    return c


@pytest.fixture
def temps():
    rng = np.random.default_rng(0)
    return rng.uniform(20, 40, (192, 256)).astype(np.float32)


def make_v1_db(path, temps):
    """Create a schema-v1 database (as written by app v1.0.0) with 1 image, 1 ROI, 1 attachment."""
    import json
    import sqlite3

    from m256app import db as D
    con = sqlite3.connect(path)
    con.executescript(D.MIGRATIONS[0])
    con.execute("INSERT INTO images (name, created_at, source, height, width, temps, app_version, note)"
                " VALUES ('old image', '2026-01-01T00:00:00', 'csv', 192, 256, ?, '1.0.0', 'keep me')",
                (temps.astype(np.float32).tobytes(),))
    con.execute("INSERT INTO rois (image_id, name, shape, geometry, color, created_at, updated_at)"
                " VALUES (1, 'R1', 'rect', ?, '#E69F00', 't', 't')",
                (json.dumps({"x": 1, "y": 2, "w": 3, "h": 4}),))
    con.execute("INSERT INTO attachments (image_id, filename, mime, data, created_at)"
                " VALUES (1, 'a.png', 'image/png', x'0102', 't')")
    con.execute("PRAGMA user_version = 1")
    con.commit()
    con.close()
