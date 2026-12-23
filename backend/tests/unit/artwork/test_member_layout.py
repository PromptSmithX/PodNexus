"""Tests for deterministic member_layout.layout_members."""

from __future__ import annotations

import json
from pathlib import Path

from app.artwork.member_layout import MemberLayoutInput, Rect, layout_members

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "member_layout_cases.json"


def test_member_layout_parity_cases():
    cases = json.loads(FIXTURE.read_text(encoding="utf-8"))
    for case in cases:
        region = Rect(**case["region"])
        members = [
            MemberLayoutInput(
                slot_id=m["slot_id"],
                frame_w=m["frame_w"],
                frame_h=m["frame_h"],
                content_box=Rect(**m["content_box"]),
            )
            for m in case["members"]
        ]
        result = layout_members(
            region,
            members,
            gap_name=case.get("gap_name"),
            max_scale=case.get("max_scale"),
            floor_y=case.get("floor_y"),
        )
        assert len(result) == len(case["expected"]), case["name"]
        for got, exp in zip(result, case["expected"], strict=True):
            assert got.slot_id == exp["slot_id"]
            assert got.z == exp["z"]
            assert abs(got.rect.x - exp["rect"]["x"]) <= 1.0
            assert abs(got.rect.y - exp["rect"]["y"]) <= 1.0
            assert abs(got.rect.w - exp["rect"]["w"]) <= 1.0
            assert abs(got.rect.h - exp["rect"]["h"]) <= 1.0
            assert abs(got.name_anchor_x - exp["name_anchor_x"]) <= 1.0
            assert abs(got.name_anchor_y - exp["name_anchor_y"]) <= 1.0
