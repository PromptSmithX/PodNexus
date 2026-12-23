"""Measuring lettering drawn into the art (lettered vs erased image)."""

import io

import numpy as np
from PIL import Image

from app.artwork import text_measure
from app.artwork.composer import ComposeLayer, compose
from app.artwork.contracts import Canvas, LayerSpecV1
from app.artwork.task_graph import text_carrier


def _lettered(rotation=None, curve=None, text="WARRIORS"):
    spec = LayerSpecV1.model_validate(
        dict(
            id="t",
            order=1,
            type="text",
            label="Team",
            framing="box",
            box=dict(x=200, y=300, w=600, h=200),
            max_length=10,
            font_id="graduate-regular",
            color="#ffffff",
            strokes=[dict(color="#000000", width=6)],
            role="personalization",
            rotation=rotation,
            curve=curve,
            max_font_px=90,
        )
    )
    text_png = compose(
        [ComposeLayer(spec)],
        Canvas(width=1000, height=800),
        choices={},
        texts={"t": text},
        photo="none",
    )
    erased = Image.new("RGBA", (1000, 800), (30, 60, 120, 255))
    lettered = erased.copy()
    lettered.alpha_composite(Image.open(io.BytesIO(text_png)).convert("RGBA"))
    return np.asarray(lettered.convert("RGB")), np.asarray(erased.convert("RGB"))


def test_measures_tilt_centre_and_colours():
    lettered, erased = _lettered(rotation=12)
    mask = text_measure.text_mask(lettered, erased)
    found = text_measure.measure(mask, lettered)
    assert found is not None
    assert abs(found["rotation"] - 12) <= 2
    assert abs(found["cx"] - 500) <= 10 and abs(found["cy"] - 400) <= 10
    assert found["fill"] in ("#ffffff", "#fefefe", "#fdfdfd")
    assert found["outline"].startswith("#0") and found["stroke"] > 2
    assert found["curve"] == 0


def test_measures_arc_direction():
    up = text_measure.measure(*_mask_and(_lettered(curve=0.7)))
    down = text_measure.measure(*_mask_and(_lettered(curve=-0.7)))
    assert up is not None and down is not None
    assert up["curve"] > 0.2 and down["curve"] < -0.2


def _mask_and(images):
    lettered, erased = images
    return text_measure.text_mask(lettered, erased), lettered


def test_placement_maps_to_canvas_and_stray_changes_are_detected():
    lettered, erased = _lettered(rotation=0)
    found = text_measure.measure(text_measure.text_mask(lettered, erased), lettered)
    placed = text_measure.to_placement(found, "t", (2.0, 100.0, 0.0), (2200, 1600), {})
    assert abs(placed["x"] + placed["w"] / 2 - (500 * 2 + 100) / 2200 * 1000) <= 3
    assert placed["stroke_color"] and 0 < placed["stroke_ratio"] < 0.4
    noisy = erased.copy()
    noisy[:, :500] = 255 - noisy[:, :500]  # the edit redrew half the art
    mask = text_measure.text_mask(lettered, noisy)
    assert text_measure.stray_share(mask, [(200, 300, 800, 500)]) > text_measure.MAX_STRAY


def test_text_carrier_is_top_whole_canvas_art_layer():
    from types import SimpleNamespace

    from app.artwork.contracts import LayerType

    def layer(id, type, order, role="art", box=None):
        return SimpleNamespace(id=id, type=type, order=order, role=role, box=box)

    plan = SimpleNamespace(
        canvas=SimpleNamespace(width=100, height=100),
        layers=[
            layer("bg", LayerType.IMAGE, 1, role="background"),
            layer("art", LayerType.CHOICE, 2),
            layer("badge", LayerType.IMAGE, 3, box=SimpleNamespace(x=10, y=10, w=20, h=20)),
            layer("name", LayerType.TEXT, 4),
        ],
    )
    assert text_carrier(plan) == "art"
    plan.layers = [plan.layers[0], plan.layers[3]]
    assert text_carrier(plan) == "bg"  # the only whole-canvas art
    plan.layers = [layer("bg", LayerType.IMAGE, 1, role="background")]
    assert text_carrier(plan) is None  # no text layer


def test_short_upright_text_reads_level_and_noise_is_ignored():
    lettered, erased = _lettered(text="16")
    mask = text_measure.text_mask(lettered, erased)
    mask[100:104, 50:950] = True  # a thin seam the edit changed
    found = text_measure.measure(mask, lettered, keep_box=(200, 300, 800, 500))
    assert found is not None and found["rotation"] == 0
    assert abs(found["cy"] - 400) <= 12


def test_merge_keeps_drawing_outside_the_lettering():
    lettered, erased = _lettered(rotation=0)
    erased = erased.copy()
    erased[:50] = 0  # the edit also changed a far corner

    def png(array, size=None):
        image = Image.fromarray(array)
        if size:
            image = image.resize(size)
        buffer = io.BytesIO()
        image.save(buffer, "PNG")
        return buffer.getvalue()

    merged = np.asarray(
        Image.open(
            io.BytesIO(text_measure.merge_erased(png(lettered), png(erased, (500, 400))))
        ).convert("RGB")
    )
    assert merged.shape == lettered.shape
    assert np.abs(merged[400, 500].astype(int) - [30, 60, 120]).max() < 12  # lettering gone
    assert np.abs(merged[700, 100].astype(int) - lettered[700, 100]).max() <= 1  # untouched


def test_box_widens_so_a_wider_font_keeps_the_drawn_height():
    from app.artwork.text_placement import widen_for_font

    spec = LayerSpecV1.model_validate(
        dict(
            id="n",
            order=1,
            type="text",
            label="Number",
            framing="box",
            box=dict(x=0, y=0, w=100, h=100),
            max_length=3,
            font_id="graduate-regular",
            color="#ffffff",
            role="personalization",
        )
    )
    placed = {
        "x": 450,
        "y": 300,
        "w": 60,
        "h": 200,
        "text_height": 150,
        "sample_text": "16",
        "font_id": "graduate-regular",
        "curve": 0.0,
    }
    widen_for_font(placed, spec, 1000, 1000)
    assert 60 < placed["w"] <= 84
    assert abs(placed["x"] + placed["w"] / 2 - 480) <= 1


def test_fill_colour_ignores_a_dim_glow_around_thin_letters():
    from PIL import ImageDraw, ImageFilter

    erased = Image.new("RGB", (600, 300), (20, 20, 30))
    glow = Image.new("RGB", (600, 300), (0, 0, 0))
    ImageDraw.Draw(glow).rectangle((150, 100, 450, 200), fill=(90, 40, 10))
    lettered = Image.composite(glow, erased, glow.convert("L").point(lambda v: 255 if v else 0))
    lettered = lettered.filter(ImageFilter.GaussianBlur(2))
    draw = ImageDraw.Draw(lettered)
    for x in range(180, 420, 60):
        draw.rectangle((x, 120, x + 8, 180), fill=(255, 160, 40))  # thin bright strokes
    lettered_array, erased_array = np.asarray(lettered), np.asarray(erased)
    mask = text_measure.text_mask(lettered_array, erased_array)
    found = text_measure.measure(mask, lettered_array, erased=erased_array)
    assert found is not None
    r, g, b = (int(found["fill"][i : i + 2], 16) for i in (1, 3, 5))
    assert r > 200 and g > 120


def _warped(
    warp, rotation=None, text="WARRIORS", max_lines=None, box=None, font="graduate-regular"
):
    spec = LayerSpecV1.model_validate(
        dict(
            id="t",
            order=1,
            type="text",
            label="Team",
            framing="box",
            box=box or dict(x=100, y=200, w=800, h=400),
            max_length=12,
            font_id=font,
            color="#ffffff",
            strokes=[dict(color="#000000", width=6)],
            role="personalization",
            rotation=rotation,
            warp=warp,
            max_lines=max_lines,
            max_font_px=110,
        )
    )
    png = compose(
        [ComposeLayer(spec)],
        Canvas(width=1000, height=800),
        choices={},
        texts={"t": text},
        photo="none",
    )
    erased = Image.new("RGBA", (1000, 800), (120, 60, 30, 255))
    lettered = erased.copy()
    lettered.alpha_composite(Image.open(io.BytesIO(png)).convert("RGBA"))
    a, b = np.asarray(lettered.convert("RGB")), np.asarray(erased.convert("RGB"))
    return text_measure.measure(text_measure.text_mask(a, b), a, erased=b)


def test_bent_lettering_is_measured_back_as_its_warp():
    arch = {"top": [0.0, 0.5], "bottom": [0.0, 0.5]}  # ends sit lower: hugging a ball
    found = _warped(arch, rotation=15)
    assert found is not None and found["warp"] is not None
    assert 0.35 <= found["warp"]["top"][1] <= 0.65 and 0.35 <= found["warp"]["bottom"][1] <= 0.65
    assert abs(found["rotation"] - 15) <= 3
    bulge = _warped({"top": [0.0, 0.12], "bottom": [0.0, -0.12]})  # ends 24% shorter
    assert 0.07 < bulge["warp"]["top"][1] < 0.17 and -0.17 < bulge["warp"]["bottom"][1] < -0.07
    taper = _warped({"top": [0.2, 0.0], "bottom": [-0.2, 0.0]})  # grows towards the end
    assert taper["warp"]["top"][0] > 0.1 and taper["warp"]["bottom"][0] < -0.1


def test_straight_lettering_has_no_warp():
    found = _warped(None)
    assert found is not None and found["warp"] is None and found["rotation"] == 0


def test_a_letter_sliver_or_an_impossible_pinch_does_not_bend_the_text():
    rng = np.random.default_rng(1)
    u = rng.uniform(0, 400, 20000)
    v = rng.uniform(-30, 30, 20000)
    keep = ~((u < 25) & (v < 12))  # the first slice holds only the hook of a "J"
    assert text_measure.envelope(u[keep], v[keep])[0] is None
    top = -30 - 25 * ((u - 200) / 200) ** 2  # ends drawn 80% taller than the middle
    pinch = text_measure.envelope(u, rng.uniform(top, 30))[0]
    assert pinch is not None
    end = 1 + pinch["bottom"][1] - pinch["top"][1]
    assert end <= text_measure.MAX_END_CHANGE[1] + 0.01


def test_stacked_lettering_is_measured_as_lines_and_laid_out_again():
    found = _warped(None, text="NURSE ALEX", max_lines=2, box=dict(x=300, y=150, w=400, h=400))
    assert found is not None and len(found["lines"]) == 2 and found["warp"] is None
    assert all(line["w"] < found["w"] * 1.01 for line in found["lines"])
    single = _warped(None, text="NURSE ALEX")
    assert single["lines"] == []
    # One long word cannot break: it stays one line and shrinks to fit.
    from app.artwork.composer import text_layout

    spec = LayerSpecV1.model_validate(
        dict(
            id="t",
            order=1,
            type="text",
            label="Name",
            framing="box",
            box=dict(x=0, y=0, w=400, h=300),
            max_length=12,
            font_id="graduate-regular",
            color="#000000",
            role="personalization",
            max_lines=2,
            max_font_px=110,
        )
    )
    assert len(text_layout(spec, "NURSE ALEX")[2]) == 2
    assert text_layout(spec, "RIVERHAWKS")[2] == ["RIVERHAWKS"]


def test_free_span_stops_at_the_frame():
    found = _warped(None, text="LEO")
    erased = np.full((800, 1000, 3), (120, 60, 30), np.uint8)
    erased[:, 700:] = (250, 250, 250)  # a frame edge right of the text
    left, right = text_measure.free_span(erased, found)
    assert right is not None and right < 700 - found["cx"] + 5
    assert left is not None and left > right  # the background runs on to the left
    textured = np.random.default_rng(0).integers(0, 255, (800, 1000, 3), dtype=np.uint8)
    assert text_measure.free_span(textured, found) == (None, None)


def test_a_short_value_is_never_larger_than_the_sample():
    from app.artwork.composer import text_layout

    spec = LayerSpecV1.model_validate(
        dict(
            id="t",
            order=1,
            type="text",
            label="Name",
            framing="box",
            box=dict(x=0, y=0, w=800, h=300),
            max_length=12,
            font_id="graduate-regular",
            color="#000000",
            role="personalization",
            sample_text="ALEXANDRA",
        )
    )
    sample = text_layout(spec, "ALEXANDRA")[1]
    assert text_layout(spec, "AL")[1] <= sample
    assert text_layout(spec, "ALEXANDRA JOHNSON")[1] <= sample
    # no sample, no cap: the box decides
    plain = spec.model_copy(update={"sample_text": None})
    assert text_layout(plain, "AL")[1] > sample
