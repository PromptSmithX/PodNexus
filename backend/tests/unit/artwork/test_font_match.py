"""Choosing the font whose letter shapes match drawn lettering."""

import io

import numpy as np
import pytest
from PIL import Image

from app.artwork import font_match, text_measure
from app.artwork.composer import ComposeLayer, compose
from app.artwork.contracts import Canvas, LayerSpecV1


def _drawn(font_id, text, rotation=None, weight=None):
    spec = LayerSpecV1.model_validate(
        dict(
            id="t",
            order=1,
            type="text",
            label="Name",
            framing="box",
            box=dict(x=100, y=250, w=800, h=260),
            max_length=12,
            font_id=font_id,
            color="#fff4d0",
            strokes=[dict(color="#3a1500", width=8)],
            role="personalization",
            rotation=rotation,
            letter_weight=weight,
            max_font_px=150,
        )
    )
    png = compose(
        [ComposeLayer(spec)],
        Canvas(width=1000, height=760),
        choices={},
        texts={"t": text},
        photo="none",
    )
    erased = Image.new("RGBA", (1000, 760), (40, 90, 60, 255))
    lettered = erased.copy()
    lettered.alpha_composite(Image.open(io.BytesIO(png)).convert("RGBA"))
    a, b = np.asarray(lettered.convert("RGB")), np.asarray(erased.convert("RGB"))
    found = text_measure.measure(text_measure.text_mask(a, b), a, erased=b)
    assert found is not None
    return found


CANDIDATES = [
    "pacifico",
    "playfair-display-black",
    "graduate-regular",
    "fredoka-bold",
    "great-vibes-regular",
    "bebas-neue-regular",
]


@pytest.mark.parametrize(
    "font_id,text",
    [
        ("pacifico", "Olivia"),
        ("playfair-display-black", "Sophia"),
        ("graduate-regular", "WARRIORS"),
        ("bebas-neue-regular", "2026"),
    ],
)
def test_drawn_font_is_recognised_among_styles(font_id, text):
    found = {**_drawn(font_id, text), "rotation": 0.0, "warp": None}  # read as level
    match = font_match.best_font(found["mask"], found, text, CANDIDATES)
    assert match is not None and match.font_id == font_id
    assert match.score > 0.7


def test_tilted_lettering_still_matches_and_size_follows_the_drawing():
    found = {**_drawn("fredoka-bold", "Henry", rotation=12), "warp": None}  # read as tilted
    match = font_match.best_font(found["mask"], found, "Henry", CANDIDATES, refine_tilt=True)
    assert match is not None and match.font_id == "fredoka-bold"
    assert 110 <= match.size_px <= 165  # drawn at up to 150 px
    assert abs(match.rotation - 12) <= 3


def test_heavy_face_gets_no_extra_letter_weight():
    found = {
        **_drawn("playfair-display-black", "Grace", weight=0.06),
        "rotation": 0.0,
        "warp": None,
    }
    match = font_match.best_font(found["mask"], found, "Grace", CANDIDATES)
    assert match is not None
    assert match.letter_weight <= font_match.cap_weight(match.font_id, match.size_px, 1.0)
    assert match.letter_weight == 0  # already a black face: extra stroke would merge it


def test_level_text_is_never_turned_and_groups_limit_the_fonts():
    from app.artwork.fonts_registry import APPROVED_FONTS, fonts_in_groups

    found = {**_drawn("playfair-display-bold-italic", "Olivia"), "rotation": 0.0, "warp": None}
    match = font_match.best_font(found["mask"], found, "Olivia", fonts_in_groups(["serif_italic"]))
    assert match is not None and match.rotation == 0
    assert "serif_italic" in APPROVED_FONTS[match.font_id]["groups"]
    assert fonts_in_groups(["unknown"]) == list(APPROVED_FONTS)


def test_slant_tells_italic_from_upright():
    found = {"w": 600, "h": 150, "rotation": 0.0, "curve": 0.0}
    upright = font_match.render_mask(
        "playfair-display-regular", "Jessica", 120, 0, found, 0, (400, 1000), (500, 200)
    )
    italic = font_match.render_mask(
        "playfair-display-bold-italic", "Jessica", 120, 0, found, 0, (400, 1000), (500, 200)
    )
    assert abs(font_match.slant(upright, 0)) < 0.05
    assert font_match.slant(italic, 0) > 0.15


def test_italic_lettering_gets_an_italic_font():
    found = {**_drawn("dm-serif-display-italic", "Jessica"), "rotation": 0.0, "warp": None}
    match = font_match.best_font(
        found["mask"],
        found,
        "Jessica",
        [
            "dm-serif-display",
            "playfair-display-regular",
            "dm-serif-display-italic",
            "playfair-display-bold-italic",
        ],
    )
    assert match is not None and "italic" in match.font_id
