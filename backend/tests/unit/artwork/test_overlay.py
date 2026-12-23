"""SYNTHETIC character images: no provider calls or competitor assets."""

from io import BytesIO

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
    draw.rectangle((200, 340, 420, 590), fill="#7080a0")
    return image


def test_empty_layer_keeps_the_colour_channels_out_of_the_mask_and_recolors_keep_alpha(character):
    empty = overlay.empty_layer(png(character))
    assert overlay._mask(empty).sum() == 0
    # Even a transparent layer that keeps colours is not a mask.
    rgba = character.convert("RGBA")
    rgba.putalpha(0)
    assert overlay._mask(png(rgba)).sum() == 0
    region = Image.new("RGBA", character.size, (0, 0, 0, 0))
    ImageDraw.Draw(region).ellipse((190, 80, 430, 330), fill=(233, 182, 140, 255))
    colored = processors.recolor(png(region), "#704030")
    assert np.array_equal(
        np.asarray(Image.open(BytesIO(png(region))))[:, :, 3],
        np.asarray(Image.open(BytesIO(colored)))[:, :, 3],
    )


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
