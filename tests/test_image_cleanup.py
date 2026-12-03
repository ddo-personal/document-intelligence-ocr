"""Tests for image clean-up: thresholding and tilt detection."""

import pytest
from PIL import Image, ImageDraw

from image_cleanup import deskew, estimate_skew, otsu_threshold


def fake_page(width=1200, height=1600):
    """A white page with rows of dark 'text' blocks, like a printed form."""
    page = Image.new("L", (width, height), 245)
    d = ImageDraw.Draw(page)
    for row in range(14):
        y = 150 + row * 90
        x = 120
        for word in range(9):
            w = 40 + (row * 7 + word * 13) % 70
            d.rectangle([x, y, x + w, y + 22], fill=30)
            x += w + 25
    return page


def test_otsu_threshold_separates_ink_from_paper():
    img = Image.new("L", (100, 100), 230)                     # paper
    ImageDraw.Draw(img).rectangle([0, 0, 49, 99], fill=40)    # ink
    t = otsu_threshold(img)
    assert 40 <= t < 230


def test_straight_page_has_no_tilt():
    assert abs(estimate_skew(fake_page())) <= 0.1


@pytest.mark.parametrize("tilt", [-2.5, -1.2, 1.0, 2.3])
def test_estimate_skew_finds_the_tilt(tilt):
    tilted = fake_page().rotate(tilt, resample=Image.BICUBIC, fillcolor=245)
    # The answer is the rotation that undoes the tilt, so it has the opposite sign.
    assert estimate_skew(tilted) == pytest.approx(-tilt, abs=0.15)


def test_deskew_returns_same_size_image_and_angle():
    tilted = fake_page().rotate(1.5, resample=Image.BICUBIC, fillcolor=245)
    straight, angle = deskew(tilted)
    assert straight.size == tilted.size
    assert angle == pytest.approx(-1.5, abs=0.15)
