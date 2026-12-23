from app.artwork import option_review
from app.artwork.contracts import LayerPlanDraftV1, OptionReviewV1
from app.artwork.mock_fixtures import layer_fixture


def draft():
    return LayerPlanDraftV1.model_validate(layer_fixture("x", {}))


def verdict(*failed):
    return OptionReviewV1(
        example_patterns=["leopard print"],
        options=[
            {
                "layer_key": "background",
                "option_key": key,
                "passed": key not in failed,
                "evidence": "x",
                "issue": "y",
            }
            for key in ["sage", "rose"]
        ],
    )


async def run(script, rounds=2):
    calls = []

    async def review(payload):
        return script.pop(0)

    async def revise(current, failed, patterns):
        calls.append((failed, patterns))
        return current

    outcome = await option_review.review_options(
        draft=draft(), rounds=rounds, review=review, revise=revise
    )
    return outcome, calls


async def test_failed_option_is_revised_with_evidence_and_patterns():
    outcome, calls = await run([verdict("rose"), verdict()])
    ((failed, patterns),) = calls
    assert failed[0]["option_key"] == "rose" and failed[0]["evidence"] == "x"
    assert patterns == ["leopard print"] and outcome.unresolved == []


async def test_unresolved_is_reported_not_blocking():
    outcome, calls = await run([verdict("rose")] * 3)
    assert len(calls) == 2
    assert outcome.diagnostics()["notes"] == ["option_review_unresolved:background:rose"]


async def test_zero_rounds_skips():
    outcome, calls = await run([], rounds=0)
    assert not calls and outcome.rounds == 0


def test_payload_lists_options_with_name_and_concept():
    layers = option_review.option_payload(draft())["layers"]
    assert layers[0]["options"][0] == {"option_key": "sage", "name": "Sage", "concept": None}


def test_review_schema_is_flat_and_clips_long_answers():
    import json

    schema = OptionReviewV1.model_json_schema()
    text = json.dumps(schema)
    for banned in ("maxLength", "maxItems", "minLength", "anyOf", '"pattern"'):
        assert banned not in text
    long = OptionReviewV1.model_validate(
        {
            "example_patterns": ["p" * 900] * 80,
            "options": [
                {"layer_key": "l", "option_key": "k", "passed": False, "evidence": "e" * 5000}
            ],
        }
    )
    assert len(long.example_patterns) == 60 and len(long.options[0].evidence) == 600


async def test_review_failure_logs_code_and_diagnostics():
    from structlog.testing import capture_logs

    from app.ai.base import AIProviderError

    async def review(payload):
        raise AIProviderError("invalid_output", diagnostics=["options.0.passed:missing"])

    async def revise(*args):
        raise AssertionError

    with capture_logs() as logs:
        outcome = await option_review.review_options(
            draft=draft(), rounds=1, review=review, revise=revise
        )
    event = next(e for e in logs if e["event"] == "option_review_failed")
    assert event["code"] == "invalid_output" and event["diagnostics"] and outcome.rounds == 0


def test_fixed_image_layer_is_reviewed_as_its_own_design():
    data = layer_fixture("x", {})
    data["layers"].append(
        {
            "id": "crest",
            "type": "image",
            "label": "Crest",
            "role": "main_graphic",
            "framing": "canvas",
            "prompt_intent": "a crest of a stag inside a wreath",
        }
    )
    plan = LayerPlanDraftV1.model_validate(data)
    crest = next(
        layer
        for layer in option_review.option_payload(plan)["layers"]
        if layer["layer_key"] == "crest"
    )
    assert crest["options"] == [
        {
            "option_key": option_review.DESIGN_KEY,
            "name": "crest",
            "concept": "a crest of a stag inside a wreath",
        }
    ]
    result = OptionReviewV1(
        options=[
            {
                "layer_key": "crest",
                "option_key": option_review.DESIGN_KEY,
                "passed": False,
                "evidence": "stag in wreath",
                "issue": "pick another motif",
            }
        ]
    )
    assert option_review._failed(result, plan)[0]["option_key"] == option_review.DESIGN_KEY


def test_review_rounds_zero_by_default():
    from app.core.settings import Settings

    assert Settings().artwork_option_review_rounds == 0
    assert Settings().artwork_prompt_review_rounds == 0


def test_replacements_patch_only_the_flagged_options():
    from app.artwork.contracts import OptionReplacementV1

    current = draft()
    failed = [{"layer_key": "background", "option_key": "rose", "evidence": "x", "issue": "y"}]
    new = OptionReplacementV1(
        layer_key="background",
        option_key="rose",
        new_key="Dusty Coral",
        label="Dusty Coral",
        prompt_intent="soft coral wash with fine linen texture",
    )
    unflagged = OptionReplacementV1(
        layer_key="background", option_key="sage", new_key="x", label="X", prompt_intent="no"
    )
    patched = option_review.apply_replacements(current, failed, [new, unflagged])
    before = {o.key: o for o in current.layers[0].options}
    after = {o.key: o for o in patched.layers[0].options}
    assert list(after) == ["sage", "dusty-coral", "lavender", "blue"]
    changed = after["dusty-coral"]
    assert changed.label == "Dusty Coral" and changed.prompt_intent.startswith("soft coral")
    # derivation, colour and every other option stay exactly as planned
    assert (changed.derivation, changed.color_hex) == (
        before["rose"].derivation,
        before["rose"].color_hex,
    )
    assert after["sage"] == before["sage"] and patched.layers[1:] == current.layers[1:]
    assert patched.layers[0].default == current.layers[0].default


def test_replacement_keeps_default_and_old_key_when_new_key_is_taken():
    from app.artwork.contracts import OptionReplacementV1

    current = draft()
    failed = [{"layer_key": "background", "option_key": "sage", "evidence": "", "issue": ""}]
    taken = OptionReplacementV1(
        layer_key="background", option_key="sage", new_key="rose", label="Fresh", prompt_intent="p"
    )
    patched = option_review.apply_replacements(current, failed, [taken])
    assert [o.key for o in patched.layers[0].options][0] == "sage"
    assert patched.layers[0].options[0].label == "Fresh"
    empty = option_review.apply_replacements(current, failed, [])
    assert empty == current


def test_replacement_renames_the_default_option_and_a_fixed_design():
    from app.artwork.contracts import OptionReplacementV1

    data = layer_fixture("x", {})
    data["layers"].append(
        {
            "id": "crest",
            "type": "image",
            "label": "Crest",
            "role": "main_graphic",
            "framing": "canvas",
            "prompt_intent": "old crest",
        }
    )
    plan = LayerPlanDraftV1.model_validate(data)
    failed = [
        {"layer_key": "background", "option_key": "sage", "evidence": "", "issue": ""},
        {
            "layer_key": "crest",
            "option_key": option_review.DESIGN_KEY,
            "evidence": "",
            "issue": "",
        },
    ]
    replacements = [
        OptionReplacementV1(
            layer_key="background",
            option_key="sage",
            new_key="mint",
            label="Mint",
            prompt_intent="m",
        ),
        OptionReplacementV1(
            layer_key="crest",
            option_key=option_review.DESIGN_KEY,
            new_key="crest",
            label="Crest",
            prompt_intent="a new original emblem",
        ),
    ]
    patched = option_review.apply_replacements(plan, failed, replacements)
    assert patched.layers[0].default == "mint" and patched.layers[0].options[0].key == "mint"
    assert patched.layers[-1].prompt_intent == "a new original emblem"
    assert patched.layers[-1].label == "Crest"


def test_revise_payload_lists_flagged_layers_with_their_sibling_options():
    failed = [{"layer_key": "background", "option_key": "rose", "evidence": "e", "issue": "i"}]
    payload = option_review.revise_payload(draft(), failed, ["leopard print"])
    assert payload["flagged"] == failed and payload["example_patterns"] == ["leopard print"]
    assert [layer["layer_key"] for layer in payload["layers"]] == ["background"]
    assert len(payload["layers"][0]["options"]) == 4
