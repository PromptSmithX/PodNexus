"""Explicit SYNTHETIC specimens, never a live-provider fallback."""

from typing import Any

from app.ai.providers.mock import MockStructuredProvider
from app.artwork.prompt_review import CRITERIA


def layer_fixture(digest: str, schema: dict[str, Any]) -> dict[str, Any]:
    return {
        "concept_title": "SYNTHETIC memorial ornament",
        "art_direction": {
            "style": "SYNTHETIC original botanical watercolor",
            "palette": ["#708866", "#bc7780", "#8b78a1", "#668ba2"],
            "lighting": "soft diffuse",
            "motifs": ["leaves", "small blossoms"],
        },
        "layers": [
            {
                "id": "background",
                "type": "choice",
                "label": "Choose Background Color",
                "role": "background",
                "framing": "canvas",
                "prompt_intent": "Original botanical border with empty central photo area and calm text zones",
                "options": [
                    {
                        "key": key,
                        "label": key.title(),
                        "derivation": "master" if i == 0 else "recolor",
                        "color_hex": color,
                    }
                    for i, (key, color) in enumerate(
                        zip(
                            ["sage", "rose", "lavender", "blue"],
                            ["#708866", "#bc7780", "#8b78a1", "#668ba2"],
                            strict=True,
                        )
                    )
                ],
                "default": "sage",
            },
            {
                "id": "photo",
                "type": "photo",
                "label": "Upload Photo",
                "role": "customer_photo",
                "framing": "box",
                "box": {"x": 0.25, "y": 0.25, "w": 0.5, "h": 0.45},
                "fit": "cover",
                "mask_shape": "ellipse",
            },
            {
                "id": "name",
                "type": "text",
                "label": "Enter Name",
                "role": "name",
                "source_field": "name",
                "framing": "box",
                "box": {"x": 0.25, "y": 0.73, "w": 0.5, "h": 0.07},
                "max_length": 12,
                "color": "#202020",
                "align": "center",
            },
            {
                "id": "year",
                "type": "text",
                "label": "Enter Year",
                "role": "year",
                "framing": "box",
                "box": {"x": 0.35, "y": 0.82, "w": 0.3, "h": 0.05},
                "max_length": 4,
                "color": "#202020",
                "align": "center",
            },
        ],
        "notes": ["SYNTHETIC fixture; not a live design or supplier fact"],
    }


def register_fixtures(provider: MockStructuredProvider, task_keys: list[str] | None = None) -> None:
    provider.fixtures.setdefault("LayerPlanDraftV1", layer_fixture)

    def prompts(digest: str, schema: dict[str, Any]) -> dict[str, Any]:
        return {
            "prompts": [
                {
                    "task_key": key,
                    "prompt": "SYNTHETIC original botanical artwork with gentle leaves, a calm empty central photo opening and empty text zones.",
                    "negative_constraints": ["No variable personalization"],
                    "qa_expectations": ["empty_center", "aligned_choices"],
                }
                for key in schema.get("x-task-keys", task_keys or ["bg-master"])
            ]
        }

    provider.fixtures.setdefault("PromptSetDraftV1", prompts)

    def review(digest: str, schema: dict[str, Any]) -> dict[str, Any]:
        return {
            "example_patterns": ["SYNTHETIC example motif"],
            "reviews": [
                {
                    "task_key": key,
                    "checks": [
                        {"criterion": name, "passed": True, "evidence": "n/a: synthetic"}
                        for name in CRITERIA
                    ],
                    "issues": [],
                }
                for key in schema.get("x-task-keys", task_keys or [])
            ],
        }

    provider.fixtures.setdefault("PromptReviewV1", review)
    provider.fixtures.setdefault(
        "OptionReviewV1",
        lambda digest, schema: {"example_patterns": ["SYNTHETIC example motif"], "options": []},
    )
    provider.fixtures.setdefault(
        "ProductMockupSurveyV1",
        lambda digest, schema: {
            "photos": [
                {
                    "usable": True,
                    "photo_number": 1,
                    "single_product": True,
                    "x": 380,
                    "y": 400,
                    "w": 240,
                    "h": 200,
                    "technique": "engraved",
                    "color_hex": "#5a3a22",
                }
            ]
        },
    )
