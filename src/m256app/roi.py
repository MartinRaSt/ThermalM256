"""ROI model, pixel masks and statistics (pure numpy, no Qt).

Geometry is in sensor pixel coordinates (floats). Pixel (c, r) covers [c, c+1) x [r, r+1) and
belongs to a shape iff its center (c+0.5, r+0.5) is inside. New shapes: subclass `Shape`,
decorate with `@register_shape`, and implement the abstract methods.
"""

from dataclasses import dataclass, field

import numpy as np

SHAPES = {}   # kind -> Shape subclass

STAT_KEYS = ("n_pixels", "area_px", "min", "max", "mean", "median", "std", "range",
             "p05", "p25", "p75", "p95", "iqr", "sum", "x_min", "y_min", "x_max", "y_max",
             "bbox_x", "bbox_y", "bbox_w", "bbox_h")


def register_shape(cls):
    """Class decorator adding a shape type to the registry under `cls.kind`."""
    SHAPES[cls.kind] = cls
    return cls


def _pixel_centers(h, w):
    return np.arange(w) + 0.5, np.arange(h) + 0.5


class Shape:
    """Interface of a ROI geometry."""

    kind = None

    @classmethod
    def from_geometry(cls, geometry):
        raise NotImplementedError

    def to_geometry(self):
        """JSON-serializable geometry."""
        raise NotImplementedError

    def mask(self, h, w):
        """Boolean (h, w) mask of pixels whose centers are inside."""
        raise NotImplementedError

    def area(self):
        raise NotImplementedError

    def bbox(self):
        """(x, y, w, h) of the geometry."""
        raise NotImplementedError

    def translated(self, dx, dy):
        raise NotImplementedError

    def clamped(self, w, h):
        """Copy with all coordinates clipped to [0, w] x [0, h]."""
        raise NotImplementedError


@register_shape
@dataclass(frozen=True)
class Rect(Shape):
    x: float
    y: float
    w: float
    h: float
    kind = "rect"

    def __post_init__(self):
        vals = (self.x, self.y, self.w, self.h)
        if not all(np.isfinite(vals)):
            raise ValueError(f"Non-finite rectangle: {vals}")
        if self.w < 0 or self.h < 0:
            raise ValueError("Rectangle width and height must be >= 0 (use Rect.from_corners)")

    @classmethod
    def from_corners(cls, x0, y0, x1, y1):
        return cls(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))

    @classmethod
    def from_geometry(cls, geometry):
        return cls.from_corners(geometry["x"], geometry["y"],
                                geometry["x"] + geometry["w"], geometry["y"] + geometry["h"])

    def to_geometry(self):
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h}

    def mask(self, h, w):
        cx, cy = _pixel_centers(h, w)
        in_x = (cx >= self.x) & (cx < self.x + self.w)   # half-open bounds
        in_y = (cy >= self.y) & (cy < self.y + self.h)
        return in_y[:, None] & in_x[None, :]

    def area(self):
        return self.w * self.h

    def bbox(self):
        return (self.x, self.y, self.w, self.h)

    def translated(self, dx, dy):
        return Rect(self.x + dx, self.y + dy, self.w, self.h)

    def clamped(self, w, h):
        return Rect.from_corners(min(max(self.x, 0.0), w), min(max(self.y, 0.0), h),
                                 min(max(self.x + self.w, 0.0), w), min(max(self.y + self.h, 0.0), h))


@register_shape
class Polygon(Shape):
    kind = "polygon"

    def __init__(self, points):
        pts = np.asarray(points, dtype=np.float64)
        if pts.ndim != 2 or pts.shape[1] != 2 or len(pts) < 3:
            raise ValueError("Polygon needs at least 3 (x, y) points")
        if not np.all(np.isfinite(pts)):
            raise ValueError("Non-finite polygon vertex")
        self.points = pts

    def __eq__(self, other):
        return isinstance(other, Polygon) and np.array_equal(self.points, other.points)

    __hash__ = None

    def __repr__(self):
        return f"Polygon({self.points.tolist()})"

    @classmethod
    def from_geometry(cls, geometry):
        return cls(geometry)

    def to_geometry(self):
        return self.points.tolist()

    def mask(self, h, w):
        # Even-odd rule, vectorized over the pixel grid, looping over edges only.
        cx, cy = _pixel_centers(h, w)
        px, py = np.meshgrid(cx, cy)
        inside = np.zeros((h, w), bool)
        x1, y1 = self.points[:, 0], self.points[:, 1]
        x2, y2 = np.roll(x1, -1), np.roll(y1, -1)
        for ax, ay, bx, by in zip(x1, y1, x2, y2):
            straddle = (ay > py) != (by > py)           # edge crosses the horizontal ray
            if not straddle.any():
                continue
            x_cross = ax + (py - ay) * (bx - ax) / (by - ay)  # horizontal edges never straddle
            inside ^= straddle & (px < x_cross)
        return inside

    def area(self):
        x, y = self.points[:, 0], self.points[:, 1]
        return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))

    def bbox(self):
        lo, hi = self.points.min(axis=0), self.points.max(axis=0)
        return (float(lo[0]), float(lo[1]), float(hi[0] - lo[0]), float(hi[1] - lo[1]))

    def translated(self, dx, dy):
        return Polygon(self.points + [dx, dy])

    def clamped(self, w, h):
        return Polygon(np.clip(self.points, [0.0, 0.0], [w, h]))


def shape_from_geometry(kind, geometry):
    """Build a shape of registered `kind` from stored geometry."""
    if kind not in SHAPES:
        raise ValueError(f"Unknown ROI shape '{kind}' (known: {sorted(SHAPES)})")
    return SHAPES[kind].from_geometry(geometry)


def translate_within(shape, dx, dy, w, h):
    """Translate `shape` by (dx, dy), limiting the shift so its bbox stays inside [0,w] x [0,h]."""
    bx, by, bw, bh = shape.bbox()
    dx = min(max(dx, -bx), w - (bx + bw)) if bw <= w else 0.0
    dy = min(max(dy, -by), h - (by + bh)) if bh <= h else 0.0
    return shape.translated(dx, dy)


@dataclass(eq=False)
class Roi:
    """A named, colored shape. `id` is the DB id (None until saved); `export` is a UI flag."""
    shape: Shape
    name: str
    color: str
    id: int = None
    export: bool = field(default=True, compare=False)

    def copy(self, keep_id=False):
        return Roi(shape_from_geometry(self.shape.kind, self.shape.to_geometry()), self.name,
                   self.color, self.id if keep_id else None, self.export)


def compute_stats(temps, mask, shape=None):
    """Statistics (deg C) of `temps` over boolean `mask`; dict with keys STAT_KEYS.

    `shape` supplies area_px and bbox; for the whole image (shape=None) both come from the matrix.
    Empty masks give n_pixels = 0 and NaN everywhere else (no exception).
    """
    h, w = temps.shape
    if shape is None:
        area, bbox = float(h * w), (0.0, 0.0, float(w), float(h))
    else:
        area, bbox = float(shape.area()), shape.bbox()
    out = dict.fromkeys(STAT_KEYS, float("nan"))
    out.update(area_px=area, bbox_x=bbox[0], bbox_y=bbox[1], bbox_w=bbox[2], bbox_h=bbox[3])
    n = int(mask.sum())
    out["n_pixels"] = n
    if n == 0:
        return out
    vals = temps[mask].astype(np.float64)
    p05, p25, med, p75, p95 = np.percentile(vals, [5, 25, 50, 75, 95])  # linear interpolation
    ys, xs = np.nonzero(mask)           # row-major order, matches vals
    i_min, i_max = int(np.argmin(vals)), int(np.argmax(vals))   # first occurrence on ties
    out.update(min=float(vals[i_min]), max=float(vals[i_max]), mean=float(vals.mean()),
               median=float(med), std=float(vals.std()), range=float(vals[i_max] - vals[i_min]),
               p05=float(p05), p25=float(p25), p75=float(p75), p95=float(p95),
               iqr=float(p75 - p25), sum=float(vals.sum()),
               x_min=int(xs[i_min]), y_min=int(ys[i_min]), x_max=int(xs[i_max]), y_max=int(ys[i_max]))
    return out


def roi_stats(temps, roi):
    """Statistics of one Roi on a temperature matrix."""
    return compute_stats(temps, roi.shape.mask(*temps.shape), roi.shape)


def full_stats(temps):
    """Statistics of the whole image (pseudo-ROI 'FULL')."""
    return compute_stats(temps, np.ones(temps.shape, bool), None)
