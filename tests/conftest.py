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
    return c


@pytest.fixture
def temps():
    rng = np.random.default_rng(0)
    return rng.uniform(20, 40, (192, 256)).astype(np.float32)
