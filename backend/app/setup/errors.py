from uuid import UUID

from app.schemas.errors import ArtworkErrorV1


class SetupError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        action: str,
        *,
        status: int = 409,
        run_id: UUID | None = None,
        retryable: bool = True,
    ) -> None:
        self.status = status
        self.error = ArtworkErrorV1(
            code=code,
            message=message,
            action=action,
            run_id=run_id,
            task_id=None,
            retryable=retryable,
        )
        super().__init__(message)
