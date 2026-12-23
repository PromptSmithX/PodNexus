"""Content-addressed artwork assets and API projections."""

import hashlib
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.artwork import processors
from app.artwork.contracts import TaskSpecV1
from app.models import ArtworkAsset, ArtworkTask
from app.schemas.artwork_api import ArtworkAssetViewV1, ArtworkTaskViewV1
from app.storage import ObjectStore, content_key


def save_asset(
    session: Session,
    store: ObjectStore,
    task: ArtworkTask,
    data: bytes,
    *,
    parents: list[ArtworkAsset],
    provenance: dict[str, Any],
    rights: dict[str, Any],
    mime: str = "image/png",
    role: str | None = None,
) -> ArtworkAsset:
    meta = processors.inspect_image(data) if mime.startswith("image/") else {}
    key = content_key(data)
    store.put(key, data)
    row = ArtworkAsset(
        plan_id=task.plan_id,
        task_id=task.id,
        layer_id=task.layer_id,
        option_key=task.option_key,
        role=role or TaskSpecV1.model_validate(task.spec).output_role,
        storage_key=key,
        sha256=hashlib.sha256(data).hexdigest(),
        mime=mime,
        width=meta.get("width"),
        height=meta.get("height"),
        mode=meta.get("mode"),
        has_alpha=meta.get("has_alpha", False),
        parent_asset_ids=[str(p.id) for p in parents],
        provenance=provenance,
        rights=rights,
        stale=False,
    )
    session.add(row)
    session.flush()
    return row


def task_view(session: Session, task: ArtworkTask) -> ArtworkTaskViewV1:
    return ArtworkTaskViewV1.model_validate(
        {
            "task_key": task.task_key,
            "operation": task.operation,
            "provider": task.provider,
            "layer_id": task.layer_id,
            "option_key": task.option_key,
            "state": task.state,
            "depends_on": task.depends_on,
            "attempt": task.attempt,
            "blocked_reason": task.blocked_reason,
            "prompt": task.spec.get("prompt"),
            "asset_ids": list(
                session.scalars(
                    select(ArtworkAsset.id).where(
                        ArtworkAsset.task_id == task.id, ArtworkAsset.stale.is_(False)
                    )
                )
            ),
            "image_generation_id": task.image_generation_id,
        }
    )


def asset_view(row: ArtworkAsset) -> ArtworkAssetViewV1:
    return ArtworkAssetViewV1.model_validate(
        {
            "id": row.id,
            "layer_id": row.layer_id,
            "option_key": row.option_key,
            "role": row.role,
            "mime": row.mime,
            "width": row.width,
            "height": row.height,
            "has_alpha": row.has_alpha,
            "sha256": row.sha256,
            "stale": row.stale,
            "provenance": row.provenance,
            "download_url": f"/api/v1/artwork-assets/{row.id}/content",
        }
    )
