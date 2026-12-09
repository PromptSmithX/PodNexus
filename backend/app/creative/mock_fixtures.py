"""Explicit deterministic fixture registration; synthetic content never enters live origins."""

from typing import Any

from app.ai.providers.mock import MockStructuredProvider
from app.creative.context import CreativeContext
from app.creative.geometry import in_safe, overlaps, polygon
from app.schemas.enums import DataOrigin


def register_fixtures(provider: MockStructuredProvider, context: CreativeContext) -> None:
    if context.data_origin != DataOrigin.FIXTURE:
        raise ValueError("mock_creative_requires_fixture_origin")

    def factory(digest: str, schema: dict[str, Any]) -> dict[str, Any]:
        template = next((t for t in context.templates if t.geometry), None)
        rect = (0.2, 0.35, 0.6, 0.4)
        if template and template.geometry:
            geometry = template.geometry
            for size in (0.6, 0.45, 0.3, 0.15, 0.05):
                found = False
                for yi in range(1, 19):
                    for xi in range(1, 19):
                        candidate = (xi / 20, yi / 20, size, size)
                        if any(
                            in_safe(candidate, polygon(s, geometry)) for s in geometry.safe
                        ) and not any(
                            overlaps(candidate, polygon(s, geometry)) for s in geometry.exclusion
                        ):
                            rect = candidate
                            found = True
                            break
                    if found:
                        break
                if found:
                    break
        features = context.features
        themes = [
            (
                "Shared Trail Markers",
                "Mỗi tên là một dấu mốc trên hành trình chung",
                "companion",
                "shared journey",
                "Original trail markers connecting personal milestones",
                "Celebrate a shared journey",
                "New trail metaphor and stacked marker layout rather than reference composition",
                "stacked trail marker rows",
            ),
            (
                "Botanical Pressed Keepsake",
                "Lá ép tự nhiên gắn tên kỷ niệm gia đình",
                "relative",
                "warm nostalgia",
                "Botanical pressed leaves framing family initials in concentric rings",
                "Preserve seasonal memories",
                "Pressed herbarium ring instead of standard badge framing",
                "radial botanical ring",
            ),
            (
                "Pawprint Botanical Wreath",
                "Vòng hoa lá nhỏ khắc tên thú cưng thân yêu",
                "pet_lover",
                "playful affection",
                "Handsketched botanical wreath cradling playful pet silhouette medallions",
                "Honor everyday furry joy",
                "Botanical wreath border with interchangeable pet silhouette badges",
                "wreath silhouette medallion",
            ),
            (
                "Celestial Sundial Crest",
                "Đồng hồ mặt trời khắc tên kỷ niệm trang trọng",
                "mourner",
                "timeless remembrance",
                "Engraved astronomical sundial crest honoring cherished milestone years",
                "Preserve enduring memory",
                "Sundial gnomon motif with engraved numeral border",
                "sundial arc crest",
            ),
            (
                "Coastal Compass Coordinates",
                "La bàn hàng hải đánh dấu tọa độ quê hương",
                "traveler",
                "homecoming pride",
                "Maritime compass rose pointing toward cherished coastal coordinates",
                "Carry your favorite harbor",
                "Nautical compass geometry with coordinate banner",
                "compass rose medallion",
            ),
            (
                "Winter Cabin Lanterns",
                "Đèn lồng gỗ ấm áp cho mùa đoàn tụ",
                "household",
                "cozy reunion",
                "Glowing cabin lanterns arranged along a snowy pine ridge",
                "Light up winter gatherings",
                "Layered lantern silhouette with arched name plaques",
                "arched lantern garland",
            ),
        ]
        region_key = (
            template.region_key
            if template
            else (context.blank.print.regions[0].key if context.blank.print.regions else "front")
        )
        niche_text = (features.niche or "").lower()
        idx = (
            1
            if "family" in niche_text
            else 2
            if "pet" in niche_text
            else 3
            if "memorial" in niche_text
            else 4
            if "coastal" in niche_text
            else 5
            if "winter" in niche_text
            else 0
        )
        title_en, summary_vi, recipient, emotion, story, angle, diff, strategy = themes[idx]
        return {
            "candidates": [
                {
                    "title_en": f"[MOCK] SYNTHETIC {title_en}",
                    "summary_vi": f"[MOCK] SYNTHETIC {summary_vi}; cần kiểm tra mẫu in.",
                    "target": {
                        "niche": features.niche or f"[MOCK] SYNTHETIC {emotion}",
                        "recipient": features.recipients[0]
                        if features.recipients
                        else f"[MOCK] SYNTHETIC {recipient}",
                        "occasion": features.occasions,
                        "emotion": f"[MOCK] SYNTHETIC {emotion}",
                    },
                    "concept": {
                        "story": f"[MOCK] SYNTHETIC {story}",
                        "selling_angle": f"[MOCK] SYNTHETIC {angle}",
                        "difference": f"[MOCK] SYNTHETIC {diff}",
                    },
                    "art_direction": {
                        "style": "[MOCK] SYNTHETIC original line art",
                        "pattern": "[MOCK] SYNTHETIC trail dots",
                        "palette": features.palette or ["#345678"],
                        "typography": "[MOCK] SYNTHETIC verify open-license readable sans",
                    },
                    "layout": {
                        "coordinate_system": "normalized_0_1",
                        "print_region": region_key,
                        "zones": [
                            {
                                "id": "markers",
                                "rect": list(rect),
                                "asset_keys": ["marker", "name_text"],
                            }
                        ],
                        "layout_variants": [{"count_range": [1, 2], "strategy": strategy}],
                    },
                    "personalization": {
                        "fields": [
                            {
                                "key": "count",
                                "type": "integer_select",
                                "required": True,
                                "options": [1, 2],
                                "min": 1,
                                "max": 2,
                            },
                            {
                                "key": "name",
                                "type": "text",
                                "required": True,
                                "repeat_by": "count",
                                "max_length": 8,
                                "layer_slots": ["name_text"],
                            },
                        ],
                        "dependencies": [],
                        "overflow_policy": "reject",
                        "defaults": {"count": 1},
                    },
                    "asset_plan": [
                        {
                            "key": "marker",
                            "kind": "original illustration",
                            "variants": [],
                            "anchor": "center",
                            "layer_order": 1,
                        },
                        {
                            "key": "name_text",
                            "kind": "editable text",
                            "variants": [],
                            "anchor": "center",
                            "layer_order": 2,
                        },
                    ],
                    "visual_requests": [
                        {"role": "concept_artwork", "reference_policy": "blank_geometry_only"},
                        {
                            "role": "product_mockup",
                            "reference_policy": "original_artwork_plus_blank",
                        },
                    ],
                    "production": {
                        "status": "concept_only",
                        "complexity": "low",
                        "risks": [
                            "[MOCK] SYNTHETIC Verify physical text size and supplier geometry"
                        ],
                        "designer_checks": [
                            "[MOCK] SYNTHETIC font rights, min/max count, longest names, supplier print proof"
                        ],
                    },
                }
            ]
        }

    provider.fixtures["CreativeCandidatesV1"] = factory
