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
