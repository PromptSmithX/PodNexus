"""Pure mockup template helpers for face swap (reusing app.artwork.mockup)."""

from typing import Any

import numpy as np

from app.artwork.mockup import (
    PRINT_INSET,
    box_to_px,
    build_template,
    crop,
    crop_rect,
    encode_png,
    load_photo,
    load_template,
    paste_back,
    quad_px,
    render_stack,
    snap_print_area,
    template_files,
)
from app.artwork.task_graph import MOCKUP_REMOVE_OBJECT_PROMPT
from app.storage import ObjectStore, content_key

__all__ = [
    "MOCKUP_REMOVE_ALL_PROMPT",
    "MOCKUP_REMOVE_OBJECT_PROMPT",
    "erase_unchanged",
    "mockup_erase_prompt",
    "finalize_mockup_template",
    "prepare_mockup_crop",
    "render_mockup",
]


ERASE_MIN_CHANGE = 12.0

# Used when the chosen photo shows several products: one left behind would still show the
# reference shop's design next to ours (live: a two-ornament hero photo).
MOCKUP_REMOVE_ALL_PROMPT = (
    "Use the reference image as the exact base: same background, lighting and camera. "
    "Remove every decorated product in the image completely (each whole cut-out shape, every "
    "edge and its shadow), and also any inset photo circle, arrow, sticker or text overlay; "
    "fill those areas with the background exactly as it continues around them; keep hanging "
    "strings, ribbons or hooks. Every other pixel stays identical. No new objects, text or marks."
)


def mockup_erase_prompt(spec: dict[str, Any]) -> str:
    """Muse prompt that empties the mockup photo for our design."""
    if spec.get("single_product") is False:
        return MOCKUP_REMOVE_ALL_PROMPT
    return MOCKUP_REMOVE_OBJECT_PROMPT


def _spec_box(spec: dict[str, Any]) -> dict[str, Any]:
    box = spec.get("box") or spec.get("design_box")
    if not isinstance(box, dict):
        raise ValueError("mockup_spec_without_box")
    return box


def erase_unchanged(before: np.ndarray, after: np.ndarray, box: tuple[int, int, int, int]) -> bool:
    """True when the design area barely changed, i.e. Muse did not remove the design.

    Compared on the pasted-back photo (same size as the original), inside the design box only.
    """
    x, y, bw, bh = box
    a = before[y : y + bh, x : x + bw].astype(np.float32)
    b = after[y : y + bh, x : x + bw].astype(np.float32)
    if a.size == 0 or a.shape != b.shape:
        return False
    return float(np.mean(np.abs(a - b))) < ERASE_MIN_CHANGE


def prepare_mockup_crop(photo_bytes: bytes, spec: dict[str, Any]) -> tuple[bytes, dict[str, int]]:
    """Crop the product photo around spec['box'] with margin for Muse object removal."""
    base = load_photo(photo_bytes)
    h, w = base.shape[:2]
    if spec.get("single_product") is False:
        rect = (0, 0, w, h)  # every product on the photo is erased, so Muse edits it whole
    else:
        rect = crop_rect(box_to_px(_spec_box(spec), w, h), w, h)
    cropped = crop(base, rect)
    return encode_png(cropped), {
        "x": rect[0],
        "y": rect[1],
        "w": rect[2],
        "h": rect[3],
    }


def finalize_mockup_template(
    store: ObjectStore,
    photo_bytes: bytes,
    erased_crop_bytes: bytes,
    crop_box: dict[str, int],
    spec: dict[str, Any],
) -> dict[str, Any]:
    """Paste erased crop back, snap print area, build template, and store files."""
    base = load_photo(photo_bytes)
    erased = load_photo(erased_crop_bytes)
    rect = (crop_box["x"], crop_box["y"], crop_box["w"], crop_box["h"])
    clean_base, _ = paste_back(base, erased, rect)
    h, w = clean_base.shape[:2]
    box_rect = box_to_px(_spec_box(spec), w, h)
    if erase_unchanged(base, clean_base, box_rect):
        raise ValueError("erase_no_change")

    quad = spec.get("quad")
    pts = quad_px(
        [int(v) for v in quad] if isinstance(quad, list) else None,
        box_rect,
        w,
        h,
    )

    shape = str(spec.get("shape") or "rectangle")
    coverage = str(spec.get("coverage") or "inside")
    if coverage not in ("full_face", "outline", "mark"):
        coverage = "outline"
    technique = str(spec.get("technique") or "printed")
    if technique not in ("printed", "engraved", "embroidered", "embossed", "other"):
        technique = "printed"
    corner_radius = float(spec.get("corner_radius") or 0.0)
    color_hex = str(spec.get("color_hex") or "#FFFFFF")

    edge_hex = spec.get("edge_hex")
    gloss = str(spec.get("gloss") or "matte")

    if coverage == "full_face":
        pts, _, _ = snap_print_area(clean_base, pts, shape)

    clean_png = encode_png(clean_base)
    clean_key = content_key(clean_png)
    store.put(clean_key, clean_png)

    template = build_template(
        clean_base,
        pts,
        shape=shape,
        corner_radius=corner_radius,
        coverage=coverage,
        technique=technique,
        color_hex=color_hex,
        edge_hex=str(edge_hex) if edge_hex else None,
        gloss=gloss,
        inset=PRINT_INSET if coverage == "full_face" else 0.0,
    )
    files: dict[str, str] = {}
    for name, payload in template_files(clean_base, template).items():
        k = content_key(payload)
        store.put(k, payload)
        files[name] = k
    return {
        "base_key": clean_key,
        "files": files,
    }


def render_mockup(store: ObjectStore, mockup_files: dict[str, Any], artwork_png: bytes) -> bytes:
    """Render artwork_png onto the stored mockup template."""
    files = mockup_files.get("files") or {}
    loaded_files = {name: store.get(key) for name, key in files.items()}
    loaded_base, loaded_template = load_template(loaded_files)
    return render_stack(loaded_base, loaded_template, artwork_png)
