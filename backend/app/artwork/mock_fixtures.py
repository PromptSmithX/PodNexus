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
    provider.fixtures.setdefault(
        "MemberGroupDraftV1", lambda digest, schema: member_group_fixture("person")
    )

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


def family_layers(width: int = 1000, height: int = 1000) -> list[dict[str, Any]]:
    """SYNTHETIC member-type plan: two person types, one animal type, two member slots.

    Each group's layers share one standard frame; the slots place a group on the design and
    each slot has its own name layer.
    """
    frame = {"x": 0, "y": 0, "w": width // 4, "h": height // 2}

    def part(
        group: str, kind: str, role: str, options: list[tuple[str, str, str]]
    ) -> dict[str, Any]:
        return {
            "id": f"{group}-{kind}",
            "order": 1,
            "type": "choice",
            "label": kind.title(),
            "framing": "box",
            "box": frame,
            "role": role,
            "group": group,
            "default": options[0][0],
            "options": [
                {"key": key, "label": label, "derivation": derivation}
                for key, label, derivation in options
            ],
        }

    def person(group: str) -> list[dict[str, Any]]:
        return [
            {
                "id": f"{group}-body",
                "order": 1,
                "type": "image",
                "label": f"{group.title()} Body",
                "framing": "box",
                "box": frame,
                "role": "base_character",
                "group": group,
            },
            part(
                group,
                "hair",
                "part_hair",
                [("short", "Short", "master"), ("long", "Long", "generate")],
            ),
            part(
                group,
                "top",
                "part_top",
                [("tee", "Tee", "master"), ("shirt", "Shirt", "generate")],
            ),
        ]

    layers = [
        *person("man"),
        *person("woman"),
        part("dog", "breed", "part_body", [("lab", "Lab", "master"), ("pug", "Pug", "generate")]),
    ]
    slot_boxes = [
        {"x": 50, "y": 300, "w": 400, "h": 500},
        {"x": 550, "y": 300, "w": 400, "h": 500},
    ]
    for number, (box, default) in enumerate(zip(slot_boxes, ("man", "woman"), strict=True), 1):
        layers.append(
            {
                "id": f"slot-{number}",
                "order": 1,
                "type": "choice",
                "label": f"Member {number}",
                "framing": "box",
                "box": box,
                "role": "member_slot",
                "default": default,
                "options": [
                    {"key": g, "label": g.title(), "derivation": "master" if i == 0 else "generate"}
                    for i, g in enumerate(("man", "woman", "dog"))
                ],
            }
        )
        layers.append(
            {
                "id": f"name-{number}",
                "order": 1,
                "type": "text",
                "label": f"Name {number}",
                "framing": "box",
                "box": {"x": box["x"], "y": 820, "w": box["w"], "h": 80},
                "max_length": 12,
                "font_id": "geist-regular",
                "color": "#202020",
                "role": "name",
                "group": f"slot-{number}",
            }
        )
    return layers


MEMBER_TYPES = (
    {"key": "man", "label": "Man", "kind": "person", "source_fields": []},
    {"key": "woman", "label": "Woman", "kind": "person", "source_fields": []},
    {"key": "dog", "label": "Dog", "kind": "animal", "source_fields": []},
)


def member_skeleton_fixture(digest: str, schema: dict[str, Any]) -> dict[str, Any]:
    """SYNTHETIC skeleton: the shared layers, two member slots, a name per slot and the types."""
    draft = layer_fixture(digest, schema)
    for layer in draft["layers"]:
        if layer["id"] == "name":
            layer["group"] = "slot-1"
    for number, (x, default) in enumerate(((0.02, "man"), (0.7, "woman")), 1):
        draft["layers"].append(
            {
                "id": f"slot-{number}",
                "type": "choice",
                "label": f"Member {number}",
                "role": "member_slot",
                "framing": "box",
                "box": {"x": x, "y": 0.02, "w": 0.28, "h": 0.21},
                "default": default,
                "prompt_intent": "A place where one member stands",
                "options": [
                    {"key": m["key"], "label": m["label"], "derivation": "generate"}
                    for m in MEMBER_TYPES
                ],
            }
        )
        draft["layers"][-1]["options"][0]["derivation"] = "master"
    draft["member_types"] = [dict(m) for m in MEMBER_TYPES]
    return draft


def member_group_fixture(kind: str = "person") -> dict[str, Any]:
    """SYNTHETIC layers of one member type (ids and group are set by the planner)."""
    box = {"x": 0.3, "y": 0.3, "w": 0.2, "h": 0.4}

    def choice(ident: str, role: str, options: list[str]) -> dict[str, Any]:
        return {
            "id": ident,
            "type": "choice",
            "label": ident.title(),
            "role": role,
            "framing": "box",
            "box": box,
            "default": options[0],
            "prompt_intent": f"Original {ident} option",
            "options": [
                {"key": key, "label": key.title(), "derivation": "master" if i == 0 else "generate"}
                for i, key in enumerate(options)
            ],
        }

    if kind == "animal":
        return {"layers": [choice("breed", "part_body", ["lab", "pug"])]}
    return {
        "layers": [
            {
                "id": "body",
                "type": "image",
                "label": "Body",
                "role": "base_character",
                "framing": "box",
                "box": box,
                "prompt_intent": "A plain standing figure",
            },
            choice("hair", "part_hair", ["short", "long"]),
            choice("top", "part_top", ["tee", "shirt"]),
        ]
    }
