"""Deterministic geometry: floor origins, ceil extents, clamp to canvas."""

import math

from app.artwork.contracts import Box, Canvas, LayerSpecV1, LayerType, NormBox
from app.creative.geometry import in_safe, polygon
from app.creative.geometry import overlaps as geometry_overlaps
from app.schemas.suppliers import PrintRegionGeometryV1


def to_px(box: NormBox, canvas: Canvas) -> Box:
    x, y = math.floor(box.x * canvas.width), math.floor(box.y * canvas.height)
    return Box(
        x=x,
        y=y,
        w=min(math.ceil(box.w * canvas.width), canvas.width - x),
        h=min(math.ceil(box.h * canvas.height), canvas.height - y),
    )


def overlaps(a: Box, b: Box) -> bool:
    return a.x < b.x + b.w and b.x < a.x + a.w and a.y < b.y + b.h and b.y < a.y + a.h


def validate_boxes(
    layers: list[LayerSpecV1], canvas: Canvas, geometry: PrintRegionGeometryV1 | None = None
) -> list[str]:
    errors: list[str] = []
    photos = [layer.box for layer in layers if layer.type == LayerType.PHOTO and layer.box]
    for layer in layers:
        box = layer.box
        if box is None:
            continue
        if layer.type == LayerType.TEXT:
            if box.h < canvas.height * 0.03:
                errors.append(f"{layer.id}:text_height_below_3_percent")
            if any(overlaps(box, photo) for photo in photos):
                errors.append(f"{layer.id}:text_photo_overlap")
        if layer.type == LayerType.PHOTO and not 0.6 <= box.w / box.h <= 1.67:
            errors.append(f"{layer.id}:photo_aspect")
        if geometry and layer.type in (LayerType.TEXT, LayerType.PHOTO):
            rect = (
                box.x / canvas.width,
                box.y / canvas.height,
                box.w / canvas.width,
                box.h / canvas.height,
            )
            if geometry.safe and not any(
                in_safe(rect, polygon(shape, geometry)) for shape in geometry.safe
            ):
                errors.append(f"{layer.id}:outside_safe_area")
            if any(
                geometry_overlaps(rect, polygon(shape, geometry)) for shape in geometry.exclusion
            ):
                errors.append(f"{layer.id}:exclusion_overlap")
    return errors
