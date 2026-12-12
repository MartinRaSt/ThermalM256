import numpy as np
import pytest

from m256app import frame
from conftest import SAMPLE_BIN, SAMPLE_CSV


def test_sample_bin_matches_csv():
    data = SAMPLE_BIN.read_bytes()
    assert len(data) == frame.RAW_SIZE
    diff = np.abs(frame.raw_bytes_to_celsius(data) - np.loadtxt(SAMPLE_CSV, delimiter=",")).max()
    assert diff <= 0.006


def test_dshow_layout_equals_msmf():
    msmf = np.frombuffer(SAMPLE_BIN.read_bytes(), np.uint8).reshape(1, -1)
    rows = msmf.reshape(frame.FULL_ROWS, -1)
    dshow = np.zeros((frame.FULL_ROWS, frame.WIDTH, 3), np.uint8).reshape(frame.FULL_ROWS, -1)
    dshow[:, :rows.shape[1]] = rows
    dshow = dshow.reshape(frame.FULL_ROWS, frame.WIDTH, 3)
    assert np.array_equal(frame.frame_to_celsius(dshow), frame.frame_to_celsius(msmf))
    assert frame.frame_to_raw_bytes(dshow) == frame.frame_to_raw_bytes(msmf) == SAMPLE_BIN.read_bytes()


def test_known_value():
    raw = np.zeros((frame.FULL_ROWS, frame.WIDTH), "<u2")
    raw[frame.THERMAL_START, 0] = int(300.0 * 64)       # 300 K
    t = frame.frame_to_celsius(raw.view(np.uint8).reshape(1, -1))
    assert t[0, 0] == pytest.approx(300.0 - 273.15, abs=1e-4)


def test_bad_shape_fails_loud():
    with pytest.raises(ValueError):
        frame.frame_to_celsius(np.zeros((10, 10), np.uint8))
    with pytest.raises(ValueError):
        frame.raw_bytes_to_celsius(b"123")


def test_open_camera_failure(monkeypatch):
    class Dead:
        def __init__(self, *a):
            pass
        def isOpened(self):
            return False
        def release(self):
            pass
    monkeypatch.setattr(frame.cv2, "VideoCapture", Dead)
    with pytest.raises(RuntimeError, match="No M256 camera"):
        frame.open_camera(3)
