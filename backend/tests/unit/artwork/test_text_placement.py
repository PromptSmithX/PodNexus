def test_placement_sets_sample_rotation_and_double_outline():
    from app.artwork.contracts import LayerSpecV1
    from app.artwork.text_placement import apply_placement

    layer = LayerSpecV1.model_validate(
        dict(
            id="team",
            order=2,
            type="text",
            label="Team",
            framing="box",
            box=dict(x=0, y=0, w=100, h=40),
            max_length=8,
            font_id="oswald-regular",
            color="#ffffff",
            role="personalization",
        )
    )
    placed = apply_placement(
        layer,
        dict(
            layer_id="team",
            x=100,
            y=100,
            w=300,
            h=100,
            text_height=60,
            color="#FFFFFF",
            stroke_color="#000000",
            stroke_width=4,
            outer_stroke_color="#ffcc00",
            outer_stroke_width=3,
            rotation=-80,
            sample_text="Warriors United",
            font_id="graduate-regular",
        ),
        1000,
        1000,
    )
    assert placed.rotation == -35 and placed.sample_text == "Warriors"
    assert [s.color for s in placed.strokes] == ["#000000", "#ffcc00"]
    assert placed.font_id == "graduate-regular"


def test_placement_in_canvas_pixels_is_converted():
    from app.artwork.contracts import LayerSpecV1
    from app.artwork.text_placement import apply_placement

    layer = LayerSpecV1.model_validate(
        dict(
            id="team",
            order=2,
            type="text",
            label="Team",
            framing="box",
            box=dict(x=0, y=0, w=100, h=40),
            max_length=8,
            font_id="oswald-regular",
            color="#ffffff",
            role="personalization",
        )
    )
    placed = apply_placement(
        layer, dict(layer_id="team", x=2165, y=2283, w=1378, h=355), 3937, 3937
    )
    assert (
        placed.box is not None and abs(placed.box.x - 2165) <= 4 and abs(placed.box.w - 1378) <= 4
    )
