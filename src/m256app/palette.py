"""Temperature -> color mapping and colorbar rendering (no Qt)."""

import cv2
import numpy as np


def colormap_code(cmap_constant):
    """Resolve an OpenCV constant name such as 'COLORMAP_INFERNO' to its integer code."""
    code = getattr(cv2, cmap_constant, None)
    if not isinstance(code, int):
        raise ValueError(f"Unknown OpenCV colormap constant: {cmap_constant}")
    return code


def auto_range(temps):
    """(min, max) of a temperature matrix."""
    return float(np.min(temps)), float(np.max(temps))


def _index_image(temps, vmin, vmax):
    if not vmax >= vmin:
        raise ValueError(f"Invalid range: vmin={vmin}, vmax={vmax}")
    span = vmax - vmin
    if span == 0:
        return np.zeros(temps.shape, np.uint8)  # flat range maps to the lowest color
    norm = np.clip((temps - vmin) / span, 0.0, 1.0)
    return np.rint(norm * 255).astype(np.uint8)


def colorize(temps, cmap, vmin, vmax):
    """Apply colormap `cmap` (OpenCV code) to `temps` over [vmin, vmax]; returns RGB uint8 (H, W, 3)."""
    bgr = cv2.applyColorMap(_index_image(temps, vmin, vmax), cmap)
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)


def colorbar_image(cmap, height, width):
    """RGB uint8 (height, width, 3) colorbar, highest temperature at the top."""
    ramp = np.linspace(255, 0, height).round().astype(np.uint8).reshape(-1, 1)
    bgr = cv2.applyColorMap(np.repeat(ramp, width, axis=1), cmap)
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)


def tick_values(vmin, vmax, n_ticks):
    """n_ticks values evenly spread from vmax (first) to vmin (last)."""
    return np.linspace(vmax, vmin, n_ticks)
