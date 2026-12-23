"""Cut-to-shape blanks: the print file's alpha outline is the cut line."""

import io

import numpy as np
from PIL import Image, ImageDraw

from app.artwork import overlay
from app.artwork.qa import cut_outline_check


def _png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def _art(speck: bool = False) -> bytes:
    """A red ring (white hole inside) on a shared blue base, on Muse's white backdrop."""
    image = Image.new("RGB", (400, 400), "white")
    draw = ImageDraw.Draw(image)
    draw.ellipse((100, 60, 300, 260), fill=(200, 30, 30))
    draw.ellipse((160, 120, 240, 200), fill=(255, 255, 255))
    draw.rectangle((80, 240, 320, 330), fill=(30, 60, 200))
    if speck:
        draw.ellipse((20, 20, 26, 26), fill=(0, 0, 0))
    return _png(image)


def _alpha(png: bytes) -> np.ndarray:
    return np.array(Image.open(io.BytesIO(png)).convert("RGBA"))[:, :, 3]


def test_outside_white_goes_transparent_enclosed_space_stays():
    out, details = overlay.cutout_silhouette(_art())
    alpha = _alpha(out)
    assert alpha[5, 5] == 0 and alpha[395, 395] == 0
    assert alpha[150, 200] == 255  # the ring itself
    assert alpha[160, 200] == 255  # enclosed white hole is never cut out
    assert details["pieces"] == 1


def test_loose_specks_are_dropped():
    out, details = overlay.cutout_silhouette(_art(speck=True))
    assert _alpha(out)[23, 23] == 0
    assert details["specks_dropped"] == 1 and details["pieces"] == 1


def test_cut_outline_check():
    alpha = _alpha(overlay.cutout_silhouette(_art())[0])
    assert cut_outline_check(alpha, "bg", None).status == "pass"
    opaque = np.full((400, 400), 255, np.uint8)
    assert cut_outline_check(opaque, "bg", None).status == "fail"
    two = np.zeros((400, 400), np.uint8)
    two[50:150, 50:150] = 255
    two[250:350, 250:350] = 255
    result = cut_outline_check(two, "bg", None)
    assert result.status == "fail" and result.evidence["pieces"] == 2
    hair = alpha.copy()
    hair[0:240, 199:201] = 255  # a 2 px wire up to the top edge
    hair[0:2, 199:201] = 0
    assert cut_outline_check(hair, "bg", None).status in {"pass", "warn"}


def test_hanging_tab_and_rim_are_code_made():
    cut, _ = overlay.cutout_silhouette(_art())
    out, details = overlay.finish_cut_shape(cut, hanging=True)
    rgba = np.array(Image.open(io.BytesIO(out)).convert("RGBA"))
    cx, cy = details["tab_center"]
    r = details["tab_radius_px"]
    # Centred on the art, a transparent hole inside a white tab, white rim around the art.
    assert abs(cx - 200) <= 10
    assert rgba[int(cy - 0.12 * r), cx, 3] == 0
    assert rgba[int(cy - 0.12 * r) - int(0.8 * r), cx, 3] == 255
    assert tuple(rgba[int(cy - 0.12 * r) - int(0.8 * r), cx, :3]) == (255, 255, 255)
    assert rgba[250, 80 - details["rim_px"] // 2, 3] > 200  # rim left of the base
    assert rgba[5, 5, 3] == 0
    flat, details = overlay.finish_cut_shape(cut, hanging=False)
    assert "tab_center" not in details


def test_art_without_room_is_scaled_to_fit_the_tab():
    image = Image.new("RGB", (400, 400), "white")
    ImageDraw.Draw(image).rectangle((10, 2, 390, 398), fill=(200, 30, 30))
    cut, _ = overlay.cutout_silhouette(_png(image))
    out, details = overlay.finish_cut_shape(cut, hanging=True)
    assert details["scale"] < 1.0
    rgba = np.array(Image.open(io.BytesIO(out)).convert("RGBA"))
    assert details["tab_center"][1] - details["tab_radius_px"] >= 0
    assert rgba[0, 0, 3] == 0


def test_outline_mockup_hangs_hole_on_string():
    import io

    import cv2
    import numpy as np
    from PIL import Image

    from app.artwork import mockup

    base = np.full((400, 400, 3), 40, np.uint8)
    cv2.line(base, (200, 0), (200, 90), (230, 190, 60), 3)  # a gold string, ends at y=90
    template = mockup.build_template(
        base,
        [(100, 100), (300, 100), (300, 300), (100, 300)],
        "contour",
        0.0,
        "outline",
        "printed",
        None,
        hardware=[(185, 0, 30, 100)],
    )
    hx, hy = template["spec"]["hanger"]
    assert abs(hx - 200) <= 2 and 86 <= hy <= 93
    assert template["top"][50, 200] > 0.5 and template["top"][50, 150] == 0

    art = np.zeros((200, 200, 4), np.uint8)
    cv2.circle(art, (60, 110), 50, (255, 0, 0, 255), -1)  # body, off-centre on purpose
    cv2.circle(art, (60, 45), 16, (255, 255, 255, 255), -1)  # tab
    cv2.circle(art, (60, 45), 7, (0, 0, 0, 0), -1)  # hole
    hole = mockup.art_hole(art[..., 3].astype(np.float32))
    assert hole is not None and abs(hole[0] - 60) < 1.5 and abs(hole[1] - 45) < 1.5
    buf = io.BytesIO()
    Image.fromarray(art).save(buf, "PNG")
    out = np.asarray(Image.open(io.BytesIO(mockup.render_stack(base, template, buf.getvalue()))))
    # The red body now hangs straight below the string, not where the box was.
    red = (out[..., 0] > 150) & (out[..., 1] < 90)
    ys, xs = np.nonzero(red)
    assert abs(np.median(xs) - 200) < 12 and ys.min() > 90


def test_survey_reports_item_finish_and_hanging():
    from app.artwork.contracts import MockupPhotoV1

    photo = dict(photo_number=1, usable=True, x=10, y=10, w=500, h=500, coverage="outline")
    spec = MockupPhotoV1(**photo, hangs_from_hole=True, edge_hex="#8a5a2b", gloss="matte").to_spec()
    assert spec is not None and spec.hangs_from_hole and spec.edge_hex == "#8a5a2b"
    assert spec.gloss == "matte"
    # A malformed colour is dropped, the rest of the answer stays usable.
    loose = MockupPhotoV1(**photo, edge_hex="brown").to_spec()
    assert loose is not None and loose.edge_hex is None and not loose.hangs_from_hole


def test_outline_finish_follows_gloss():
    import io

    import numpy as np
    from PIL import Image

    from app.artwork import mockup

    base = np.full((300, 300, 3), 60, np.uint8)
    quad = [(50, 50), (250, 50), (250, 250), (50, 250)]
    art = np.zeros((100, 100, 4), np.uint8)
    art[10:90, 10:90] = (100, 100, 100, 255)
    buf = io.BytesIO()
    Image.fromarray(art).save(buf, "PNG")

    def face(gloss: str) -> float:
        template = mockup.build_template(
            base, quad, "contour", 0.0, "outline", "printed", None, gloss=gloss
        )
        out = np.asarray(
            Image.open(io.BytesIO(mockup.render_stack(base, template, buf.getvalue())))
        )
        return float(out[60:240, 60:240].mean())

    assert face("glossy") > face("matte") + 1
