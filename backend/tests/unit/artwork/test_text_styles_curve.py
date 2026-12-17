"""Source text styles, arced / spaced text rendering and the placement checking round."""

import io

import numpy as np
from PIL import Image

from app.artwork.composer import ComposeLayer, compose, text_font
from app.artwork.contracts import Canvas, LayerSpecV1
from app.artwork.source_text_styles import text_styles_from_campaign
from app.artwork.text_placement import MAX_NUDGE, apply_nudge, apply_placement


def _layer(**extra) -> LayerSpecV1:
    base = dict(
        id="t",
        order=1,
        type="text",
        label="Team",
        framing="box",
        box=dict(x=0, y=0, w=600, h=200),
        max_length=10,
        font_id="graduate-regular",
        color="#ffffff",
        strokes=[dict(color="#000000", width=6)],
        role="personalization",
    )
    return LayerSpecV1.model_validate(base | extra)


def _alpha(spec: LayerSpecV1, text: str) -> np.ndarray:
    data = compose(
        [ComposeLayer(spec)],
        Canvas(width=600, height=200),
        choices={},
        texts={"t": text},
        photo="none",
    )
    return np.asarray(Image.open(io.BytesIO(data)))[..., 3]


def test_campaign_styles_read_outline_tilt_arc_and_skip_copies():
    campaign = {
        "artworks": [
            {
                "data": [
                    {
                        "layers": [
                            {
                                "type": "text",
                                "form_label": "Enter Name",
                                "typography_type": "custom",
                                "custom_font": {"family": "Varsity X", "size": 60},
                                "stroke_enabled": True,
                                "stroke_width": 12,
                                "rotate": -16,
                                "letter_spacing": 20,
                                "color": "#fff",
                            },
                            {
                                "type": "curve-text",
                                "form_label": "Enter Year",
                                "typography": {"size": 50},
                                "curve_radius": 300,
                                "width": 240,
                                "stroke_enabled": False,
                                "stroke_width": 9,
                            },
                            {
                                "type": "text",
                                "form_label": "Enter Name #1",
                                "retrieval_layer": "x",
                                "typography": {"size": 40},
                            },
                            {"type": "photo", "form_label": "Photo"},
                        ]
                    }
                ]
            }
        ]
    }
    styles = text_styles_from_campaign(campaign)
    assert [s["field_label"] for s in styles] == ["Enter Name", "Enter Year"]
    name, year = styles
    assert name["font_family"] == "Varsity X" and name["stroke_ratio"] == 0.143
    assert name["rotation"] == 16 and name["letter_spacing_to_font_size"] == 0.02
    assert year["stroke_ratio"] == 0 and 0.4 < year["arc_bend"] < 0.6
    assert text_styles_from_campaign({"nothing": 1}) == []


def test_arced_text_bends_and_stays_in_box():
    level = _alpha(_layer(), "WARRIORS")
    arched = _alpha(_layer(curve=0.8), "WARRIORS")
    assert arched.any()
    ys, xs = np.nonzero(arched > 128)
    left, middle = ys[xs < xs.min() + 20].min(), ys[np.abs(xs - xs.mean()) < 10].min()
    assert left > middle + 5  # the ends sit lower than the middle: an arch
    ys_level, xs_level = np.nonzero(level > 128)
    lefts = ys_level[xs_level < xs_level.min() + 20].min()
    mids = ys_level[np.abs(xs_level - xs_level.mean()) < 10].min()
    assert abs(lefts - mids) < 6
    spec = _layer(curve=0.8)
    font, size = text_font(spec, "WARRIORS")
    assert size >= 8


def test_letter_spacing_widens_text():
    plain = _alpha(_layer(max_font_px=60), "TITANS")
    spaced = _alpha(_layer(max_font_px=60, letter_spacing=0.3), "TITANS")
    width = lambda a: np.ptp(np.nonzero(a.any(axis=0))[0])  # noqa: E731
    assert width(spaced) > width(plain) + 20


def test_placement_v3_fields_and_ratio_outline():
    placed = apply_placement(
        _layer(),
        dict(
            layer_id="t",
            x=100,
            y=100,
            w=500,
            h=200,
            text_height=100,
            color="#ffffff",
            stroke_color="#000000",
            stroke_ratio=0.1,
            curve=0.5,
            letter_spacing=0.2,
        ),
        1000,
        1000,
    )
    assert placed.curve == 0.5 and placed.letter_spacing == 0.2
    assert placed.strokes[0].width == 10  # 10% of a 100 px letter
    flat = apply_placement(
        _layer(), dict(layer_id="t", x=100, y=100, w=500, h=200, curve=0.01), 1000, 1000
    )
    assert flat.curve is None and flat.letter_spacing is None


def test_checking_round_is_clamped():
    start = dict(layer_id="t", x=400, y=400, w=200, h=100, text_height=50, rotation=5.0)
    moved = apply_nudge(
        start, dict(layer_id="t", dx=900, dy=-30, scale=3.0, rotation_delta=50, curve=2)
    )
    assert moved["x"] + moved["w"] / 2 == 500 + MAX_NUDGE
    assert moved["w"] == 260 and moved["text_height"] == 65
    assert moved["rotation"] == 25 and moved["curve"] == 1


def test_checking_round_keeps_arc_when_curve_omitted_and_stays_valid():
    start = dict(layer_id="t", x=100, y=100, w=300, h=100, text_height=50, curve=0.5)
    kept = apply_nudge(start, dict(layer_id="t", dx=10))
    assert kept["curve"] == 0.5
    apply_placement(_layer(), kept, 1000, 1000)  # still a valid placement


def test_repeated_person_fields_give_one_style():
    layers = [
        {"type": "text", "form_label": f"Enter Name #{n}", "typography": {"size": 40}}
        for n in (1, 2)
    ]
    assert len(text_styles_from_campaign({"artworks": [{"layers": layers}]})) == 1


def test_letter_weight_thickens_letters():
    thin = _alpha(_layer(max_font_px=60, strokes=[]), "HENRY")
    bold = _alpha(_layer(max_font_px=60, strokes=[], letter_weight=0.06), "HENRY")
    assert (bold > 128).sum() > (thin > 128).sum() * 1.15


def test_box_hanging_off_the_art_moves_onto_it():
    from app.artwork.text_placement import keep_on_art

    alpha = np.zeros((250, 250), np.uint8)
    alpha[50:200, 50:200] = 255  # art covers 200-800 on the 0-1000 scale
    moved = keep_on_art(dict(x=150, y=150, w=200, h=100), alpha)
    on_art = alpha[
        moved["y"] // 4 : (moved["y"] + 100) // 4, moved["x"] // 4 : (moved["x"] + 200) // 4
    ]
    assert moved["x"] > 150 and (on_art > 127).mean() >= 0.9
    inside = dict(x=300, y=300, w=200, h=100)
    assert keep_on_art(inside, alpha) == inside


def test_outlines_shrink_with_text():
    from app.artwork.composer import at_size

    spec = _layer(max_font_px=100, strokes=[dict(color="#000000", width=20)])
    assert at_size(spec, 50).strokes[0].width == 10
    assert at_size(spec, 100).strokes[0].width == 20


def test_text_centres_on_its_anchor_object():
    from app.artwork.text_placement import resolve_anchor

    placed = resolve_anchor(
        dict(
            layer_id="t",
            x=0,
            y=0,
            w=200,
            h=80,
            text_height=40,
            anchor_box_2d=[500, 100, 700, 400],
            anchor_x=0.5,
            anchor_y=0.25,
        )
    )
    assert placed["x"] + placed["w"] / 2 == 250 and placed["y"] + placed["h"] / 2 == 550
    wide = resolve_anchor(
        dict(layer_id="t", x=0, y=0, w=600, h=100, text_height=50, anchor_box_2d=[0, 0, 200, 300])
    )
    assert wide["w"] == 300 and wide["text_height"] == 25
    assert resolve_anchor(dict(x=5, y=5, w=10, h=10, anchor_box_2d=[9, 9])) == dict(
        x=5, y=5, w=10, h=10, anchor_box_2d=[9, 9]
    )


def test_stacked_text_boxes_are_pushed_apart():
    from app.artwork.text_placement import separate_boxes

    boxes = {
        "name": dict(x=400, y=280, w=240, h=60),
        "number": dict(x=420, y=310, w=160, h=160),
        "team": dict(x=700, y=300, w=100, h=40),  # beside them: untouched
    }
    separate_boxes(boxes)
    name, number = boxes["name"], boxes["number"]
    assert name["y"] + name["h"] <= number["y"]
    assert boxes["team"]["y"] == 300
