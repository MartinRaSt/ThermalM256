"""Camera access and raw frame parsing for the AMPBANK M256 (no Qt)."""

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


def frame_to_raw_bytes(frame):
    """Normalize a camera frame (MSMF or DSHOW layout) to the MSMF byte layout (RAW_SIZE bytes)."""
    if frame.size == RAW_SIZE:
        return np.ascontiguousarray(frame).tobytes()
    if frame.ndim == 3 and frame.shape[0] == FULL_ROWS:
        return np.ascontiguousarray(frame.reshape(FULL_ROWS, -1)[:, :WIDTH * 2]).tobytes()
    raise ValueError(f"Unexpected frame shape {frame.shape}")


def raw_bytes_to_celsius(data):
    """Parse a RAW_SIZE byte string (as stored in the DB / .bin dumps) to a Celsius matrix."""
    if len(data) != RAW_SIZE:
        raise ValueError(f"Raw frame must be {RAW_SIZE} bytes, got {len(data)}")
    return frame_to_celsius(np.frombuffer(data, dtype=np.uint8).reshape(1, -1))
