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
        return {
            "candidates": [
                {
                    "title_en": "[MOCK] SYNTHETIC Shared Trail Markers",
                    "summary_vi": "[MOCK] SYNTHETIC Mỗi tên là một dấu mốc trên hành trình chung; cần kiểm tra mẫu in.",
                    "target": {
                        "niche": features.niche or "[MOCK] SYNTHETIC exploration",
                        "recipient": features.recipients[0]
                        if features.recipients
                        else "[MOCK] SYNTHETIC companion",
                        "occasion": features.occasions,
                        "emotion": "[MOCK] SYNTHETIC shared journey",
                    },
                    "concept": {
                        "story": "[MOCK] SYNTHETIC Original trail markers connecting personal milestones",
                        "selling_angle": "[MOCK] SYNTHETIC Celebrate a shared journey",
                        "difference": "[MOCK] SYNTHETIC New trail metaphor and stacked marker layout rather than reference composition",
                    },
                    "art_direction": {
                        "style": "[MOCK] SYNTHETIC original line art",
                        "pattern": "[MOCK] SYNTHETIC trail dots",
                        "palette": features.palette or ["#345678"],
                        "typography": "[MOCK] SYNTHETIC verify open-license readable sans",
                    },
                    "layout": {
                        "coordinate_system": "normalized_0_1",
                        "print_region": template.region_key
                        if template
                        else (
                            context.blank.print.regions[0].key
                            if context.blank.print.regions
                            else "front"
                        ),
                        "zones": [
                            {
                                "id": "markers",
                                "rect": list(rect),
                                "asset_keys": ["marker", "name_text"],
                            }
                        ],
                        "layout_variants": [
                            {"count_range": [1, 2], "strategy": "stacked trail marker rows"}
                        ],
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
