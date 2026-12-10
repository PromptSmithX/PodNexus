import io

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.artwork.contracts import Box, Canvas
from app.artwork.processors import (
    ProcessorError,
    align,
    inspect_image,
    normalize,
    photo_mask,
    recolor,
    remove_flat_background,
)


def png(image):
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def pixels(data):
    return np.array(Image.open(io.BytesIO(data)).convert("RGBA"))


def test_recolor_geometry_alpha_protected_and_determinism():
    image = Image.new("RGBA", (80, 60), (220, 80, 40, 113))
    ImageDraw.Draw(image).rectangle((15, 10, 40, 30), fill=(90, 90, 90, 255))
    mask = Image.new("RGBA", image.size)
    ImageDraw.Draw(mask).rectangle((0, 0, 12, 12), fill="white")
    original = pixels(png(image))
    output = recolor(png(image), "#0080ff", protected_mask=png(mask))
    actual = pixels(output)
    assert actual.shape == original.shape
    assert np.array_equal(actual[:, :, 3], original[:, :, 3])
    assert np.array_equal(actual[:13, :13], original[:13, :13])
    assert np.array_equal(actual[10:31, 15:41], original[10:31, 15:41])
    assert not np.array_equal(actual[40, 40], original[40, 40])
    assert recolor(png(image), "#0080ff", protected_mask=png(mask)) == output
    with pytest.raises(ProcessorError, match="mask_dimensions"):
        recolor(png(image), "#ff0000", protected_mask=png(Image.new("RGBA", (2, 2))))


@pytest.mark.parametrize("shape", ["ellipse", "rounded_rect", "rect"])
def test_mask_coverage_and_edges(shape):
    box = Box(x=10, y=20, w=80, h=60)
    result = photo_mask(box, shape, 10)
    alpha = pixels(result)[:, :, 3]
    assert alpha.shape == (60, 80)
    assert alpha[30, 40] == 255
    if shape != "rect":
        assert alpha[0, 0] == 0
        assert np.any((alpha > 0) & (alpha < 255))
        assert 0.6 < alpha.mean() / 255 < 1
    else:
        assert np.all(alpha == 255)
    assert result == photo_mask(box, shape, 10)


def test_background_connectivity_and_explicit_seeds():
    image = Image.new("RGB", (100, 100), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 20, 79, 79), fill="red")
    draw.rectangle((35, 35, 64, 64), fill="white")
    output, meta = remove_flat_background(png(image))
    actual = pixels(output)
    assert actual[0, 0, 3] == 0
    assert tuple(actual[50, 50]) == (255, 255, 255, 255)
    assert 0.6 < meta["removed_fraction"] < 0.7
    seeded, _ = remove_flat_background(png(image), extra_seed_boxes=[Box(x=45, y=45, w=5, h=5)])
    assert pixels(seeded)[50, 50, 3] == 0
    assert output == remove_flat_background(png(image))[0]
    with pytest.raises(ProcessorError, match="ambiguous_background"):
        remove_flat_background(png(Image.new("RGB", (40, 40), "white")))
    draw.line((0, 0, 99, 0), fill="black")
    with pytest.raises(ProcessorError, match="ambiguous_background"):
        remove_flat_background(png(image))


def test_normalize_align_and_inspection_guards(monkeypatch):
    image = Image.new("RGBA", (40, 20), "red")
    result, meta = normalize(png(image), Canvas(width=100, height=100))
    assert inspect_image(result)["width"] == 100
    assert meta["scale"] == 5 and meta["upscaled"]
    assert result == normalize(png(image), Canvas(width=100, height=100))[0]
    result, _ = align(png(image), Box(x=0, y=0, w=100, h=100))
    actual = pixels(result)
    assert actual[0, 50, 3] == 0 and actual[50, 50, 3] == 255
    with pytest.raises(ProcessorError):
        inspect_image(b"<svg></svg>")
    oversized = png(Image.new("RGB", (9001, 1)))
    with pytest.raises(ProcessorError, match="image_too_large"):
        inspect_image(oversized)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 10)
    with pytest.raises(ProcessorError, match="invalid_image"):
        inspect_image(png(image))
