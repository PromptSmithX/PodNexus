"""Unit tests for face_swap finishing (print sizing, white layer, name fitting)."""

from io import BytesIO

from PIL import Image, ImageFont

from app.face_swap.finishing import _resolve_font, build_print_and_white, largest_size_inches
from app.face_swap.mockup_base import finalize_mockup_template, prepare_mockup_crop, render_mockup
from app.storage import LocalObjectStore


def _green_bg_png() -> bytes:
    img = Image.new("RGBA", (200, 100), (0, 255, 0, 255))
    for x in range(40, 160):
        for y in range(20, 80):
            img.putpixel((x, y), (200, 50, 50, 255))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_largest_size_inches() -> None:
    assert largest_size_inches(None) == 4.0
    assert largest_size_inches({"size_variants": [{"value": 5.5, "unit": "in"}]}) == 5.5
    assert (
        largest_size_inches(
            {
                "size_variants": [
                    {"label_raw": "5.5 IN", "unit_raw": "IN", "value_raw": "5.5", "width_mm": None}
                ]
            }
        )
        == 5.5
    )
    assert round(largest_size_inches({"size_variants": [{"value": 25.4, "unit": "cm"}]}), 2) == 10.0


def test_resolve_font_uses_registry_truetype() -> None:
    font = _resolve_font("sans", 24)
    assert isinstance(font, ImageFont.FreeTypeFont)


def test_mockup_base_end_to_end_with_synthetic_photo(tmp_path) -> None:
    store = LocalObjectStore(tmp_path)
    # 120x100 grey photo with a 40x40 coloured square "design" in the center
    photo = Image.new("RGB", (120, 100), (140, 140, 140))
    for x in range(40, 80):
        for y in range(30, 70):
            photo.putpixel((x, y), (200, 40, 40))
    pbuf = BytesIO()
    photo.save(pbuf, format="JPEG")
    photo_bytes = pbuf.getvalue()

    spec = {
        "box": {"x": 333, "y": 300, "w": 334, "h": 400},
        "coverage": "outline",
        "technique": "printed",
    }
    crop_bytes, crop_box = prepare_mockup_crop(photo_bytes, spec)
    with Image.open(BytesIO(crop_bytes)) as cimg:
        erased = Image.new("RGB", cimg.size, (140, 140, 140))
    ebuf = BytesIO()
    erased.save(ebuf, format="PNG")

    mockup_files = finalize_mockup_template(store, photo_bytes, ebuf.getvalue(), crop_box, spec)
    rendered = render_mockup(store, mockup_files, _green_bg_png())
    with Image.open(BytesIO(rendered)) as rimg:
        assert rimg.size == (120, 100)

    # Also test full_face coverage
    spec_full = {**spec, "coverage": "full_face", "shape": "rectangle"}
    mockup_full = finalize_mockup_template(store, photo_bytes, ebuf.getvalue(), crop_box, spec_full)
    rendered_full = render_mockup(store, mockup_full, _green_bg_png())
    with Image.open(BytesIO(rendered_full)) as rimg:
        assert rimg.size == (120, 100)


def test_erase_no_change_raises(tmp_path) -> None:
    import pytest

    store = LocalObjectStore(tmp_path)
    photo = Image.new("RGB", (100, 100), (140, 140, 140))
    pbuf = BytesIO()
    photo.save(pbuf, format="PNG")
    photo_bytes = pbuf.getvalue()
    spec = {"box": {"x": 200, "y": 200, "w": 600, "h": 600}, "coverage": "outline"}
    crop_bytes, crop_box = prepare_mockup_crop(photo_bytes, spec)
    with pytest.raises(ValueError, match="erase_no_change"):
        finalize_mockup_template(store, photo_bytes, crop_bytes, crop_box, spec)


def test_build_print_and_white_sizing_dpi_and_alpha() -> None:
    print_bytes, white_bytes, meta = build_print_and_white(
        _green_bg_png(),
        name_text="Emma",
        text_box={"x": 100, "y": 700, "w": 800, "h": 200},
        font_name="DejaVu Sans",
        text_color_hex="#112233",
        inches=5.5,
    )
    assert meta["w"] == 1650
    assert meta["dpi"] == 300
    assert meta["inches"] == 5.5

    with Image.open(BytesIO(print_bytes)) as pimg:
        assert pimg.mode == "RGBA"
        assert max(pimg.size) == 1650
        assert round(pimg.info["dpi"][0]) == 300

    with Image.open(BytesIO(white_bytes)) as wimg:
        assert wimg.mode == "RGBA"
        assert wimg.size == (meta["w"], meta["h"])
        # White layer keeps alpha, RGB is 255
        px = wimg.getpixel((wimg.width // 2, wimg.height // 2))
        assert px[:3] == (255, 255, 255)


def _design_photo() -> bytes:
    photo = Image.new("RGB", (200, 200), (30, 90, 40))
    for x in range(60, 140):
        for y in range(50, 150):
            photo.putpixel((x, y), (230, 200, 60) if x < 100 else (40, 60, 200))
    buf = BytesIO()
    photo.save(buf, format="PNG")
    return buf.getvalue()


def _png(img: Image.Image) -> bytes:
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_erase_no_change_detected_when_muse_returns_another_size(tmp_path) -> None:
    import pytest
    from PIL import ImageFilter

    store = LocalObjectStore(tmp_path)
    photo_bytes = _design_photo()
    spec = {"box": {"x": 300, "y": 250, "w": 400, "h": 500}, "coverage": "outline"}
    crop_bytes, crop_box = prepare_mockup_crop(photo_bytes, spec)
    with Image.open(BytesIO(crop_bytes)) as cimg:
        # Muse answer: same picture, slightly blurred and a few pixels shorter.
        unchanged = cimg.convert("RGB").filter(ImageFilter.GaussianBlur(0.6))
        unchanged = unchanged.resize((cimg.width, cimg.height - 2))
        repainted = Image.new("RGB", (cimg.width, cimg.height - 2), (30, 90, 40))
    with pytest.raises(ValueError, match="erase_no_change"):
        finalize_mockup_template(store, photo_bytes, _png(unchanged), crop_box, spec)
    files = finalize_mockup_template(store, photo_bytes, _png(repainted), crop_box, spec)
    assert files["files"]


def test_mockup_without_box_is_rejected(tmp_path) -> None:
    import pytest

    with pytest.raises(ValueError, match="mockup_spec_without_box"):
        prepare_mockup_crop(_design_photo(), {"coverage": "outline"})


def test_name_box_is_kept_inside_canvas() -> None:
    import pytest

    from app.face_swap.finishing import clamp_box, draw_fitted_name
    from app.face_swap.templates import TemplateBoxV1

    assert clamp_box({"x": 105, "y": 787, "w": 878, "h": 948}) == {
        "x": 105,
        "y": 787,
        "w": 878,
        "h": 213,
    }
    assert TemplateBoxV1.model_validate({"x": 105, "y": 787, "w": 878, "h": 948}).h == 213
    with pytest.raises(ValueError):
        TemplateBoxV1.model_validate({"x": 0, "y": 995, "w": 500, "h": 300})

    canvas = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
    out = draw_fitted_name(
        canvas, "Noah", {"x": 100, "y": 787, "w": 800, "h": 948}, "sans", "#000000"
    )
    bbox = out.getbbox()
    assert bbox is not None and bbox[1] >= int(0.787 * 400) - 2 and bbox[3] <= 400


def test_multi_product_photo_is_erased_whole() -> None:
    from app.face_swap.mockup_base import (
        MOCKUP_REMOVE_ALL_PROMPT,
        MOCKUP_REMOVE_OBJECT_PROMPT,
        mockup_erase_prompt,
    )

    spec = {"box": {"x": 300, "y": 250, "w": 400, "h": 500}, "single_product": False}
    _crop, crop_box = prepare_mockup_crop(_design_photo(), spec)
    assert crop_box == {"x": 0, "y": 0, "w": 200, "h": 200}
    assert mockup_erase_prompt(spec) == MOCKUP_REMOVE_ALL_PROMPT
    assert mockup_erase_prompt({**spec, "single_product": True}) == MOCKUP_REMOVE_OBJECT_PROMPT


def test_build_print_and_white_clears_enclosed_green_hole() -> None:
    img = Image.new("RGBA", (200, 120), (0, 255, 0, 255))
    for x in range(40, 160):
        for y in range(20, 100):
            img.putpixel((x, y), (167, 139, 250, 255))
    # Enclosed hanging hole with pure #00FF00 green.
    for x in range(90, 110):
        for y in range(30, 50):
            img.putpixel((x, y), (0, 255, 0, 255))
    buf = BytesIO()
    img.save(buf, format="PNG")

    print_bytes, white_bytes, _meta = build_print_and_white(buf.getvalue(), inches=4.0)
    with Image.open(BytesIO(print_bytes)) as pimg:
        # Center of the hole (x=100-40=60 of 120 -> 50%, y=40-20=20 of 80 -> 25%).
        hx = pimg.width // 2
        hy = pimg.height // 4
        assert pimg.getpixel((hx, hy))[3] == 0
        # Design body remains opaque.
        assert pimg.getpixel((pimg.width // 2, pimg.height * 3 // 4))[3] == 255
    with Image.open(BytesIO(white_bytes)) as wimg:
        assert wimg.getpixel((wimg.width // 2, wimg.height // 4))[3] == 0
