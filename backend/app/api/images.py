from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import Admin, authenticate
from app.core.settings import Settings, get_settings
from app.db import get_session
from app.imagegen.provider import MAX_IMAGE, ProviderError, get_provider, validate_image
from app.models import ImageGeneration
from app.schemas.api import Page
from app.schemas.imagegen import GenerationItem, MuseStatus, RetryGeneration
from app.storage import LocalObjectStore, content_key

router = APIRouter(dependencies=[Depends(authenticate)])
DB = Annotated[Session, Depends(get_session)]
Config = Annotated[Settings, Depends(get_settings)]


async def muse_action(settings: Settings, action: str) -> MuseStatus:
    try:
        return MuseStatus.model_validate(await get_provider(settings).action(action))
    except (ProviderError, ValueError):
        return MuseStatus(
            muse4ai="failed",
            connection="error",
            message="Không kết nối được dịch vụ Muse trên máy chủ.",
        )


@router.get("/muse/status", response_model=MuseStatus)
async def muse_status(settings: Config) -> MuseStatus:
    return await muse_action(settings, "status")


@router.post("/muse/login", response_model=MuseStatus)
async def muse_login(settings: Config, _admin: Admin) -> MuseStatus:
    return await muse_action(settings, "login")


@router.post("/muse/signout", response_model=MuseStatus)
async def muse_signout(settings: Config, _admin: Admin) -> MuseStatus:
    return await muse_action(settings, "signout")


@router.post("/muse/use-bundled", response_model=MuseStatus)
async def muse_use_bundled(settings: Config, _admin: Admin) -> MuseStatus:
    return await muse_action(settings, "use-bundled")


def load(session: Session, generation_id: UUID) -> ImageGeneration:
    item = session.get(ImageGeneration, generation_id)
    if item is None:
        raise HTTPException(404, "Không tìm thấy lượt tạo ảnh.")
    return item


@router.post("/image-generations", response_model=GenerationItem, status_code=202)
async def create_generation(
    session: DB,
    settings: Config,
    _admin: Admin,
    prompt: Annotated[str, Form(min_length=1, max_length=4000)],
    repeat: Annotated[int, Form(ge=1, le=4)] = 1,
    reference: Annotated[UploadFile | None, File()] = None,
) -> GenerationItem:
    prompt = prompt.strip()
    if not prompt:
        raise HTTPException(422, "Hãy nhập mô tả ảnh.")
    key = mime = None
    if reference:
        data = await reference.read(MAX_IMAGE + 1)
        try:
            mime = validate_image(data, reference.content_type)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        key = content_key(data)
        LocalObjectStore(settings.object_storage_path).put(key, data)
    generation_id = uuid4()
    item = ImageGeneration(
        id=generation_id,
        prompt=prompt,
        repeat=repeat,
        mode="reference" if key else "text",
        reference_key=key,
        reference_mime=mime,
        idempotency_key=str(generation_id),
    )
    session.add(item)
    session.commit()
    return GenerationItem.model_validate(item)


@router.get("/image-generations", response_model=Page[GenerationItem])
def list_generations(
    session: DB, limit: Annotated[int, Query(ge=1, le=100)] = 25, cursor: str | None = None
) -> Page[GenerationItem]:
    query = select(ImageGeneration)
    if cursor:
        try:
            boundary = load(session, UUID(cursor))
        except ValueError:
            raise HTTPException(422, "Con trỏ không hợp lệ.") from None
        from sqlalchemy import tuple_

        query = query.where(
            tuple_(ImageGeneration.created_at, ImageGeneration.id)
            < (boundary.created_at, boundary.id)
        )
    items = list(
        session.scalars(
            query.order_by(ImageGeneration.created_at.desc(), ImageGeneration.id.desc()).limit(
                limit + 1
            )
        )
    )
    return Page(
        items=[GenerationItem.model_validate(i) for i in items[:limit]],
        limit=limit,
        has_more=len(items) > limit,
        next_cursor=str(items[limit - 1].id) if len(items) > limit else None,
    )


@router.get("/image-generations/{generation_id}", response_model=GenerationItem)
def generation(session: DB, generation_id: UUID) -> GenerationItem:
    return GenerationItem.model_validate(load(session, generation_id))


@router.get(
    "/image-generations/{generation_id}/outputs/{n}",
    responses={200: {"content": {"image/png": {}, "image/jpeg": {}, "image/webp": {}}}},
)
def output(session: DB, settings: Config, generation_id: UUID, n: int) -> Response:
    item = load(session, generation_id)
    if n < 0 or n >= len(item.outputs):
        raise HTTPException(404, "Không tìm thấy ảnh.")
    image = item.outputs[n]
    try:
        data = LocalObjectStore(settings.object_storage_path).get(image["key"])
    except FileNotFoundError:
        raise HTTPException(404, "Ảnh không còn trong kho lưu trữ.") from None
    extension = {"image/jpeg": "jpg", "image/webp": "webp"}.get(image["mime"], "png")
    return Response(
        data,
        media_type=image["mime"],
        headers={
            "Content-Disposition": f'inline; filename="image-{n}.{extension}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post(
    "/image-generations/{generation_id}/retry", response_model=GenerationItem, status_code=202
)
def retry_generation(
    session: DB, generation_id: UUID, body: RetryGeneration, _admin: Admin
) -> GenerationItem:
    old = load(session, generation_id)
    if old.status != "failed" and not (old.status == "ambiguous" and body.confirm_ambiguous):
        raise HTTPException(
            409, "Chỉ thử lại lượt lỗi; lượt chưa rõ kết quả cần xác nhận nguy cơ tạo trùng."
        )
    new_id = uuid4()
    item = ImageGeneration(
        id=new_id,
        prompt=old.prompt,
        mode=old.mode,
        repeat=old.repeat,
        reference_key=old.reference_key,
        reference_mime=old.reference_mime,
        idempotency_key=str(new_id),
    )
    session.add(item)
    session.commit()
    return GenerationItem.model_validate(item)
