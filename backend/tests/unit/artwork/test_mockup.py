import io

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.artwork import mockup


def photo_array(width=400, height=300, colour=(150, 110, 70)):
    rng = np.random.default_rng(1)
    base = np.full((height, width, 3), colour, np.float32)
    base += rng.normal(0, 6, (height, width, 1))
    return np.clip(base, 0, 255).astype(np.uint8)


def art_png(size=(120, 60), pad=20):
    image = Image.new("RGBA", (size[0] + 2 * pad, size[1] + 2 * pad))
    ImageDraw.Draw(image).rectangle(
        (pad, pad, pad + size[0] - 1, pad + size[1] - 1), fill="#ffffff"
    )
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def test_box_and_crop_rect_geometry_is_clamped():
    rect = mockup.box_to_px({"x": 400, "y": 400, "w": 200, "h": 100}, 400, 300)
    assert rect == (160, 120, 80, 30)
    crop = mockup.crop_rect(rect, 400, 300)
    # 35% of the size on each side
    assert crop == (160 - 28, 120 - 10, 80 + 56, 30 + 20)
    # a box at the photo edge stays inside
    edge = mockup.box_to_px({"x": 900, "y": 900, "w": 100, "h": 100}, 400, 300)
    x, y, w, h = mockup.crop_rect(edge, 400, 300)
    assert x + w <= 400 and y + h <= 300 and x >= 0 and y >= 0


def test_load_photo_limits_long_side_and_is_rgb():
    big = Image.new("RGB", (3200, 1600), "white")
    out = io.BytesIO()
    big.save(out, "JPEG")
    photo = mockup.load_photo(out.getvalue())
    assert photo.shape == (800, 1600, 3)
    with pytest.raises(mockup.MockupError):
        mockup.load_photo(b"not an image")


def test_paste_back_changes_only_the_crop_rectangle():
    photo = photo_array()
    rect = (100, 80, 120, 90)
    cleaned = np.full((90, 120, 3), (150, 110, 70), np.uint8)
    result, method = mockup.paste_back(photo, cleaned, rect)
    assert result.shape == photo.shape
    assert method == "seamless_clone"
    outside = np.ones(photo.shape[:2], bool)
    outside[80:170, 100:220] = False
    assert np.array_equal(result[outside], photo[outside])


def test_paste_back_resizes_without_stretching_and_falls_back_for_tiny_crops():
    photo = photo_array()
    wide = np.full((90, 200, 3), (150, 110, 70), np.uint8)
    result, _ = mockup.paste_back(photo, wide, (100, 80, 120, 90))
    assert result.shape == photo.shape
    tiny, method = mockup.paste_back(photo, np.zeros((6, 6, 3), np.uint8), (10, 10, 8, 8))
    assert method == "feathered_alpha" and tiny.shape == photo.shape


def test_art_bbox_and_fit_into_box_keep_aspect_and_centre():
    art = mockup.art_bbox(art_png((120, 60)))
    assert art.size == (120, 60)
    fitted, (x, y) = mockup.fit_into_box(art, (100, 100, 100, 100))
    assert fitted.size == (100, 50)
    assert (x, y) == (100, 125)
    tall, (x, y) = mockup.fit_into_box(Image.new("RGBA", (20, 100)), (0, 0, 100, 50))
    assert tall.size == (10, 50) and (x, y) == (45, 0)
    with pytest.raises(mockup.MockupError):
        mockup.art_bbox(_empty_png())


def _empty_png():
    out = io.BytesIO()
    Image.new("RGBA", (10, 10)).save(out, "PNG")
    return out.getvalue()


@pytest.mark.parametrize("technique", ["printed", "engraved", "embossed", "embroidered", "other"])
def test_blend_changes_only_near_the_design(technique):
    base = photo_array()
    art = Image.new("RGBA", (60, 30), (255, 255, 255, 255))
    result = mockup.blend_design(base, art, (170, 135), technique, "#402010")
    assert result.shape == base.shape and result.dtype == np.uint8
    inside = result[135:165, 170:230].astype(int)
    assert np.abs(inside - base[135:165, 170:230].astype(int)).mean() > 5
    far = np.ones(base.shape[:2], bool)
    far[125:175, 160:240] = False
    assert np.array_equal(result[far], base[far])


def test_engraved_keeps_material_texture_and_printed_keeps_design_colour():
    base = photo_array()
    art = Image.new("RGBA", (60, 30), (255, 255, 255, 255))
    engraved = mockup.blend_design(base, art, (170, 135), "engraved", "#402010")
    patch = engraved[140:160, 180:220].astype(float)
    assert patch.std() > 0.5  # grain survives
    assert patch[..., 0].mean() < base[140:160, 180:220, 0].mean()  # darker burnt tone
    red = Image.new("RGBA", (60, 30), (220, 20, 20, 255))
    printed = mockup.blend_design(base, red, (170, 135), "printed", None)
    assert printed[140:160, 180:220, 0].mean() > 190
    assert printed[140:160, 180:220, 1].mean() < 60


def test_render_mockup_returns_bounded_jpeg():
    base = photo_array(2000, 1000)
    data = mockup.render_mockup(base, art_png(), (800, 400, 300, 200), "engraved", "#303030")
    image = Image.open(io.BytesIO(data))
    assert image.format == "JPEG" and max(image.size) <= mockup.MAX_PHOTO_SIDE
