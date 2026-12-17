from types import SimpleNamespace

from app.artwork import prompt_review
from app.artwork.contracts import (
    GenerationPromptV1,
    PromptReviewV1,
    PromptSetDraftV1,
    TaskPromptDraftV1,
    TaskReviewV1,
    TaskSpecV1,
)

KEYS = ["base-character-master", "hair-master"]


def drafts(base="base text"):
    return PromptSetDraftV1(
        prompts=[
            TaskPromptDraftV1(task_key=KEYS[0], prompt=base),
            TaskPromptDraftV1(task_key=KEYS[1], prompt="hair text"),
        ]
    )


def fake_graph(plan, prompts, ids):
    tasks = []
    for draft in prompts.prompts:
        params = {"base_notes": ["plain"]} if draft.task_key == KEYS[0] else {}
        tasks.append(
            TaskSpecV1(
                task_key=draft.task_key,
                operation="generate",
                provider="muse",
                params=params,
                output_role="master",
                budget_units=1,
                prompt=GenerationPromptV1(
                    prompt="compiled " + draft.prompt,
                    prompt_version="v",
                    art_direction_hash="0" * 64,
                ),
            )
        )
    return SimpleNamespace(tasks=tasks)


def reviewer(script):
    payloads = []

    async def review(payload):
        payloads.append(payload)
        flagged = script.pop(0)
        return PromptReviewV1(
            example_patterns=["red-white stripes", "palm trees"],
            reviews=[
                {
                    "task_key": key,
                    "ok": True,  # a lying verdict must be ignored
                    "checks": [
                        {
                            "criterion": name,
                            "passed": not (key in flagged and name == "artwork_only_no_scene"),
                            "evidence": "none" if key in flagged else "n/a: test",
                        }
                        for name in prompt_review.CRITERIA
                    ],
                    "issues": flagged.get(key, []),
                }
                for key in payload["task_keys"]
            ],
        )

    return review, payloads


async def run(monkeypatch, script, rounds=2):
    monkeypatch.setattr(prompt_review, "compile_task_graph", fake_graph)
    review, payloads = reviewer(script)
    calls = []

    async def regenerate(flagged, previous, patterns):
        calls.append((flagged, previous, patterns))
        return PromptSetDraftV1(
            prompts=[TaskPromptDraftV1(task_key=key, prompt="fixed " + key) for key in flagged]
        )

    outcome = await prompt_review.review_prompt_set(
        plan=None,
        prompts=drafts(),
        keys=KEYS,
        source_image_ids=[],
        rounds=rounds,
        review=review,
        regenerate=regenerate,
    )
    return outcome, calls, payloads


async def test_flagged_prompt_is_repaired_merged_and_rereviewed(monkeypatch):
    issues = {KEYS[0]: ["Remove the beach background."]}
    outcome, calls, payloads = await run(monkeypatch, [issues, {}])
    ((flagged, previous, patterns),) = calls
    assert previous == {KEYS[0]: {"prompt": "base text", "negative_constraints": []}}
    assert patterns == ["red-white stripes", "palm trees"]
    assert flagged[KEYS[0]][0].startswith("Criterion artwork_only_no_scene failed; evidence:")
    assert flagged[KEYS[0]][1:] == issues[KEYS[0]]
    texts = {p.task_key: p.prompt for p in outcome.prompts.prompts}
    assert texts == {KEYS[0]: "fixed " + KEYS[0], KEYS[1]: "hair text"}
    assert payloads[1]["tasks"][0]["compiled_prompt"] == "compiled fixed " + KEYS[0]
    assert (
        "neutral" in payloads[0]["tasks"][0]["role"]
        or "base master" in (payloads[0]["tasks"][0]["role"])
    )
    assert outcome.unresolved == {} and outcome.flagged == flagged and outcome.rounds == 2


async def test_unresolved_after_max_rounds_is_reported_not_blocking(monkeypatch):
    issues = {KEYS[1]: ["Too vague."]}
    outcome, calls, _ = await run(monkeypatch, [issues, issues, issues])
    assert len(calls) == 2
    assert set(outcome.unresolved) == set(issues)
    assert outcome.diagnostics()["notes"] == [f"prompt_review_unresolved:{KEYS[1]}"]
    assert {p.task_key for p in outcome.prompts.prompts} == set(KEYS)


async def test_zero_rounds_skips_review(monkeypatch):
    outcome, calls, payloads = await run(monkeypatch, [], rounds=0)
    assert not calls and not payloads and outcome.rounds == 0


def test_ok_is_derived_from_checks_not_stated():
    lying = TaskReviewV1(
        task_key=KEYS[0],
        ok=True,
        checks=[{"criterion": "concrete", "passed": False, "evidence": "none"}],
    )
    assert lying.ok is False
    assert TaskReviewV1(task_key=KEYS[0], ok=True).ok is False
    passing = TaskReviewV1(
        task_key=KEYS[0], checks=[{"criterion": "concrete", "passed": True, "evidence": "x"}]
    )
    assert passing.ok is True


def _plan(label="Zebra Stripes"):
    option = SimpleNamespace(label=label)
    return SimpleNamespace(
        layers=[
            SimpleNamespace(
                role="part_top", label="Top", options=[option, SimpleNamespace(label="None")]
            )
        ]
    )


def test_base_contradictions_flags_option_name_whole_word():
    bad = TaskPromptDraftV1(task_key=KEYS[0], prompt="A figure in a zebra stripes top.")
    (found,) = prompt_review.base_contradictions(_plan(), bad)
    assert found.startswith("Criterion no_contradiction failed; evidence:")
    assert "Zebra Stripes" in found
    ok = TaskPromptDraftV1(task_key=KEYS[0], prompt="A figure in a plain flat grey top, none.")
    assert prompt_review.base_contradictions(_plan(), ok) == []
    assert prompt_review.base_contradictions(None, bad) == []


async def test_base_contradiction_is_sent_to_repair(monkeypatch):
    monkeypatch.setattr(prompt_review, "compile_task_graph", fake_graph)
    review, _ = reviewer([{}, {}])
    calls = []

    async def regenerate(flagged, previous, patterns):
        calls.append(flagged)
        return PromptSetDraftV1(
            prompts=[TaskPromptDraftV1(task_key=key, prompt="plain top") for key in flagged]
        )

    outcome = await prompt_review.review_prompt_set(
        plan=_plan(),
        prompts=drafts(base="wearing zebra stripes"),
        keys=KEYS,
        source_image_ids=[],
        rounds=2,
        review=review,
        regenerate=regenerate,
    )
    assert list(calls[0]) == [KEYS[0]]
    assert "no_contradiction" in calls[0][KEYS[0]][0]
    assert outcome.unresolved == {}
