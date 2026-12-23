"""Text never merges into blobs and stays readable on every design option."""

import sys
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
import pytest
from PIL import Image

from app.artwork import font_match
from app.artwork.composer import (
    FONT_DIR,
    ComposeLayer,
    box_background,
    compose,
    png,
    preview_inputs,
    readable_text_spec,
    text_contrast,
)
from app.artwork.contracts import ArtworkPlanV1
from app.artwork.qa import deterministic_checks
from app.models import ArtworkAsset

FONT = "geist-regular"
BROWN = "#3A2A1A"


@pytest.fixture
def scene(monkeypatch):
    monkeypatch.setitem(
        sys.modules,
        "app.artwork.fonts_registry",
        SimpleNamespace(APPROVED_FONTS={FONT: FONT_DIR / "geist-regular.ttf"}),
    )
    plan = ArtworkPlanV1.model_validate(
        dict(
            idea_revision_id=str(uuid4()),
            supplier=dict(blank_revision_id=str(uuid4())),
            canvas=dict(width=300, height=200),
            print=dict(source="SYNTHETIC fixture"),
            art_direction=dict(style="original", palette=["#123456"], lighting="flat", motifs=[]),
            mockup=dict(strategy="flat_artwork_only"),
            package_grade="draft",
            prompt_version="test.v1",
            layers=[
                dict(
                    id="background",
                    order=1,
                    type="choice",
                    label="Color",
                    framing="canvas",
                    role="background",
                    options=[
                        dict(key="light", label="Light", derivation="master"),
                        dict(key="dark", label="Dark", derivation="recolor"),
                    ],
                    default="light",
                ),
                dict(
                    id="name",
                    order=2,
                    type="text",
                    label="Enter Name",
                    framing="box",
                    box=dict(x=20, y=60, w=260, h=80),
                    max_length=12,
                    font_id=FONT,
                    color=BROWN,
                    role="name",
                ),
            ],
            reserved_regions=[
                dict(id="text-zone", kind="text", box=dict(x=20, y=60, w=260, h=80)),
            ],
        )
    )
    options = {
        "light": png(Image.new("RGBA", (300, 200), "#E8DCC8")),
        "dark": png(Image.new("RGBA", (300, 200), "#2B2B2B")),
    }
    layers = [ComposeLayer(plan.layers[0], options=options), ComposeLayer(plan.layers[1])]
    assets = [
        ArtworkAsset(id=uuid4(), rights={"source": "processed"}, provenance={"upscale_ratio": 1})
    ]
    return plan, layers, assets


def _ink(data: bytes, background: str) -> set[tuple[int, int, int]]:
    """Colours of the pixels in the text box that differ from the flat background."""
    rgb = np.asarray(Image.open(BytesIO(data)).convert("RGB"))[60:140, 20:280].reshape(-1, 3)
    flat = np.array(Image.new("RGB", (1, 1), background).getpixel((0, 0)))
    rgb = rgb.astype(int)
    return {tuple(int(v) for v in p) for p in rgb[(np.abs(rgb - flat).sum(axis=1) > 150)]}


def _render(layers, choice):
    return compose(
        layers,
        SimpleNamespace(width=300, height=200),
        choices={"background": choice},
        texts={"name": "Emily"},
        photo="none",
    )


def test_dark_background_switches_the_text_colour_light_keeps_it(scene):
    _, layers, _ = scene
    on_light = _ink(_render(layers, "light"), "#E8DCC8")
    on_dark = _ink(_render(layers, "dark"), "#2B2B2B")
    assert (0x3A, 0x2A, 0x1A) in on_light  # contrast fine: drawn exactly as before
    assert (0x3A, 0x2A, 0x1A) not in on_dark
    brightest = max(on_dark, key=sum)
    assert min(brightest) > 200  # near-white text on the dark art


def test_readable_text_spec_rules(scene):
    plan, _, _ = scene
    spec = plan.layers[1]
    assert readable_text_spec(spec, None) is spec  # no art below: never touched
    dark = readable_text_spec(spec, 0.02)
    assert dark.color != spec.color and text_contrast(dark, 0.02) >= 3
    assert readable_text_spec(spec, 0.7) is spec
    assert box_background(np.zeros((10, 10, 4), dtype=np.uint8)) is None


def test_qa_contrast_fails_without_the_rule_and_passes_with_the_switched_render(scene):
    plan, layers, assets = scene
    for choice in ("light", "dark"):
        layers[0].spec = layers[0].spec.model_copy(update={"default": choice})
        checks = [
            c for c in deterministic_checks(plan, assets, layers) if c.check_id == "text_contrast"
        ]
        assert checks and all(c.status == "pass" for c in checks), (choice, checks)
    # Raw brown on the dark art is below 3, i.e. it is the switch that makes it pass.
    assert text_contrast(plan.layers[1], 0.02) < 3
    assert preview_inputs(layers)["choices"]["background"] == "dark"


def test_extra_weight_is_capped_on_bold_faces_and_small_sizes():
    assert font_match.stem_ratio("teko-bold") > font_match.stem_ratio("geist-regular")
    # A heavy face already near the stem limit gets (almost) no extra weight.
    assert font_match.cap_weight("teko-bold", 200, 0.06) <= 0.02
    assert font_match.cap_weight("playfair-display-black", 200, 0.06) == 0.0
    # Small lettering: at most SMALL_MAX_WEIGHT whatever the face.
    assert font_match.cap_weight("geist-regular", 50, 0.06) == font_match.SMALL_MAX_WEIGHT
    assert font_match.cap_weight("geist-regular", 50, 0.01) == 0.01
    # A regular face at a large size keeps a measured weight within its room.
    assert font_match.cap_weight("geist-regular", 200, 0.03) == 0.03
    assert font_match.cap_weight("geist-regular", 200, 0.06) < 0.06
