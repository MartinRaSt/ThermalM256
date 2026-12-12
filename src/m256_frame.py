"""Camera access and raw frame parsing for the AMPBANK M256 (shared by GUI and tests)."""

import cv2
import numpy as np

WIDTH, HEIGHT = 256, 192
FULL_ROWS = 386             # 192 visual + 2 metadata + 192 thermal rows
THERMAL_START = 194
RAW_SIZE = WIDTH * FULL_ROWS * 2   # 197,632 bytes (MSMF 1D buffer)
BACKENDS = {"MSMF": cv2.CAP_MSMF, "DSHOW": cv2.CAP_DSHOW}


def open_camera(index):
    """Open camera `index`, trying MSMF then DSHOW. Returns (cap, backend name) or raises."""
    for name, backend in BACKENDS.items():
        cap = cv2.VideoCapture(index + backend)
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_CONVERT_RGB, 0)
            ok, frame = cap.read()
            if ok and (frame.size == RAW_SIZE or frame.shape[0] == FULL_ROWS):
                return cap, name
        cap.release()
    raise RuntimeError(f"No M256 camera found at index {index} (tried MSMF, DSHOW).")


def frame_to_celsius(frame):
    """Convert one raw camera frame (MSMF (1, 197632) or DSHOW (386, 256, 3)) to a 192x256 Celsius matrix."""
    if frame.size == RAW_SIZE:
        # MSMF: 2 bytes per pixel, little-endian uint16
        th = frame.reshape(FULL_ROWS, WIDTH * 2)[THERMAL_START:]
    elif frame.ndim == 3 and frame.shape[0] == FULL_ROWS:
        # DSHOW: each 768-byte row holds 512 meaningful bytes
        th = frame.reshape(FULL_ROWS, -1)[THERMAL_START:, :WIDTH * 2]
    else:
        raise ValueError(f"Unexpected frame shape {frame.shape}")
    raw16 = np.ascontiguousarray(th).view("<u2").reshape(HEIGHT, WIDTH)
    return raw16.astype(np.float32) / 64.0 - 273.15


def colorize(temps, colormap=cv2.COLORMAP_INFERNO):
    """Min-max normalize temperatures and apply an OpenCV colormap; returns an RGB uint8 image."""
    lo, hi = float(temps.min()), float(temps.max())
    norm = ((temps - lo) / max(hi - lo, 1e-6) * 255).astype(np.uint8)
    return cv2.cvtColor(cv2.applyColorMap(norm, colormap), cv2.COLOR_BGR2RGB)


if __name__ == "__main__":
    # Self-check: parsing a stored raw dump must reproduce the matrix saved with it.
    from pathlib import Path
    samples = Path(__file__).resolve().parent.parent / "data" / "samples"
    # The 224926 sample CSV was written by an older parser (thermal start row 192, includes metadata rows).
    for dump in [samples / "M256_raw_dump_20260512-225235.bin"]:
        frame = np.fromfile(dump, dtype=np.uint8).reshape(1, -1)
        csv = dump.with_name(dump.name.replace("raw_dump", "matrix").replace(".bin", ".csv"))
        expected = np.loadtxt(csv, delimiter=",")
        diff = np.abs(frame_to_celsius(frame) - expected).max()
        assert diff <= 0.006, f"{dump.name}: max diff {diff}"
        print(f"OK {dump.name}: max diff {diff:.4f} C")
