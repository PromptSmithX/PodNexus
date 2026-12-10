from uuid import UUID

from app.schemas.extraction import Contract


class ArtworkErrorV1(Contract):
    code: str
    message: str
    action: str
    run_id: UUID | None = None
    task_id: UUID | None = None
    retryable: bool = False
