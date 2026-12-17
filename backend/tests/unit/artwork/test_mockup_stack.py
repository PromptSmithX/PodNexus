import io
import json

import numpy as np
from PIL import Image

from app.artwork import mockup, text_placement
from app.artwork.contracts import LayerSpecV1, MockupPhotoV1


def surface(width=400, height=300, colour=(235, 235, 235)):
    base = np.full((height, width, 3), colour, np.uint8)
    base[:, : width // 3] = (colour[0] - 60,) * 3  # a darker side: shade must carry it
    return base


def full_art(size=(200, 200), colour=(200, 30, 30)):
    image = Image.new("RGBA", size, colour + (255,))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def test_ellipse_mask_fills_a_quarter_circle_area():
    mask = mockup.shape_mask((200, 100), "ellipse")
    assert abs(mask.mean() - np.pi / 4) < 0.02
    assert mask[0, 0] == 0 and mask[50, 100] == 1
    rounded = mockup.shape_mask((100, 100), "rounded_rectangle", 0.3)
    assert rounded[0, 0] == 0 and rounded[50, 0] > 0.9


def test_quad_falls_back_to_box_for_wild_corners():
    rect = (100, 50, 200, 200)
    box = [(100, 50), (300, 50), (300, 250), (100, 250)]
    assert mockup.quad_px(None, rect, 400, 300) == box
    # Not convex (corners crossed) -> box
    crossed = [250, 167, 750, 167, 250, 833, 750, 833]
    assert mockup.quad_px(crossed, rect, 400, 300) == box
    tilted = [260, 180, 740, 160, 760, 830, 240, 840]
    assert mockup.quad_px(tilted, rect, 400, 300) != box


def test_stack_keeps_design_inside_round_print_area_with_photo_shading():
    base = surface()
    quad = [(100, 50), (300, 50), (300, 250), (100, 250)]
    template = mockup.build_template(base, quad, "ellipse", 0.0, "full_face", "printed", None)
    files = mockup.template_files(base, template)
    assert set(files) == {
        "base.jpg",
        "mask.png",
        "shade.png",
        "light.png",
        "top.png",
        "template.json",
    }
    spec = json.loads(files["template.json"])
    assert spec["shape"] == "ellipse" and spec["layers"][1]["slot"] is True
    out = np.asarray(Image.open(io.BytesIO(mockup.render_stack(base, template, full_art()))))
    # Corner of the square around the circle stays the photo: no square pasted on top.
    assert np.abs(out[55, 105].astype(int) - base[55, 105].astype(int)).max() < 12
    # The centre shows the red design.
    centre = out[150, 200].astype(int)
    assert centre[0] > 150 and centre[1] < 90
    # The photo's darker side darkens the design there (multiply shade).
    assert out[150, 110, 0] < out[150, 200, 0] - 30


def test_mark_coverage_keeps_the_whole_mark_inside():
    base = surface(colour=(120, 90, 60))
    quad = [(100, 50), (300, 50), (300, 250), (100, 250)]
    template = mockup.build_template(base, quad, "rectangle", 0.0, "mark", "engraved", "#202020")
    image = Image.new("RGBA", (300, 100))
    image.paste((40, 40, 40, 255), (100, 30, 200, 70))
    out = io.BytesIO()
    image.save(out, "PNG")
    data = mockup.render_stack(base, template, out.getvalue())
    assert Image.open(io.BytesIO(data)).size == (400, 300)


def test_survey_entry_carries_shape_and_quad():
    entry = MockupPhotoV1(
        photo_number=1,
        usable=True,
        x=100,
        y=100,
        w=500,
        h=500,
        shape="ellipse",
        coverage="full_face",
        tl_x=100,
        tl_y=100,
        tr_x=600,
        tr_y=100,
        br_x=600,
        br_y=600,
        bl_x=100,
        bl_y=600,
    )
    spec = entry.to_spec()
    assert (
        spec is not None
        and spec.shape == "ellipse"
        and spec.quad
        == [
            100,
            100,
            600,
            100,
            600,
            600,
            100,
            600,
        ]
    )
    assert MockupPhotoV1(photo_number=1, usable=True, w=10, h=10).to_spec().quad is None


def text_layer(**extra):
    return LayerSpecV1.model_validate(
        {
            "id": "name",
            "order": 3,
            "type": "text",
            "label": "Name",
            "framing": "box",
            "box": {"x": 10, "y": 10, "w": 300, "h": 100},
            "max_length": 12,
            "font_id": "playfair-display-regular",
            "color": "#ffffff",
            "role": "name",
            **extra,
        }
    )


def test_placement_moves_box_and_caps_font_size():
    placed = text_placement.apply_placement(
        text_layer(),
        {
            "layer_id": "name",
            "x": 250,
            "y": 600,
            "w": 500,
            "h": 100,
            "text_height": 35,
            "color": "#3B2A1A",
            "font_id": "dancing-script-regular",
            "align": "center",
        },
        2000,
        2000,
    )
    assert placed.box.model_dump() == {"x": 500, "y": 1200, "w": 1000, "h": 200}
    assert placed.color == "#3b2a1a" and placed.font_id == "dancing-script-regular"
    assert placed.max_font_px == 100  # 35/1000 * 2000 / 0.7
    assert placed.strokes == []


def test_placement_keeps_plan_values_it_cannot_trust():
    placed = text_placement.apply_placement(
        text_layer(),
        {"layer_id": "name", "x": 900, "y": 950, "w": 300, "h": 200, "font_id": "comic-sans"},
        1000,
        1000,
    )
    # Clipped to the canvas; unknown font and missing colour keep the plan's.
    assert placed.box.x + placed.box.w <= 1000 and placed.box.y + placed.box.h <= 1000
    assert placed.font_id == "playfair-display-regular" and placed.color == "#ffffff"
    try:
        text_placement.apply_placement(text_layer(), {"layer_id": "name", "w": 5, "h": 5}, 10, 10)
    except ValueError:
        pass
    else:
        raise AssertionError("tiny box accepted")


def test_matte_gives_soft_edges_and_no_white_fringe():
    import cv2

    from app.artwork import overlay

    bgr = np.full((120, 120, 3), 255, np.uint8)
    cv2.circle(bgr, (60, 60), 30, (40, 70, 120), -1)
    # A soft painted edge (anti-aliased ring) between the disc and the white page.
    bgr = cv2.GaussianBlur(bgr, (0, 0), 2)
    keep = np.zeros((120, 120), np.uint8)
    cv2.circle(keep, (60, 60), 31, 1, -1)
    rgba = np.asarray(Image.open(io.BytesIO(overlay.matte_rgba(bgr, keep))))
    alpha = rgba[..., 3]
    assert alpha[60, 60] == 255 and alpha[5, 5] == 0
    edge = alpha[60, 88:94]
    assert ((edge > 0) & (edge < 255)).any()  # partial alpha at the rim
    # Edge colour is the paint, not paint mixed with the white page.
    rim = (alpha > 40) & (alpha < 220)
    assert rgba[..., :3][rim].mean() < 200


def ornament_photo():
    """A white disc with old dark motifs on a dark green backdrop."""
    import cv2

    photo = np.full((300, 300, 3), (30, 70, 40), np.uint8)
    cv2.circle(photo, (150, 155), 100, (245, 245, 245), -1)
    for angle in range(0, 360, 45):
        x = int(150 + 80 * np.cos(np.deg2rad(angle)))
        y = int(155 + 80 * np.sin(np.deg2rad(angle)))
        cv2.circle(photo, (x, y), 9, (90, 110, 140), -1)  # leftover old print
    return photo


def test_snap_traces_the_real_face_upright():
    photo = ornament_photo()
    rough = [(60, 40), (240, 50), (250, 250), (55, 245)]  # Gemini's approximate corners
    quad, mask, info = mockup.snap_print_area(photo, rough, "ellipse")
    assert info["snap"] == "fitted" and mask is None
    (x0, y0), (x1, _), (_, y2), _ = quad
    assert abs((x0 + x1) / 2 - 150) < 4 and abs((y0 + y2) / 2 - 155) < 4
    assert 195 <= x1 - x0 <= 205 and y0 == quad[1][1]  # upright, the traced r=100 face


def test_lighting_layer_carries_no_old_motifs():
    photo = ornament_photo()
    quad = [(50, 55), (250, 55), (250, 255), (50, 255)]
    template = mockup.build_template(photo, quad, "ellipse", 0, "full_face", "printed", None)
    shade = template["shade"]
    # Shade on an old motif (230, 155) matches clean surface next to it (215, 155).
    assert abs(float(shade[155, 230]) - float(shade[155, 205])) < 0.05
    assert float(template["light"][155, 205]) < 0.05


def test_outline_object_uses_its_own_silhouette_and_template_round_trips():
    base = surface()
    quad = [(100, 50), (300, 50), (300, 250), (100, 250)]
    template = mockup.build_template(base, quad, "rectangle", 0, "outline", "printed", None)
    art = Image.new("RGBA", (200, 200), (255, 255, 255, 255))
    art.paste((20, 120, 200, 255), (60, 20, 140, 180))  # a tall house shape on white
    buffer = io.BytesIO()
    art.save(buffer, "PNG")
    out = np.asarray(Image.open(io.BytesIO(mockup.render_stack(base, template, buffer.getvalue()))))
    assert out[150, 110, 2] < 150 + 60 and abs(int(out[150, 200, 2]) - 200) < 40
    # Left of the house, the white canvas backdrop is gone: the photo shows.
    assert abs(int(out[150, 120, 0]) - int(base[150, 120, 0])) < 40
    files = mockup.template_files(base, template)
    loaded_base, loaded = mockup.load_template(files)
    assert loaded_base.shape == base.shape and loaded["spec"]["coverage"] == "outline"


def test_base_cutout_drops_backdrop_enclosed_between_people_and_keeps_white_pigment():
    import cv2

    from app.artwork import overlay

    art = np.full((200, 200, 3), 255, np.uint8)
    cv2.rectangle(art, (40, 40), (160, 170), (120, 90, 60), -1)  # two people side by side...
    cv2.rectangle(art, (90, 100), (110, 160), (255, 255, 255), -1)  # ...with a gap between legs
    cup = np.clip(np.random.default_rng(1).normal(242, 4, (16, 16, 3)), 0, 255)
    art[50:66, 50:66] = cup.astype(np.uint8)  # a shaded white cup (pigment)
    empty = processors_png(np.zeros((200, 200), np.uint8))
    out = np.asarray(
        Image.open(io.BytesIO(overlay.base_cutout(processors_png(art), empty))).convert("RGBA")
    )
    assert out[130, 100, 3] == 0  # the enclosed gap is backdrop
    assert out[58, 58, 3] == 255  # the cup stays
    assert out[5, 5, 3] == 0


def test_resize_keeps_cutout_edges_free_of_backdrop_colour():
    from app.artwork import processors

    rgba = np.zeros((400, 400, 4), np.uint8)
    rgba[..., :3] = 255  # transparent pixels carry white, as Muse cut-outs do
    rgba[100:300, 100:300] = (60, 40, 30, 255)
    small = np.asarray(processors.resize_rgba(Image.fromarray(rgba), (133, 133)))
    edge = (small[..., 3] > 0) & (small[..., 3] < 255)
    assert edge.any() and small[..., :3][edge].max() < 80


def processors_png(array):
    buffer = io.BytesIO()
    Image.fromarray(array).save(buffer, "PNG")
    return buffer.getvalue()


def test_matte_drops_backdrop_between_legs_under_a_hem():
    import cv2

    from app.artwork import overlay

    bgr = np.full((200, 200, 3), 255, np.uint8)
    cv2.rectangle(bgr, (60, 40), (140, 120), (60, 110, 30), -1)  # a skirt
    cv2.rectangle(bgr, (70, 120), (90, 170), (150, 180, 230), -1)  # two legs
    cv2.rectangle(bgr, (110, 120), (130, 170), (150, 180, 230), -1)
    keep = np.zeros((200, 200), np.uint8)
    cv2.rectangle(keep, (58, 38), (142, 172), 1, -1)  # the part region spans the gap
    alpha = np.asarray(Image.open(io.BytesIO(overlay.matte_rgba(bgr, keep))))[..., 3]
    assert alpha[150, 100] == 0 and alpha[150, 80] == 255 and alpha[80, 100] == 255


def test_part_review_names_the_person_by_position_not_by_number():
    from app.artwork.part_review import _where

    assert "right" in _where({"x": 0.55, "y": 0, "w": 0.4, "h": 1})
    assert "left" in _where({"x": 0.05, "y": 0, "w": 0.4, "h": 1})
    assert "not a position" in _where({"x": 0, "y": 0, "w": 1, "h": 1})
    assert "not a position" in _where(None)
    from app.artwork.part_review import PERSON_NUMBER

    assert PERSON_NUMBER.sub("", "Hair Style Person 2").strip() == "Hair Style"


def ornament_blank(colour=(244, 244, 244)):
    """A round blank on a dark backdrop, with a textured face and a gold string on top."""
    import cv2

    photo = np.full((300, 300, 3), (30, 70, 40), np.uint8)
    cv2.circle(photo, (150, 155), 100, colour, -1)
    noise = np.random.default_rng(3).normal(0, 3, (300, 300, 3))
    face = np.zeros((300, 300), np.uint8)
    cv2.circle(face, (150, 155), 100, 1, -1)
    photo = np.where(face[..., None] > 0, np.clip(photo + noise, 0, 255), photo).astype(np.uint8)
    cv2.line(photo, (150, 0), (150, 70), (200, 160, 40), 5)  # string through the rim
    return photo


def art_on_white():
    image = Image.new("RGBA", (200, 200), (255, 255, 255, 255))
    image.paste((40, 120, 60, 255), (80, 80, 120, 120))  # a small green motif
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def ornament_template(photo, **kwargs):
    quad = [(50, 55), (250, 55), (250, 255), (50, 255)]
    return mockup.build_template(photo, quad, "ellipse", 0, "full_face", "printed", None, **kwargs)


def render(photo, template):
    return np.asarray(
        Image.open(io.BytesIO(mockup.render_stack(photo, template, art_on_white()))).convert("RGB"),
        np.int16,
    )


def test_white_blank_multiplies_the_design_so_the_material_shows_through_white():
    photo = ornament_blank()
    template = ornament_template(photo, inset=mockup.PRINT_INSET)
    assert template["spec"]["substrate"] == "white"
    out = render(photo, template)
    # The design's white is the blank's own surface (texture kept, not flat paper white).
    area = out[120:140, 100:120]
    assert abs(float(area.mean()) - float(photo[120:140, 100:120].mean())) < 6
    assert float(area.std()) > 1.0
    assert out[155, 150, 1] < 150  # the motif is printed


def test_print_stops_short_of_the_rim_and_the_string_stays_on_top():
    photo = ornament_blank()
    template = ornament_template(photo, inset=mockup.PRINT_INSET, hardware=[(140, 40, 20, 40)])
    assert template["top"][60, 150] > 0.9 and template["top"][150, 150] == 0
    mask = template["mask"]
    assert mask[155, 52] < 0.5 and mask[155, 150] > 0.5  # the rim is bare
    out = render(photo, template)
    assert np.abs(out[62, 150] - photo[62, 150]).max() < 12  # string pixels unchanged


def test_dark_blank_drops_the_designs_white_backdrop():
    photo = ornament_blank(colour=(40, 40, 45))
    template = ornament_template(photo)
    assert template["spec"]["substrate"] == "colored"
    out = render(photo, template)
    assert out[110, 110].mean() < 90  # white backdrop not printed on the dark blank


def test_old_print_traces_are_painted_over_with_the_bare_material():
    import cv2

    photo = ornament_blank()
    cv2.circle(photo, (110, 120), 12, (200, 120, 150), -1)  # a leftover pink flower
    template = ornament_template(photo)
    assert template["spec"]["surface_rebuilt"] is True
    rebuilt = template["base"]
    assert np.abs(rebuilt[120, 110].astype(int) - rebuilt[150, 150].astype(int)).max() < 12
    files = mockup.template_files(photo, template)
    assert "top.png" in files
    base, loaded = mockup.load_template(files)
    assert loaded["top"].shape == base.shape[:2]


def test_top_layer_keeps_the_string_but_not_an_old_motif_beside_it():
    import cv2

    photo = ornament_blank()
    cv2.circle(photo, (170, 80), 5, (90, 110, 140), -1)  # an old leaf near the hanger
    template = ornament_template(photo, hardware=[(130, 40, 50, 50)])
    assert template["top"][62, 150] > 0.9  # string
    assert template["top"][80, 170] < 0.1  # isolated leftover is not hardware
