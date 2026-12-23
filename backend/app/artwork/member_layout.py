"""Deterministic auto-layout for 1..N enabled member slots inside the members region."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float


@dataclass(frozen=True)
class MemberLayoutInput:
    slot_id: str
    frame_w: float
    frame_h: float
    content_box: Rect  # alpha bounding box of the group's base layer in frame px


@dataclass(frozen=True)
class PlacedMember:
    slot_id: str
    rect: Rect  # placed rect (x, y, w, h) of the scaled FRAME in canvas px
    z: int
    name_anchor_x: float
    name_anchor_y: float


def _row_z_order(indices: list[int], base_z: int) -> dict[int, int]:
    """Centre member on top: outer ones get lower z, centre gets highest z."""
    n = len(indices)
    mid = (n - 1) / 2.0
    # Sort by distance from centre descending (outermost first -> lowest z).
    ordered = sorted(range(n), key=lambda i: (-abs(i - mid), i))
    return {indices[pos]: base_z + rank for rank, pos in enumerate(ordered)}


def _place_row(
    members: list[MemberLayoutInput],
    indices: list[int],
    *,
    region: Rect,
    floor_y: float,
    scale: float,
    overlap: float,
    name_y: float,
    z_map: dict[int, int],
) -> list[PlacedMember]:
    if not indices:
        return []
    n = len(indices)
    widths = [members[i].content_box.w * scale for i in indices]
    avg_w = sum(widths) / n
    step_overlap = overlap * avg_w if n > 1 else 0.0
    total_w = sum(widths) - step_overlap * (n - 1)
    cursor_x = region.x + (region.w - total_w) / 2.0

    placed: list[PlacedMember] = []
    for idx in indices:
        m = members[idx]
        cw = m.content_box.w * scale
        ch = m.content_box.h * scale
        cx_scaled = m.content_box.x * scale
        cy_scaled = m.content_box.y * scale

        # Feet (bottom of content box) anchored on floor_y.
        frame_x = cursor_x - cx_scaled
        frame_y = floor_y - (cy_scaled + ch)
        frame_w = m.frame_w * scale
        frame_h = m.frame_h * scale

        placed.append(
            PlacedMember(
                slot_id=m.slot_id,
                rect=Rect(
                    x=round(frame_x, 2),
                    y=round(frame_y, 2),
                    w=round(frame_w, 2),
                    h=round(frame_h, 2),
                ),
                z=z_map[idx],
                name_anchor_x=round(cursor_x + cw / 2.0, 2),
                name_anchor_y=round(name_y, 2),
            )
        )
        cursor_x += cw - step_overlap
    return placed


def layout_members(
    region: Rect,
    members: list[MemberLayoutInput],
    *,
    overlap: float = 0.18,
    min_scale_ratio: float = 0.55,
    gap_name: float | None = None,
    max_scale: float | None = None,
    floor_y: float | None = None,
) -> list[PlacedMember]:
    """Lay out enabled members inside `region` with uniform scale and feet on one floor line."""
    n = len(members)
    if n == 0 or region.w <= 0 or region.h <= 0:
        return []

    name_band_h = gap_name if gap_name is not None else region.h * 0.12
    name_band_h = max(0.0, min(region.h * 0.5, name_band_h))
    avail_h = max(1.0, region.h - name_band_h)
    resolved_floor_y = floor_y if floor_y is not None else region.y + avail_h
    name_y = resolved_floor_y + name_band_h / 2.0

    content_ws = [max(1.0, m.content_box.w) for m in members]
    content_hs = [max(1.0, m.content_box.h) for m in members]
    max_w = max(content_ws)
    max_h = max(content_hs)

    one_scale = min(region.w / max_w, avail_h / max_h)
    if max_scale is not None:
        one_scale = min(max_scale, one_scale)

    avg_w = sum(content_ws) / n
    total_w = sum(content_ws) - overlap * (n - 1) * avg_w
    fit_w = region.w / max(1.0, total_w)
    fit_h = avail_h / max_h
    scale = min(fit_w, fit_h)
    if max_scale is not None:
        scale = min(max_scale, scale)

    if scale < min_scale_ratio * one_scale and n >= 4:
        # Two rows: back row = tallest ceil(n/2) members, front row = rest.
        by_height = sorted(range(n), key=lambda i: (-content_hs[i], i))
        back_count = math.ceil(n / 2)
        back_set = set(by_height[:back_count])
        back_indices = [i for i in range(n) if i in back_set]
        front_indices = [i for i in range(n) if i not in back_set]

        # Compute row scale from the widest row.
        def _row_fit_w(idxs: list[int], s_mult: float) -> float:
            ws = [content_ws[i] * s_mult for i in idxs]
            aw = sum(ws) / len(idxs)
            tw = sum(ws) - overlap * (len(idxs) - 1) * aw
            return region.w / max(1.0, tw)

        row_scale = min(
            _row_fit_w(back_indices, 0.9),
            _row_fit_w(front_indices, 1.0),
            avail_h / (max_h * 1.15),
        )
        if max_scale is not None:
            row_scale = min(max_scale, row_scale)
        back_scale = row_scale * 0.9
        front_max_h = max(content_hs[i] for i in front_indices) * row_scale
        back_floor_y = resolved_floor_y - 0.25 * front_max_h

        z_map: dict[int, int] = {}
        z_map.update(_row_z_order(back_indices, 0))
        z_map.update(_row_z_order(front_indices, len(back_indices)))

        placed_back = _place_row(
            members,
            back_indices,
            region=region,
            floor_y=back_floor_y,
            scale=back_scale,
            overlap=overlap,
            name_y=name_y,
            z_map=z_map,
        )
        placed_front = _place_row(
            members,
            front_indices,
            region=region,
            floor_y=resolved_floor_y,
            scale=row_scale,
            overlap=overlap,
            name_y=name_y,
            z_map=z_map,
        )
        by_idx = {p.slot_id: p for p in [*placed_back, *placed_front]}
        return [by_idx[m.slot_id] for m in members]

    z_map = _row_z_order(list(range(n)), 0)
    return _place_row(
        members,
        list(range(n)),
        region=region,
        floor_y=resolved_floor_y,
        scale=scale,
        overlap=overlap,
        name_y=name_y,
        z_map=z_map,
    )
