import io

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

from app.artwork.contracts import Box, Canvas
from app.artwork.processors import (
    ProcessorError,
    align,
    contact_shadow,
    inspect_image,
    masked_merge,
    normalize,
    photo_mask,
    recolor,
    remove_flat_background,
    separate_layer,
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
    # A protect mask at another size is scaled onto the image instead of failing.
    assert recolor(png(image), "#ff0000", protected_mask=png(Image.new("RGBA", (2, 2))))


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


def test_mono_engrave_makes_single_colour_mark():
    from app.artwork.processors import mono_engrave

    image = Image.new("RGBA", (40, 40), (255, 255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((5, 5, 20, 20), fill=(30, 20, 10, 255))  # dark
    draw.rectangle((25, 25, 35, 35), fill=(150, 90, 40, 255))  # mid-tone brown
    out = np.asarray(Image.open(io.BytesIO(mono_engrave(png(image), "#112233"))).convert("RGBA"))
    assert out[10, 10].tolist() == [0x11, 0x22, 0x33, 255]
    assert out[38, 2, 3] == 0  # light background is transparent
    assert (out[:, :, :3] == [0x11, 0x22, 0x33]).all()
    with pytest.raises(ProcessorError):
        mono_engrave(png(image), "red")


def test_mono_engrave_flat_white_stays_empty():
    from app.artwork.processors import mono_engrave

    out = np.asarray(
        Image.open(
            io.BytesIO(mono_engrave(png(Image.new("RGBA", (8, 8), "white")), "#000000"))
        ).convert("RGBA")
    )
    assert out[:, :, 3].max() == 0


def _sheet_image(items, size=400, fill="#222222"):
    image = Image.new("RGBA", (size, size), (255, 255, 255, 255))
    draw = ImageDraw.Draw(image)
    for shape in items:
        draw.ellipse(shape, fill=fill)
    return png(image)


def test_variant_sheet_grid_is_detected():
    from app.artwork.processors import detect_variant_sheet

    grid = _sheet_image(
        [(20, 20, 180, 180), (220, 20, 380, 180), (20, 220, 180, 380), (220, 220, 380, 380)]
    )
    found = detect_variant_sheet(grid)
    assert found is not None and found["components"] == 4


def test_single_mark_with_banner_and_text_is_not_a_sheet():
    from app.artwork.processors import detect_variant_sheet

    image = Image.new("RGBA", (400, 400), (255, 255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.ellipse((100, 40, 300, 240), fill="#222222")  # emblem
    draw.rectangle((60, 270, 340, 310), fill="#222222")  # banner
    for number in range(8):  # letters below
        draw.rectangle((90 + number * 28, 335, 104 + number * 28, 365), fill="#222222")
    assert detect_variant_sheet(png(image)) is None


def test_transparent_single_design_and_empty_image_are_not_sheets():
    from app.artwork.processors import detect_variant_sheet

    image = Image.new("RGBA", (300, 300))
    ImageDraw.Draw(image).ellipse((50, 50, 250, 250), fill=(10, 10, 10, 255))
    assert detect_variant_sheet(png(image)) is None
    assert detect_variant_sheet(png(Image.new("RGBA", (100, 100), "white"))) is None


def test_transparent_sheet_of_three_is_detected():
    from app.artwork.processors import detect_variant_sheet

    image = Image.new("RGBA", (600, 300))
    draw = ImageDraw.Draw(image)
    for left in (10, 210, 410):
        draw.rectangle((left, 80, left + 160, 220), fill=(10, 10, 10, 255))
    assert detect_variant_sheet(png(image)) is not None


def test_recolor_from_moves_main_colour_only_and_reaches_white():
    import cv2
    import numpy as np

    from app.artwork.processors import recolor_from

    art = np.zeros((40, 80, 4), np.uint8)
    for x in range(40):  # navy with shading, left half
        shade = 0.6 + 0.8 * x / 40
        art[:, x] = (0, round(0x22 * shade), round(0x44 * shade), 255)
    art[:, 40:] = (139, 80, 40, 255)  # brown ball, right half
    art[:5, :] = (0, 0, 0, 0)  # transparent band
    out = np.asarray(
        Image.open(
            __import__("io").BytesIO(recolor_from(png(Image.fromarray(art)), "#002244", "#ffffff"))
        )
    )
    lab = cv2.cvtColor(out[..., :3].astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    assert lab[20, 30, 0] > 85  # white target gives a light design
    assert lab[20, 30, 0] - lab[20, 2, 0] > 5  # shading survives
    assert np.abs(out[20, 60, :3].astype(int) - (139, 80, 40)).max() <= 2  # brown stays
    assert np.array_equal(out[..., 3], art[..., 3])


def _scene(size=(240, 200)):
    """A synthetic scene: a vertical gradient with a darker floor band."""
    ramp = np.linspace(170, 215, size[1], dtype=np.uint8)[:, None]
    base = np.dstack([np.repeat(ramp, size[0], axis=1)] * 3)
    base[140:, :, :] = (120, 110, 100)
    return Image.fromarray(base)


def _with_subject(scene, colour=(205, 160, 90)):
    image = scene.copy()
    ImageDraw.Draw(image).ellipse((80, 70, 160, 150), fill=colour)
    return image


def _textured(size=(320, 240), seed=3):
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0 : size[1], 0 : size[0]]
    base = np.stack(
        [
            120 + 30 * np.sin(xx / 17.0),
            130 + 25 * np.cos(yy / 13.0),
            110 + 20 * np.sin((xx + yy) / 23.0),
        ],
        axis=2,
    )
    base += rng.normal(0, 3, base.shape)
    return Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))


def _subject(image, box=(110, 70, 210, 170), colour=(205, 150, 80)):
    out = image.copy()
    draw = ImageDraw.Draw(out)
    draw.ellipse(box, fill=colour)
    x0, y0, x1, y1 = box
    draw.ellipse((x0 + 25, y0 + 20, x0 + 45, y0 + 40), fill=(40, 30, 20))
    draw.line((x0 + 20, y1 - 25, x1 - 20, y1 - 35), fill=(120, 80, 40), width=4)
    return out


def _on_key(option_box, key=(0, 255, 0), shift=(0, 0), scale=1.0, size=(320, 240), **kw):
    """The subject alone on a flat key colour, optionally shifted and scaled."""
    plain = Image.new("RGB", size, (1, 1, 1))
    subject = _subject(plain, option_box, **kw)
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).ellipse(option_box, fill=255)
    layer = Image.new("RGB", size, key)
    layer.paste(subject, (0, 0), mask)
    if shift != (0, 0) or scale != 1.0:
        import cv2

        matrix = np.array(
            [
                [scale, 0, shift[0] + (1 - scale) * size[0] / 2],
                [0, scale, shift[1] + (1 - scale) * size[1] / 2],
            ],
            np.float32,
        )
        warped = cv2.warpAffine(
            np.array(layer),
            matrix,
            size,
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=key,
        )
        layer = Image.fromarray(warped)
    return layer


def _halo(out):
    import cv2

    alpha = out[:, :, 3]
    rgb = out[:, :, :3].astype(np.float32)
    edge = (alpha > 0) & (alpha < 255)
    white = rgb.mean(axis=2)
    risky = edge & (white > 245) & (alpha < 200)
    weight = cv2.blur((alpha >= 200).astype(np.float32), (7, 7))
    inside = cv2.blur(white * (alpha >= 200), (7, 7)) / np.maximum(weight, 1e-3)
    risky &= (weight <= 0) | (white > inside + 6)
    return int(risky.sum())


def _bbox(mask):
    ys, xs = np.nonzero(mask)
    return xs.min(), ys.min(), xs.max(), ys.max()


BOX = (110, 70, 210, 170)


@pytest.mark.parametrize("key", [(0, 255, 0), (255, 0, 255)])
def test_separate_layer_registers_the_shifted_element_without_spill(key):
    option = _subject(_textured(), BOX)
    sep = _on_key(BOX, key=key, shift=(7, -5), scale=1.02)
    hexkey = "#{:02X}{:02X}{:02X}".format(*key)
    data, details = separate_layer(png(sep), png(option), hexkey)
    out = pixels(data)
    assert out.shape == (240, 320, 4)
    truth = np.zeros((240, 320), np.uint8)
    truth_img = Image.fromarray(truth)
    ImageDraw.Draw(truth_img).ellipse(BOX, fill=255)
    truth = np.array(truth_img) > 0
    solid = out[:, :, 3] > 200
    tx0, ty0, tx1, ty1 = _bbox(truth)
    x0, y0, x1, y1 = _bbox(solid)
    assert max(abs(tx0 - x0), abs(ty0 - y0), abs(tx1 - x1), abs(ty1 - y1)) <= 1
    assert (
        details["method"].startswith("ecc")
        and details["shadow"]
        and details["key"].lower() == hexkey.lower()
    )
    edge = (out[:, :, 3] > 0) & (out[:, :, 3] < 255) & ~(truth == 0)
    rgb = out[:, :, :3].astype(int)
    if key[1] == 255:
        assert (rgb[edge][:, 1] <= np.maximum(rgb[edge][:, 0], rgb[edge][:, 2]) + 3).all()
    else:
        assert (np.minimum(rgb[edge][:, 0], rgb[edge][:, 2]) <= rgb[edge][:, 1] + 3).all()
    assert _halo(out) == 0


def test_separate_layer_falls_back_to_template_matching(monkeypatch):
    import cv2

    from app.artwork import processors

    def broken(*args, **kwargs):
        raise cv2.error("no convergence")

    monkeypatch.setattr(processors, "_ecc_register", broken)
    option = _subject(_textured(), BOX)
    sep = _on_key(BOX, shift=(6, 4))
    data, details = separate_layer(png(sep), png(option), "#00FF00")
    assert details["method"] == "template"
    solid = pixels(data)[:, :, 3] > 200
    x0, y0, x1, y1 = _bbox(solid)
    assert max(abs(x0 - 110), abs(y0 - 70), abs(x1 - 210), abs(y1 - 170)) <= 3


def test_separate_layer_accepts_a_small_subject():
    box = (150, 100, 172, 124)  # about 0.8% of the canvas
    option = _subject(_textured(), box)
    sep = _on_key(box)
    data, details = separate_layer(png(sep), png(option), "#00FF00")
    assert 0.003 < details["share"] < 0.02
    assert (pixels(data)[:, :, 3] > 200).any()


def test_separate_layer_accepts_mismatch_and_too_large_and_rejects_empty():
    option = _subject(_textured(), BOX)
    other = Image.new("RGB", (320, 240), (0, 255, 0))
    ImageDraw.Draw(other).rectangle((110, 70, 210, 170), fill=(20, 40, 220))
    _, meta = separate_layer(png(other), png(option), "#00FF00")
    assert "fidelity_warning" in meta
    with pytest.raises(ProcessorError, match="separation_empty"):
        separate_layer(png(Image.new("RGB", (320, 240), (0, 255, 0))), png(option), "#00FF00")
    ring = Image.new("RGB", (320, 240), (0, 255, 0))
    ImageDraw.Draw(ring).rectangle((20, 20, 300, 220), fill=(200, 100, 50))
    _, ring_meta = separate_layer(png(ring), png(option), "#00FF00")
    assert "separation_too_large" in ring_meta


def test_separate_layer_detects_an_image_returned_unchanged():
    option = _subject(_textured(), BOX)
    with pytest.raises(ProcessorError, match="separation_ignored"):
        separate_layer(png(option), png(option), "#00FF00")
    # a flat background of another colour is not the key either
    other = _on_key(BOX, key=(255, 0, 255))
    with pytest.raises(ProcessorError, match="separation_ignored"):
        separate_layer(png(other), png(option), "#00FF00")


def test_a_separation_ignored_image_is_drawn_again():
    from app.artwork.executor import REGENERATE_CODES

    assert "separation_ignored" in REGENERATE_CODES


def test_separate_layer_resizes_a_differently_sized_separation():
    option = _subject(_textured(), BOX)
    sep = _on_key(BOX).resize((640, 480), Image.Resampling.LANCZOS)
    data, details = separate_layer(png(sep), png(option), "#00FF00")
    assert pixels(data).shape == (240, 320, 4) and details["dx"] < 1.5


def _shifted(image, dx, dy, size=None):
    import cv2

    size = size or image.size
    matrix = np.array([[1, 0, dx], [0, 1, dy]], np.float32)
    warped = cv2.warpAffine(
        np.array(image), matrix, size, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
    )
    return Image.fromarray(warped)


@pytest.mark.parametrize("base_scale", [1, 2])
def test_separate_layer_registers_the_option_image_onto_the_base(base_scale):
    option = _subject(_textured(), BOX)
    sep = _on_key(BOX)
    # The base is the same picture drawn a few pixels away (and maybe larger), as Muse edits are.
    base = _shifted(option, 6, 4)
    if base_scale != 1:
        base = base.resize((320 * base_scale, 240 * base_scale), Image.Resampling.LANCZOS)
    data, details = separate_layer(
        png(sep), png(option), "#00FF00", base_png=png(base), shadow=False
    )
    out = pixels(data)
    assert out.shape == (240 * base_scale, 320 * base_scale, 4)
    x0, y0, x1, y1 = _bbox(out[:, :, 3] > 200)
    want = [v * base_scale for v in (116, 74, 216, 174)]
    assert max(abs(a - b) for a, b in zip((x0, y0, x1, y1), want, strict=True)) <= 2 * base_scale
    assert details["shadow"] is False and details["base_method"] in {"ecc", "template"}
    assert abs(details["base_dx"] - 6 * base_scale) < 1.5 and details["base_cc"] > 0.9
    # no shadow: every translucent pixel is part of the element's own soft edge
    ys, _ = np.nonzero(out[:, :, 3] > 0)
    assert ys.max() <= 174 * base_scale + 2


def _cat_case():
    """A furry element: option image ~500x700, separation 1280x1776 with a soft, noisy edge."""
    import cv2

    width, height = 1280, 1776
    rng = np.random.default_rng(7)
    scene = np.array(_textured((width, height)).filter(ImageFilter.GaussianBlur(2)))
    fur = np.clip(
        np.array([205, 150, 90], np.float32) + rng.normal(0, 14, (height, width, 1)), 0, 255
    )
    fur = cv2.GaussianBlur(fur.astype(np.float32), (0, 0), 1.5)
    shape = Image.new("L", (width, height), 0)
    ImageDraw.Draw(shape).ellipse((300, 480, 980, 1500), fill=255)
    edge = np.array(shape, np.float32)
    edge += rng.normal(0, 60, edge.shape) * (cv2.GaussianBlur(edge, (0, 0), 14) % 255 > 0)
    alpha = np.clip(cv2.GaussianBlur(edge, (0, 0), 7) / 255, 0, 1)[:, :, None]
    on_scene = scene * (1 - alpha) + fur * alpha
    on_key = np.array([0, 255, 0], np.float32) * (1 - alpha) + fur * alpha
    option = Image.fromarray(on_scene.astype(np.uint8)).resize((498, 697), Image.Resampling.LANCZOS)
    return option, Image.fromarray(on_key.astype(np.uint8))


def test_separate_layer_accepts_a_soft_furry_edge_at_another_resolution():
    option, sep = _cat_case()
    data, details = separate_layer(png(sep), png(option), "#00FF00")
    assert pixels(data).shape == (697, 498, 4)
    assert details["delta_e_p95"] <= 12 and details["cc"] > 0.95


def test_separate_layer_accepts_a_different_element_at_another_resolution_with_warning():
    option, sep = _cat_case()
    other = np.array(sep)
    solid = np.linalg.norm(other.astype(int) - (0, 255, 0), axis=2) > 90
    other[solid] = (30, 60, 200)  # a differently coloured element of the same outline
    _, meta = separate_layer(png(Image.fromarray(other)), png(option), "#00FF00")
    assert "fidelity_warning" in meta


def test_contact_shadow_sits_below_the_subject_and_never_covers_it():
    option = _subject(_textured(), BOX)
    layer = np.zeros((240, 320, 4), np.uint8)
    mask = Image.new("L", (320, 240), 0)
    ImageDraw.Draw(mask).ellipse(BOX, fill=255)
    layer[:, :, :3] = np.array(option)
    layer[:, :, 3] = np.array(mask)
    out = contact_shadow(layer, np.array(option))
    solid = layer[:, :, 3] == 255
    assert np.array_equal(out[solid], layer[solid])
    added = (out[:, :, 3] > 0) & ~(layer[:, :, 3] > 0)
    assert added.any()
    ys, _ = np.nonzero(added)
    assert ys.min() >= 150 and ys.max() <= 190
    assert out[:, :, :3][added].mean() < 90


def test_masked_merge_changes_only_the_grown_mask():
    scene = _textured()
    erase = Image.new("RGB", scene.size, (10, 200, 30))
    mask = np.zeros((240, 320), np.uint8)
    mask[100:140, 120:180] = 255
    out = np.array(
        Image.open(io.BytesIO(masked_merge(png(scene), png(erase), mask, 6))).convert("RGB")
    )
    changed = np.abs(out.astype(int) - np.array(scene).astype(int)).sum(axis=2) > 0
    x0, y0, x1, y1 = _bbox(changed)
    assert x0 >= 120 - 6 - 4 and x1 <= 179 + 6 + 4 and y0 >= 100 - 10 and y1 <= 139 + 10
    assert (out[120, 150] == (10, 200, 30)).all()
    assert (out[10, 10] == np.array(scene)[10, 10]).all()


def test_merge_changed_keeps_pixels_outside_the_change():
    from app.artwork.text_measure import merge_changed

    original = _with_subject(_scene())
    edited = original.copy()
    ImageDraw.Draw(edited).rectangle((10, 10, 40, 40), fill=(10, 200, 30))
    merged = np.array(
        Image.open(io.BytesIO(merge_changed(png(original), png(edited)))).convert("RGB")
    )
    assert tuple(merged[25, 25]) == (10, 200, 30)
    far = np.ones(merged.shape[:2], bool)
    far[:60, :60] = False
    assert (merged[far] == np.array(original)[far]).all()
