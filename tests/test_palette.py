import numpy as np
import pytest

from m256app import palette


def test_colormap_code():
    assert isinstance(palette.colormap_code("COLORMAP_INFERNO"), int)
    with pytest.raises(ValueError):
        palette.colormap_code("COLORMAP_NOPE")


def test_colorize_endpoints_and_clip():
    code = palette.colormap_code("COLORMAP_JET")
    img = palette.colorize(np.array([[0.0, 10.0, 20.0]], np.float32), code, 0.0, 10.0)
    assert img.shape == (1, 3, 3) and img.dtype == np.uint8
    assert np.array_equal(img[0, 1], img[0, 2])      # above vmax is clipped to the top color
    assert not np.array_equal(img[0, 0], img[0, 1])


def test_flat_range_and_invalid_range():
    code = palette.colormap_code("COLORMAP_JET")
    assert palette.colorize(np.full((2, 2), 5.0, np.float32), code, 5.0, 5.0).shape == (2, 2, 3)
    with pytest.raises(ValueError):
        palette.colorize(np.zeros((2, 2), np.float32), code, 5.0, 1.0)


def test_colorbar_top_is_hot():
    code = palette.colormap_code("COLORMAP_INFERNO")
    bar = palette.colorbar_image(code, 50, 4)
    top = palette.colorize(np.array([[1.0]], np.float32), code, 0.0, 1.0)[0, 0]
    bottom = palette.colorize(np.array([[0.0]], np.float32), code, 0.0, 1.0)[0, 0]
    assert np.array_equal(bar[0, 0], top) and np.array_equal(bar[-1, 0], bottom)
    assert palette.tick_values(0, 10, 3).tolist() == [10, 5, 0]
    assert palette.auto_range(np.array([[1.0, 3.0]])) == (1.0, 3.0)
