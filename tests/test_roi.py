import math

import numpy as np
import pytest

from m256app import roi as R


def grid(h, w):
    """value = row * w + col"""
    return np.arange(h * w, dtype=np.float32).reshape(h, w)


def test_rect_stats_hand_computed():
    t = grid(4, 5)
    # Pixel centers 1.5..3.5 (cols 1,2,3) and 1.5, 2.5 (rows 1,2): values 6,7,8,11,12,13
    s = R.compute_stats(t, R.Rect(1, 1, 3, 2).mask(4, 5), R.Rect(1, 1, 3, 2))
    assert s["n_pixels"] == 6 and s["area_px"] == 6
    assert (s["min"], s["max"], s["sum"], s["range"]) == (6, 13, 57, 7)
    assert s["mean"] == pytest.approx(9.5)
    assert s["median"] == pytest.approx(9.5)
    assert s["std"] == pytest.approx(math.sqrt(41.5 / 6))        # population std
    assert (s["p05"], s["p25"], s["p75"], s["p95"]) == pytest.approx((6.25, 7.25, 11.75, 12.75))
    assert s["iqr"] == pytest.approx(4.5)
    assert (s["x_min"], s["y_min"], s["x_max"], s["y_max"]) == (1, 1, 3, 2)
    assert (s["bbox_x"], s["bbox_y"], s["bbox_w"], s["bbox_h"]) == (1, 1, 3, 2)


def test_rect_half_open_center_rule():
    t = grid(4, 5)
    # [0.5, 1.5): center 0.5 is inside (inclusive lower bound), 1.5 is outside
    m = R.Rect(0.5, 0, 1, 1).mask(4, 5)
    assert m.sum() == 1 and m[0, 0]
    # [0.6, 1.6): only center 1.5
    m = R.Rect(0.6, 0, 1, 1).mask(4, 5)
    assert m.sum() == 1 and m[0, 1]
    assert R.compute_stats(t, m)["mean"] == 1.0


def test_triangle_polygon_hand_computed():
    t = grid(4, 5)
    tri = R.Polygon([(0, 0), (4, 0), (0, 4)])
    # centers with cx + cy < 4  <=>  r + c < 3 (r + c == 3 lies on the hypotenuse: excluded)
    s = R.compute_stats(t, tri.mask(4, 5), tri)
    # pixels (r,c): (0,0)(0,1)(0,2)(1,0)(1,1)(2,0) -> values 0,1,2,5,6,10
    assert s["n_pixels"] == 6 and s["area_px"] == pytest.approx(8.0)
    assert s["sum"] == 24 and s["mean"] == pytest.approx(4.0) and s["median"] == pytest.approx(3.5)
    assert (s["min"], s["max"]) == (0, 10)
    assert (s["x_max"], s["y_max"]) == (0, 2)


def test_non_convex_u_polygon():
    t = grid(6, 6)
    # U shape: top bar rows 0-1 over all columns, two legs cols 0-1 and 4-5 down to the bottom
    u = R.Polygon([(0, 0), (6, 0), (6, 6), (4, 6), (4, 2), (2, 2), (2, 6), (0, 6)])
    mask = u.mask(6, 6)
    gap = np.zeros((6, 6), bool)
    gap[2:, 2:4] = True                      # the notch between the legs
    assert np.array_equal(mask, ~gap)
    s = R.compute_stats(t, mask, u)
    assert s["n_pixels"] == 28 and s["area_px"] == pytest.approx(28.0)
    # total 0..35 = 630, notch = sum_{r=2..5}(6r+2 + 6r+3) = 188
    assert s["sum"] == 630 - 188
    assert s["mean"] == pytest.approx(442 / 28)
    assert (s["min"], s["max"]) == (0, 35)


def test_empty_roi_gives_nan_not_exception():
    t = grid(4, 5)
    for shape in (R.Rect(0.6, 0.6, 0.2, 0.2), R.Rect(10, 10, 3, 3),
                  R.Polygon([(0.6, 0.6), (0.8, 0.6), (0.7, 0.8)])):
        s = R.compute_stats(t, shape.mask(4, 5), shape)
        assert s["n_pixels"] == 0
        assert all(math.isnan(s[k]) for k in ("min", "max", "mean", "median", "std", "p05", "x_min"))
        assert not math.isnan(s["area_px"])


def test_full_stats():
    t = grid(4, 5)
    s = R.full_stats(t)
    assert s["n_pixels"] == 20 and s["area_px"] == 20 and s["sum"] == 190
    assert s["mean"] == pytest.approx(9.5) and (s["bbox_w"], s["bbox_h"]) == (5, 4)


def test_tie_takes_first_row_major():
    t = np.zeros((3, 3), np.float32)
    s = R.compute_stats(t, np.ones((3, 3), bool))
    assert (s["x_min"], s["y_min"], s["x_max"], s["y_max"]) == (0, 0, 0, 0)


def test_rect_normalization_and_validation():
    assert R.Rect.from_corners(5, 4, 1, 2) == R.Rect(1, 2, 4, 2)
    assert R.Rect.from_geometry({"x": 5, "y": 4, "w": -4, "h": -2}) == R.Rect(1, 2, 4, 2)
    with pytest.raises(ValueError):
        R.Rect(0, 0, -1, 1)
    with pytest.raises(ValueError):
        R.Polygon([(0, 0), (1, 1)])
    with pytest.raises(ValueError):
        R.Polygon([(0, 0), (1, 1), (float("nan"), 0)])
    with pytest.raises(ValueError):
        R.shape_from_geometry("circle", {})


def test_geometry_roundtrip_and_registry():
    assert set(R.SHAPES) >= {"rect", "polygon"}
    for shape in (R.Rect(1, 2, 3, 4), R.Polygon([(0, 0), (3, 0), (1, 2)])):
        assert R.shape_from_geometry(shape.kind, shape.to_geometry()) == shape


def test_clamp_and_translate_within():
    assert R.Rect(-2, -1, 10, 10).clamped(6, 4) == R.Rect(0, 0, 6, 4)
    p = R.Polygon([(-1, 0), (3, 0), (3, 9)]).clamped(6, 4)
    assert p.points.min() >= 0 and p.points[:, 1].max() == 4
    moved = R.translate_within(R.Rect(1, 1, 2, 2), 100, -100, 6, 4)
    assert moved == R.Rect(4, 0, 2, 2)


def test_roi_copy_drops_id():
    r = R.Roi(R.Rect(0, 0, 1, 1), "a", "#000000", id=7)
    c = r.copy()
    assert c.id is None and c.shape == r.shape and c.shape is not r.shape
    assert r.copy(keep_id=True).id == 7
