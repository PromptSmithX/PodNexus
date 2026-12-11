"""SYNTHETIC character images: no provider calls or competitor assets."""

from io import BytesIO

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.artwork import overlay, processors


def png(image):
    out = BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def character():
    image = Image.new("RGB", (640, 640), "white")
    draw = ImageDraw.Draw(image)
    draw.ellipse((190, 80, 430, 330), fill="#e9b68c", outline="black", width=4)
    draw.ellipse((235, 180, 263, 215), fill="black")
    draw.ellipse((355, 180, 383, 215), fill="black")
    draw.arc((270, 220, 350, 270), 0, 180, fill="black", width=5)
    draw.rectangle((200, 340, 420, 590), fill="#7080a0")
    # Repeatable fine texture in the fixed clothing supplies real SIFT landmarks.
    rng = np.random.default_rng(17)
    for _ in range(1000):
        x, y = (int(v) for v in rng.integers([205, 345], [415, 585]))
        draw.ellipse((x, y, x + 4, y + 4), fill=tuple(int(v) for v in rng.integers(20, 220, 3)))
    skin = Image.new("L", image.size)
    sd = ImageDraw.Draw(skin)
    sd.ellipse((190, 80, 430, 330), fill=255)
    sd.ellipse((235, 180, 263, 215), fill=0)
    sd.ellipse((355, 180, 383, 215), fill=0)
    sd.arc((270, 220, 350, 270), 0, 180, fill=0, width=5)
    hair = Image.new("L", image.size)
    ImageDraw.Draw(hair).ellipse((225, 60, 395, 110), fill=255)
    return image, hair, skin


def test_registration_hair_alpha_iou_features_and_white(character):
    base, hair, skin = character
    edit = base.copy()
    shape = Image.new("L", base.size)
    draw = ImageDraw.Draw(shape)
    draw.rectangle((140, 25, 480, 150), fill=255)
    draw.rectangle((140, 120, 205, 300), fill=255)
    draw.rectangle((415, 120, 480, 300), fill=255)
    edit.paste((140, 70, 25), mask=shape)
    # Simulate provider drift that redraws eyes in the new hair colour.
    ImageDraw.Draw(edit).ellipse((235, 180, 263, 215), fill=(140, 70, 25))
    ImageDraw.Draw(edit).ellipse((355, 180, 383, 215), fill=(140, 70, 25))
    matrix = cv2.getRotationMatrix2D((320, 320), 1, 1)
    matrix[:, 2] += [3, -2]
    shifted = cv2.warpAffine(np.asarray(edit), matrix, base.size, borderValue=(255, 255, 255))
    data, metrics = overlay.extract_overlay(
        png(base),
        png(Image.fromarray(shifted)),
        part_kind="hair",
        zone_box_px=(0, 0, 640, 330),
        hair_mask=png(hair),
        skin_mask=png(skin),
    )
    alpha = np.asarray(Image.open(BytesIO(data)))[:, :, 3] > 127
    expected = np.asarray(shape) > 0
    assert (alpha & expected).sum() / (alpha | expected).sum() > 0.85
    assert not alpha[190:210, 240:260].any()
    assert not alpha[:30].any()
    assert metrics["inliers"] >= 40 and metrics["mask_fraction"] < 0.45


def test_masks_cutout_skin_and_recolor_alpha(character):
    base, hair, skin = character
    probe = base.copy()
    probe.paste((0, 255, 0), mask=skin)
    mask = overlay.region_mask(png(base), png(probe))
    assert Image.open(BytesIO(mask)).mode == "L"
    face, features = overlay.face_regions(mask)
    assert face[195, 245] and features[195, 245]
    cutout = np.asarray(Image.open(BytesIO(overlay.base_cutout(png(base), png(hair)))))
    assert cutout[0, 0, 3] == 0 and cutout[85, 300, 3] == 0
    region = overlay.region_layer(png(base), mask)
    colored = processors.recolor(region, "#704030")
    assert np.array_equal(
        np.asarray(Image.open(BytesIO(region)))[:, :, 3],
        np.asarray(Image.open(BytesIO(colored)))[:, :, 3],
    )


def test_unrelated_images_fail_alignment(character):
    base, _, _ = character
    with pytest.raises(processors.ProcessorError, match="align_failed"):
        overlay.register(png(base), png(Image.new("RGB", base.size, "white")))


def test_orb_fallback_and_ecc_failure_keep_ransac(character, monkeypatch):
    base, _, _ = character
    monkeypatch.setattr(overlay, "HAS_SIFT", False)

    def unavailable(*args, **kwargs):
        raise cv2.error("SYNTHETIC ECC unavailable")

    monkeypatch.setattr(cv2, "findTransformECC", unavailable)
    registered, metrics = overlay.register(png(base), png(base))
    assert metrics["inliers"] >= 40 and metrics["ecc"] is None
    assert np.array_equal(registered[:, :, ::-1], np.asarray(base))


@pytest.mark.parametrize("kind", ["hair", "glasses", "top", "bottom"])
def test_empty_overlay_fails(character, kind):
    base, _, skin = character
    empty = png(Image.new("L", base.size))
    with pytest.raises(processors.ProcessorError, match="overlay_empty"):
        overlay.extract_overlay(
            png(base),
            png(base),
            part_kind=kind,
            zone_box_px=(0, 0, 640, 640),
            hair_mask=empty,
            skin_mask=png(skin),
        )


def test_new_top_covers_the_old_top_region(character):
    base, hair, skin = character
    edit = base.copy()
    # The edit only visibly changes the upper half of the top; the old region still counts.
    ImageDraw.Draw(edit).rectangle((200, 340, 420, 460), fill=(200, 40, 40))
    old = Image.new("L", base.size)
    ImageDraw.Draw(old).rectangle((200, 340, 420, 590), fill=255)
    data, _ = overlay.extract_overlay(
        png(base),
        png(edit),
        part_kind="top",
        zone_box_px=(100, 300, 440, 330),
        hair_mask=png(hair),
        skin_mask=png(skin),
        old_part_mask=png(old),
    )
    alpha = np.asarray(Image.open(BytesIO(data)))[:, :, 3] > 127
    assert alpha[520:580, 220:400].mean() > 0.9


def test_preview_text_never_uses_the_field_label():
    from app.artwork.composer import sample_text
    from app.artwork.contracts import LayerSpecV1

    def text(label, role):
        return LayerSpecV1(
            id="t",
            order=1,
            type="text",
            label=label,
            role=role,
            framing="box",
            box=dict(x=0, y=0, w=100, h=40),
            max_length=30,
            font_id="geist-regular",
            color="#000000",
        )

    assert sample_text(text("Choose Quote", "quote_slot")) == "Made With Love"
    assert sample_text(text("Enter Name", "name_slot")) == "Emily"


def test_hair_layer_never_takes_a_reshaded_face(character):
    base, hair, skin = character
    edit = base.copy()
    draw = ImageDraw.Draw(edit)
    draw.ellipse((205, 120, 415, 320), fill="#d9a07a")  # Muse re-shades the face a little
    draw.ellipse((235, 180, 263, 215), fill="black")
    draw.ellipse((355, 180, 383, 215), fill="black")
    shape = Image.new("L", base.size)
    ImageDraw.Draw(shape).rectangle((140, 25, 480, 140), fill=255)
    edit.paste((140, 70, 25), mask=shape)
    data, _ = overlay.extract_overlay(
        png(base),
        png(edit),
        part_kind="hair",
        zone_box_px=(0, 0, 640, 330),
        hair_mask=png(hair),
        skin_mask=png(skin),
    )
    alpha = np.asarray(Image.open(BytesIO(data)))[:, :, 3] > 127
    assert alpha[230:300, 270:350].mean() < 0.05


def test_empty_layer_is_an_empty_mask(character):
    base, _hair, _skin = character
    empty = overlay.empty_layer(png(base))
    assert overlay._mask(empty).sum() == 0
    # Even a transparent layer that keeps colours is not a mask.
    rgba = base.convert("RGBA")
    rgba.putalpha(0)
    assert overlay._mask(png(rgba)).sum() == 0
