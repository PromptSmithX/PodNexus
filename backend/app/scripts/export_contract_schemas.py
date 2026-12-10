"""Run with python -m app.scripts.export_contract_schemas from backend/."""

import json
from pathlib import Path

from app.artwork.contracts import (
    ArtworkPlanV1,
    LayerPlanDraftV1,
    LayraManifestV0,
    PromptSetDraftV1,
    QAReportV1,
    TaskGraphV1,
)

SCHEMAS = (
    ArtworkPlanV1,
    TaskGraphV1,
    QAReportV1,
    LayraManifestV0,
    LayerPlanDraftV1,
    PromptSetDraftV1,
)
SCHEMA_DIR = Path(__file__).resolve().parents[3] / "docs" / "contracts" / "schemas"


def schema_text(
    model: type[ArtworkPlanV1]
    | type[TaskGraphV1]
    | type[QAReportV1]
    | type[LayraManifestV0]
    | type[LayerPlanDraftV1]
    | type[PromptSetDraftV1],
) -> str:
    return (
        json.dumps(model.model_json_schema(), indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    )


def main() -> None:
    SCHEMA_DIR.mkdir(parents=True, exist_ok=True)
    for model in SCHEMAS:
        (SCHEMA_DIR / f"{model.__name__}.json").write_text(schema_text(model), encoding="utf-8")


if __name__ == "__main__":
    main()
