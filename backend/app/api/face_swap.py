"""API routes for one-line face swap personalization."""

import json
import re
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session

from app.api.auth import Admin, authenticate
from app.core.settings import Settings, get_settings
from app.db import get_session
from app.face_swap.worker import (
    create_face_swap_generation,
    create_separation_generation,
    sync_status,
)
from app.imagegen.provider import MAX_IMAGE, validate_image
from app.models import (
    FaceSwap,
    FaceTemplate,
    ImageGeneration,
    MarketProduct,
    ProductImage,
    utcnow,
)
from app.schemas.api import Page
from app.storage import LocalObjectStore, content_key

router = APIRouter(dependencies=[Depends(authenticate)])
DB = Annotated[Session, Depends(get_session)]
Config = Annotated[Settings, Depends(get_settings)]


class FaceTemplateCreate(BaseModel):
    product_id: UUID


class FaceTemplateItem(BaseModel):
    id: UUID
    product_id: UUID
    status: str
    options: list[dict[str, Any]] = []
    text_fields: list[dict[str, Any]] = []
    canvas: dict[str, int] | None = None
    mockup_status: str = "none"
    error: dict[str, str] | None = None
    created_at: datetime
    finished_at: datetime | None = None


class FaceSwapItem(BaseModel):
    id: UUID
    product_id: UUID
    product_image_id: UUID
    template_id: UUID | None = None
    status: str
    reference_ready: bool = False
    options: dict[str, str] | None = None
    name_text: str | None = None
    gemini_prompt: str | None = None
    target_note: str | None = None
    image_generation_id: UUID | None = None
    output_count: int = 0
    print_ready: bool = False
    mockup_ready: bool = False
    print_meta: dict[str, Any] | None = None
    error: dict[str, str] | None = None
    created_at: datetime
    finished_at: datetime | None = None


def _template_item(row: FaceTemplate) -> FaceTemplateItem:
    return FaceTemplateItem(
        id=row.id,
        product_id=row.product_id,
        status=row.status,
        options=row.options or [],
        text_fields=row.text_fields or [],
        canvas=row.canvas,
        mockup_status=row.mockup_status,
        error=row.error,
        created_at=row.created_at,
        finished_at=row.finished_at,
    )


def _to_item(
    session: Session, row: FaceSwap, *, store: LocalObjectStore | None = None
) -> FaceSwapItem:
    sync_status(session, row, store=store)
    output_count = 0
    if row.image_generation_id is not None:
        gen = session.get(ImageGeneration, row.image_generation_id)
        if gen is not None and gen.outputs:
            output_count = len(gen.outputs)
    return FaceSwapItem(
        id=row.id,
        product_id=row.product_id,
        product_image_id=row.product_image_id,
        template_id=row.template_id,
        status=row.status,
        reference_ready=row.reference_key is not None,
        options=row.options,
        name_text=row.name_text,
        gemini_prompt=row.gemini_prompt,
        target_note=row.target_note,
        image_generation_id=row.image_generation_id,
        output_count=output_count,
        print_ready=row.print_key is not None,
        mockup_ready=row.mockup_key is not None,
        print_meta=row.print_meta,
        error=row.error,
        created_at=row.created_at,
        finished_at=row.finished_at,
    )


def _load(session: Session, face_swap_id: UUID) -> FaceSwap:
    row = session.get(FaceSwap, face_swap_id)
    if row is None:
        raise HTTPException(404, "Không tìm thấy lượt ghép mặt.")
    return row


@router.post("/face-templates", response_model=FaceTemplateItem, status_code=202)
def create_or_redraw_face_template(
    session: DB, _admin: Admin, body: FaceTemplateCreate
) -> FaceTemplateItem:
    product = session.get(MarketProduct, body.product_id)
    if product is None:
        raise HTTPException(404, "Không tìm thấy sản phẩm.")
    row = session.scalar(select(FaceTemplate).where(FaceTemplate.product_id == body.product_id))
    now = utcnow()
    if row is None:
        row = FaceTemplate(id=uuid4(), product_id=body.product_id, status="planning")
        session.add(row)
    else:
        row.status = "planning"
        row.attempt = 0
        row.error = None
        row.finished_at = None
        row.lease_owner = None
        row.lease_until = None
        row.available_at = now
    session.commit()
    return _template_item(row)


@router.get("/face-templates/{product_id}", response_model=FaceTemplateItem)
def get_face_template(session: DB, product_id: UUID) -> FaceTemplateItem:
    row = session.scalar(select(FaceTemplate).where(FaceTemplate.product_id == product_id))
    if row is None:
        raise HTTPException(404, "Chưa có mẫu thiết kế cho sản phẩm này.")
    return _template_item(row)


@router.get("/face-templates/{template_id}/template")
def get_face_template_image(session: DB, settings: Config, template_id: UUID) -> Response:
    row = session.get(FaceTemplate, template_id)
    if row is None or not row.template_key:
        raise HTTPException(404, "Không tìm thấy ảnh mẫu.")
    data = LocalObjectStore(settings.object_storage_path).get(row.template_key)
    return Response(
        content=data,
        media_type="image/png",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.get("/face-templates/{template_id}/mockup-base")
def get_face_template_mockup_base(session: DB, settings: Config, template_id: UUID) -> Response:
    row = session.get(FaceTemplate, template_id)
    if row is None or not row.mockup_files or not row.mockup_files.get("base_key"):
        raise HTTPException(404, "Không tìm thấy ảnh mockup gốc.")
    data = LocalObjectStore(settings.object_storage_path).get(row.mockup_files["base_key"])
    media_type = validate_image(data)
    return Response(
        content=data,
        media_type=media_type,
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.post("/face-swaps", response_model=FaceSwapItem, status_code=202)
async def create_face_swap(
    session: DB,
    settings: Config,
    _admin: Admin,
    face: Annotated[UploadFile, File()],
    product_image_id: Annotated[UUID | None, Form()] = None,
    product_id: Annotated[UUID | None, Form()] = None,
    options: Annotated[str | None, Form()] = None,
    name_text: Annotated[str | None, Form()] = None,
) -> FaceSwapItem:
    parsed_options: dict[str, str] | None = None
    if options:
        try:
            raw_opts = json.loads(options)
            if not isinstance(raw_opts, dict):
                raise ValueError("options must be an object")
            parsed_options = {str(k): str(v) for k, v in raw_opts.items()}
        except ValueError:
            raise HTTPException(422, "Tùy chọn không hợp lệ.") from None

    clean_name = name_text.strip() if name_text else None
    template_id: UUID | None = None
    resolved_product_id: UUID
    resolved_image_id: UUID
    reference_key: str | None = None

    if product_image_id is not None:
        product_img = session.get(ProductImage, product_image_id)
        if product_img is None:
            raise HTTPException(404, "Không tìm thấy ảnh sản phẩm.")
        if not product_img.storage_key and (
            not product_img.source_url or not product_img.source_url.startswith("https://")
        ):
            raise HTTPException(422, "Ảnh sản phẩm không hợp lệ.")
        resolved_product_id = product_img.product_id
        resolved_image_id = product_img.id
        reference_key = product_img.storage_key
    elif product_id is not None:
        tpl = session.scalar(select(FaceTemplate).where(FaceTemplate.product_id == product_id))
        if tpl is None or tpl.status != "ready" or not tpl.template_key:
            raise HTTPException(409, "Mẫu thiết kế chưa sẵn sàng.")
        if parsed_options:
            allowed = {
                opt["field_key"]: {c["key"] for c in opt.get("choices") or []}
                for opt in (tpl.options or [])
            }
            for k, v in parsed_options.items():
                if k not in allowed or v not in allowed[k]:
                    raise HTTPException(422, f"Tùy chọn không hợp lệ: {k}.")
        if clean_name and tpl.text_fields:
            max_len = max(int(tf.get("max_length") or 30) for tf in tpl.text_fields)
            if len(clean_name) > max_len:
                raise HTTPException(422, f"Tên vượt quá {max_len} ký tự.")
        template_id = tpl.id
        resolved_product_id = product_id
        reference_key = tpl.template_key
        fallback_img = (
            session.get(ProductImage, tpl.mockup_photo_id)
            if tpl.mockup_photo_id
            else session.scalars(
                select(ProductImage).where(ProductImage.product_id == product_id).limit(1)
            ).first()
        )
        if fallback_img is None:
            raise HTTPException(404, "Không tìm thấy ảnh sản phẩm.")
        resolved_image_id = fallback_img.id
    else:
        raise HTTPException(422, "Cần product_id hoặc product_image_id.")

    data = await face.read(MAX_IMAGE + 1)
    try:
        face_mime = validate_image(data, face.content_type)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None

    face_key = content_key(data)
    LocalObjectStore(settings.object_storage_path).put(face_key, data)

    row = FaceSwap(
        id=uuid4(),
        product_id=resolved_product_id,
        product_image_id=resolved_image_id,
        template_id=template_id,
        reference_key=reference_key,
        face_key=face_key,
        face_mime=face_mime,
        options=parsed_options,
        name_text=clean_name,
        status="prompting",
    )
    session.add(row)
    session.commit()
    return _to_item(session, row)


@router.get("/face-swaps", response_model=Page[FaceSwapItem])
def list_face_swaps(
    session: DB,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[FaceSwapItem]:
    query = select(FaceSwap)
    if cursor:
        try:
            boundary = _load(session, UUID(cursor))
        except ValueError:
            raise HTTPException(422, "Con trỏ không hợp lệ.") from None
        query = query.where(
            tuple_(FaceSwap.created_at, FaceSwap.id) < (boundary.created_at, boundary.id)
        )
    rows = list(
        session.scalars(
            query.order_by(FaceSwap.created_at.desc(), FaceSwap.id.desc()).limit(limit + 1)
        )
    )
    items = [_to_item(session, r) for r in rows[:limit]]
    session.commit()
    next_cursor = str(rows[limit - 1].id) if len(rows) > limit else None
    return Page(items=items, next_cursor=next_cursor, has_more=len(rows) > limit, limit=limit)


@router.get("/face-swaps/{face_swap_id}", response_model=FaceSwapItem)
def get_face_swap(session: DB, face_swap_id: UUID) -> FaceSwapItem:
    row = _load(session, face_swap_id)
    item = _to_item(session, row)
    session.commit()
    return item


@router.post("/face-swaps/{face_swap_id}/retry", response_model=FaceSwapItem)
def retry_face_swap(session: DB, _admin: Admin, face_swap_id: UUID) -> FaceSwapItem:
    row = session.scalar(select(FaceSwap).where(FaceSwap.id == face_swap_id).with_for_update())
    if row is None:
        raise HTTPException(404, "Không tìm thấy lượt ghép mặt.")
    sync_status(session, row)
    if row.status != "failed":
        raise HTTPException(409, "Chỉ có thể thử lại lượt ghép mặt đã lỗi.")
    row.error = None
    row.finished_at = None
    if row.separation_generation_id is not None and row.image_generation_id is not None:
        gen = session.get(ImageGeneration, row.image_generation_id)
        if gen is not None and gen.status == "succeeded" and gen.outputs:
            create_separation_generation(session, row, gen.outputs[0]["key"])
            session.commit()
            return _to_item(session, row)
    if row.gemini_prompt and row.reference_key:
        create_face_swap_generation(session, row)
    else:
        row.status = "prompting"
        row.attempt = 0
        row.lease_owner = None
        row.lease_until = None
        row.available_at = utcnow()
    session.commit()
    return _to_item(session, row)


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "design"


@router.get("/face-swaps/{face_swap_id}/print")
def get_face_swap_print(session: DB, settings: Config, face_swap_id: UUID) -> Response:
    row = _load(session, face_swap_id)
    if not row.print_key:
        raise HTTPException(404, "Chưa có tệp in.")
    product = session.get(MarketProduct, row.product_id)
    slug = _slug((product.title if product and product.title else None) or "product")
    name = _slug(row.name_text or "custom")
    data = LocalObjectStore(settings.object_storage_path).get(row.print_key)
    return Response(
        content=data,
        media_type="image/png",
        headers={
            "Content-Disposition": f'attachment; filename="{slug}-{name}-print.png"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/face-swaps/{face_swap_id}/white")
def get_face_swap_white(session: DB, settings: Config, face_swap_id: UUID) -> Response:
    row = _load(session, face_swap_id)
    if not row.white_key:
        raise HTTPException(404, "Chưa có lớp mực trắng.")
    data = LocalObjectStore(settings.object_storage_path).get(row.white_key)
    return Response(
        content=data,
        media_type="image/png",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.get("/face-swaps/{face_swap_id}/mockup")
def get_face_swap_mockup(session: DB, settings: Config, face_swap_id: UUID) -> Response:
    row = _load(session, face_swap_id)
    if not row.mockup_key:
        raise HTTPException(404, "Chưa có ảnh mockup.")
    data = LocalObjectStore(settings.object_storage_path).get(row.mockup_key)
    return Response(
        content=data,
        media_type="image/png",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.get("/face-swaps/{face_swap_id}/face")
def get_face_swap_face(session: DB, settings: Config, face_swap_id: UUID) -> Response:
    row = _load(session, face_swap_id)
    try:
        data = LocalObjectStore(settings.object_storage_path).get(row.face_key)
    except FileNotFoundError:
        raise HTTPException(404, "Không tìm thấy tệp ảnh.") from None
    return Response(
        content=data,
        media_type=row.face_mime,
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.get("/face-swaps/product-images/{image_id}/content")
def get_product_image_content(session: DB, settings: Config, image_id: UUID) -> Response:
    product_img = session.get(ProductImage, image_id)
    if product_img is None:
        raise HTTPException(404, "Không tìm thấy ảnh sản phẩm.")
    if not product_img.storage_key:
        raise HTTPException(422, "Ảnh sản phẩm chưa được tải về.")
    try:
        data = LocalObjectStore(settings.object_storage_path).get(product_img.storage_key)
    except FileNotFoundError:
        raise HTTPException(404, "Không tìm thấy tệp ảnh.") from None
    try:
        media_type = validate_image(data)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return Response(
        content=data,
        media_type=media_type,
        headers={"X-Content-Type-Options": "nosniff"},
    )
