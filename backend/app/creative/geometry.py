"""Conservative geometry: touching an exclusion is unsafe; safe boundaries are allowed."""

import math

from app.schemas.suppliers import GeometryShapeV1, PrintRegionGeometryV1

Point = tuple[float, float]
Rect = tuple[float, float, float, float]


def polygon(shape: GeometryShapeV1, geometry: PrintRegionGeometryV1) -> list[Point]:
    if shape.rect is not None:
        x, y, w, h = shape.rect
        points = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    else:
        points = shape.polygon or []
    if geometry.coordinate_system == "mm":
        return [(x / geometry.canvas_w, y / geometry.canvas_h) for x, y in points]
    return points


def cross(a: Point, b: Point, c: Point) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def on_segment(p: Point, a: Point, b: Point) -> bool:
    return (
        abs(cross(a, b, p)) < 1e-10
        and min(a[0], b[0]) - 1e-10 <= p[0] <= max(a[0], b[0]) + 1e-10
        and min(a[1], b[1]) - 1e-10 <= p[1] <= max(a[1], b[1]) + 1e-10
    )


def contains(p: Point, poly: list[Point]) -> bool:
    inside = False
    for a, b in zip(poly, poly[1:] + poly[:1], strict=True):
        if on_segment(p, a, b):
            return True
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (
            b[1] - a[1]
        ) + a[0]:
            inside = not inside
    return inside


def intersects(a: Point, b: Point, c: Point, d: Point) -> bool:
    return (cross(a, b, c) * cross(a, b, d) < 0 and cross(c, d, a) * cross(c, d, b) < 0) or any(
        (on_segment(a, c, d), on_segment(b, c, d), on_segment(c, a, b), on_segment(d, a, b))
    )


def rect_points(rect: Rect) -> list[Point]:
    x, y, w, h = rect
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


def in_safe(rect: Rect, safe: list[Point]) -> bool:
    points = rect_points(rect)
    if not all(contains(p, safe) for p in points):
        return False
    # A concave safe polygon may cut through a rectangle whose corners all fit.
    # Reject any safe-region vertex strictly inside the zone (conservative).
    x, y, w, h = rect
    if any(x + 1e-10 < a < x + w - 1e-10 and y + 1e-10 < b < y + h - 1e-10 for a, b in safe):
        return False
    for a, b in zip(points, points[1:] + points[:1], strict=True):
        for c, d in zip(safe, safe[1:] + safe[:1], strict=True):
            if (
                cross(a, b, c) * cross(a, b, d) < -1e-10
                and cross(c, d, a) * cross(c, d, b) < -1e-10
            ):
                return False
    return True


def overlaps(rect: Rect, exclusion: list[Point]) -> bool:
    points = rect_points(rect)
    return (
        any(contains(p, exclusion) for p in points)
        or any(contains(p, points) for p in exclusion)
        or any(
            intersects(a, b, c, d)
            for a, b in zip(points, points[1:] + points[:1], strict=True)
            for c, d in zip(exclusion, exclusion[1:] + exclusion[:1], strict=True)
        )
    )


def normalized(rect: Rect) -> bool:
    x, y, w, h = rect
    return (
        all(math.isfinite(v) for v in rect)
        and x >= 0
        and y >= 0
        and w > 0
        and h > 0
        and x + w <= 1 + 1e-10
        and y + h <= 1 + 1e-10
    )
