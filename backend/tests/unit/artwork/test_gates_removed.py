"""Tests for Part 1: Gemini->Muse gate removal and deterministic code repairs."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

from app.artwork.contracts import (
    ArtDirectionV1,
    Box,
    ChoiceOptionV1,
    DraftLayerV1,
    Framing,
    LayerPlanDraftV1,
    LayerType,
    MemberTypeV1,
)
from app.artwork.option_review import review_options
from app.artwork.plan_repair import (
    repair_draft,
    repair_glyph_and_phrase_choices,
    repair_member_groups,
)
from app.artwork.prompt_review import review_prompt_set
from app.artwork.sanitize import scrub_text


def _art_direction() -> ArtDirectionV1:
    return ArtDirectionV1(
        style="watercolor", palette=["#112233", "#445566"], lighting="soft", motifs=["floral"]
    )


def _sample_draft(
    layers: list[DraftLayerV1], member_types: list[MemberTypeV1] | None = None
) -> LayerPlanDraftV1:
    return LayerPlanDraftV1(
        concept_title="Family Portrait",
        art_direction=_art_direction(),
        layers=layers,
        member_types=member_types or [],
    )


def test_denylist_scrub_removes_offending_words_and_keeps_rest():
    cleaned, changed = scrub_text("A cute pawfecthouse family portrait", {"pawfecthouse"})
    assert changed is True
    assert cleaned == "A cute family portrait"


def test_denylist_scrub_empty_when_only_offending_word():
    cleaned, changed = scrub_text("pawfecthouse", {"pawfecthouse"})
    assert changed is True
    assert cleaned == ""


def test_rounds_zero_makes_zero_gemini_calls():
    draft = _sample_draft(
        [
            DraftLayerV1(
                id="bg",
                type=LayerType.IMAGE,
                role="background",
                label="Background",
                framing=Framing.CANVAS,
                prompt_intent="soft meadow",
            )
        ]
    )
    review_mock = AsyncMock()
    revise_mock = AsyncMock()
    outcome = asyncio.run(
        review_options(draft=draft, rounds=0, review=review_mock, revise=revise_mock)
    )
    assert outcome.draft == draft
    review_mock.assert_not_called()
    revise_mock.assert_not_called()

    prompt_outcome = asyncio.run(
        review_prompt_set(
            plan=None,  # type: ignore[arg-type]
            prompts="sentinel",  # type: ignore[arg-type]
            keys=[],
            source_image_ids=[],
            rounds=0,
            review=review_mock,
            regenerate=revise_mock,
        )
    )
    assert prompt_outcome.prompts == "sentinel"
    review_mock.assert_not_called()
    revise_mock.assert_not_called()


def test_repair_draft_clamps_boxes_and_fixes_choice_defaults():
    draft = _sample_draft(
        [
            DraftLayerV1(
                id="bg",
                type=LayerType.IMAGE,
                role="background",
                label="Background",
                framing=Framing.BOX,
                box=Box(x=0, y=0, w=1, h=1),
                prompt_intent="meadow",
            ),
            DraftLayerV1(
                id="hat",
                type=LayerType.CHOICE,
                role="part_hat",
                label="Hat",
                framing=Framing.CANVAS,
                options=[
                    ChoiceOptionV1(key="red", label="Red", derivation="generate"),
                    ChoiceOptionV1(key="red", label="Red dup", derivation="generate"),
                    ChoiceOptionV1(key="blue", label="Blue", derivation="generate"),
                ],
                default="missing",
            ),
        ]
    )
    repaired = repair_draft(draft)
    bg = repaired.layers[0]
    assert bg.box is not None
    assert bg.box.x >= 0
    assert bg.box.h >= 1

    hat = repaired.layers[1]
    assert [o.key for o in hat.options] == ["red", "blue"]
    assert hat.default == "red"


def test_repair_member_groups_adds_missing_base_and_drops_extra_and_empty_slots():
    draft = _sample_draft(
        [
            DraftLayerV1(
                id="woman_hair",
                type=LayerType.CHOICE,
                role="part_hair",
                group="woman",
                label="Hair",
                framing=Framing.BOX,
                box=Box(x=0, y=0, w=1, h=1),
                options=[ChoiceOptionV1(key="long", label="Long", derivation="generate")],
                default="long",
            ),
            DraftLayerV1(
                id="man_base_1",
                type=LayerType.IMAGE,
                role="base_character",
                group="man",
                label="Man 1",
                framing=Framing.CANVAS,
                prompt_intent="man 1",
            ),
            DraftLayerV1(
                id="man_base_2",
                type=LayerType.IMAGE,
                role="base_character",
                group="man",
                label="Man 2",
                framing=Framing.CANVAS,
                prompt_intent="man 2",
            ),
            DraftLayerV1(
                id="slot_1",
                type=LayerType.CHOICE,
                role="member_slot",
                label="Person 1",
                framing=Framing.BOX,
                box=Box(x=0, y=0, w=1, h=1),
                options=[
                    ChoiceOptionV1(key="ghost", label="Ghost", derivation="generate"),
                    ChoiceOptionV1(key="woman", label="Woman", derivation="generate"),
                ],
                default="ghost",
            ),
            DraftLayerV1(
                id="slot_2",
                type=LayerType.CHOICE,
                role="member_slot",
                label="Person 2",
                framing=Framing.BOX,
                box=Box(x=0, y=0, w=1, h=1),
                options=[ChoiceOptionV1(key="ghost", label="Ghost", derivation="generate")],
                default="ghost",
            ),
            DraftLayerV1(
                id="slot_2_name",
                type=LayerType.TEXT,
                role="name",
                group="slot_2",
                label="Name 2",
                framing=Framing.BOX,
                box=Box(x=0, y=0, w=1, h=1),
                max_length=12,
                font_id="geist-regular",
                color="#000000",
            ),
        ],
        member_types=[
            MemberTypeV1(key="woman", label="Woman", kind="person"),
            MemberTypeV1(key="man", label="Man", kind="person"),
        ],
    )
    repaired = repair_member_groups(draft)
    woman_bases = [
        layer
        for layer in repaired.layers
        if layer.group == "woman" and layer.role == "base_character"
    ]
    assert len(woman_bases) == 1
    assert "mannequin" in (woman_bases[0].prompt_intent or "")

    man_bases = [
        layer
        for layer in repaired.layers
        if layer.group == "man" and layer.role == "base_character"
    ]
    assert len(man_bases) == 1
    assert man_bases[0].id == "man-base-1"

    slot_1 = next(layer for layer in repaired.layers if layer.id == "slot-1")
    assert [o.key for o in slot_1.options] == ["woman"]
    assert slot_1.default == "woman"

    assert all(layer.id != "slot-2" for layer in repaired.layers)
    assert all(layer.id != "slot-2-name" for layer in repaired.layers)


def test_repair_glyph_choice_converts_to_text_layer():
    draft = _sample_draft(
        [
            DraftLayerV1(
                id="initial",
                type=LayerType.CHOICE,
                role="monogram",
                label="Initial",
                framing=Framing.BOX,
                box=Box(x=0, y=0, w=1, h=1),
                options=[
                    ChoiceOptionV1(key="a", label="A", derivation="generate"),
                    ChoiceOptionV1(key="b", label="B", derivation="generate"),
                    ChoiceOptionV1(key="c", label="C", derivation="generate"),
                ],
                default="a",
            )
        ]
    )
    repaired = repair_glyph_and_phrase_choices(draft)
    layer = repaired.layers[0]
    assert layer.type == LayerType.TEXT
    assert layer.max_length == 1
    assert layer.font_id == "geist-regular"
    assert layer.options == []
