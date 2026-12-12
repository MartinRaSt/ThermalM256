import numpy as np
import pytest

from m256app import importers as I
from m256app.frame import raw_bytes_to_celsius
from conftest import SAMPLE_BIN, SAMPLE_CSV, SAMPLES


def test_import_bin_and_csv_agree():
    b = I.import_path(SAMPLE_BIN)
    c = I.import_path(SAMPLE_CSV)
    assert b.source == "bin" and c.source == "csv" and b.raw == SAMPLE_BIN.read_bytes()
    assert np.abs(b.temps - c.temps).max() <= 0.006
    assert b.metadata["captured_at"] == "2026-05-12T22:52:35"


def test_csv_wrong_shape_and_garbage(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("1,2,3\n4,5,6\n")
    with pytest.raises(I.ImportFailure, match="192x256"):
        I.import_path(bad)
    bad.write_text("a,b\n")
    with pytest.raises(I.ImportFailure):
        I.import_path(bad)
    nan = tmp_path / "nan.csv"
    nan.write_text("\n".join(",".join(["nan"] * 256) for _ in range(192)))
    with pytest.raises(I.ImportFailure, match="non-finite"):
        I.import_path(nan)


def test_bin_wrong_size(tmp_path):
    p = tmp_path / "x.bin"
    p.write_bytes(b"\0" * 10)
    with pytest.raises(I.ImportFailure, match="197632"):
        I.import_path(p)


def test_plain_images_and_unknown(tmp_path):
    with pytest.raises(I.NoTemperatureData):
        I.import_path(SAMPLES / "M256_snap_20260512-225235.png")     # no sidecar next to it
    jpg = tmp_path / "a.jpg"
    jpg.write_bytes(b"x")
    with pytest.raises(I.NoTemperatureData):
        I.import_path(jpg)
    txt = tmp_path / "a.txt"
    txt.write_text("x")
    with pytest.raises(I.ImportFailure, match="unsupported"):
        I.import_path(txt)
    with pytest.raises(I.ImportFailure, match="not found"):
        I.import_path(tmp_path / "missing.csv")


def test_attachment():
    name, mime, data = I.read_attachment(SAMPLES / "M256_snap_20260512-225235.png")
    assert mime == "image/png" and data[:4] == b"\x89PNG"
    with pytest.raises(I.ImportFailure):
        I.read_attachment(SAMPLE_CSV)


def test_sidecar_prefix():
    assert I.sidecar_prefix("a/3_x_view.png") == "3_x"
    assert I.sidecar_prefix("a/3_x_view_clean.png") == "3_x"
    assert I.sidecar_prefix("a/3_x.png") == "3_x"


def test_invalid_sidecar(tmp_path):
    (tmp_path / "s.json").write_text("{not json")
    (tmp_path / "s_matrix.csv").write_text("1")
    (tmp_path / "s_view.png").write_bytes(b"x")
    with pytest.raises(I.ImportFailure, match="invalid sidecar"):
        I.import_png(tmp_path / "s_view.png")
