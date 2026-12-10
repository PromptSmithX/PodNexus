import pytest
from pydantic import ValidationError

from app.schemas.workflow import DevelopmentRunCreate, RunCountersV2


def test_legacy_payload_keeps_defaults():
    payload = dict(
        mode="fixture",
        market_source_ids=[],
        supplier_ids=[],
        market="US",
        target_ideas=1,
        max_candidates=1,
        max_images=0,
        max_cost_usd="0",
        snapshot_cutoff=None,
    )
    run = DevelopmentRunCreate.model_validate(payload)
    assert run.profile == run.pipeline == "legacy"
    assert run.market_mode == "existing"
    assert run.max_muse_submissions == run.max_artwork_ideas == 0
    for field in [
        "plans_created",
        "tasks_succeeded",
        "tasks_failed",
        "tasks_blocked",
        "muse_submissions",
        "assets_created",
        "qa_passed",
        "packages_validated",
    ]:
        assert getattr(RunCountersV2(), field) == 0
    DevelopmentRunCreate.model_validate(
        payload
        | dict(
            profile="offline",
            pipeline="layer_first",
            max_muse_submissions=400,
            max_artwork_ideas=100,
        )
    )
    for changes in [
        dict(max_muse_submissions=401),
        dict(max_muse_submissions=-1),
        dict(max_artwork_ideas=101),
    ]:
        with pytest.raises(ValidationError):
            DevelopmentRunCreate.model_validate(payload | changes)
