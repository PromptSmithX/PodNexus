"""Face template planning: transient Gemini errors retry; the mockup survey asks one photo at a time."""

from io import BytesIO
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy.orm import sessionmaker

from app.ai.base import AIProviderError, VisionRequest
from app.ai.providers.mock import MockStructuredProvider
from app.core.settings import Settings
from app.face_swap.templates import process_next_face_template
from app.models import FaceTemplate, MarketProduct, ProductImage, Source, utcnow
from app.schemas.enums import DataOrigin, ImageRole
from app.storage import LocalObjectStore, content_key

pytestmark = pytest.mark.database


def _png(color: tuple[int, int, int]) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (96, 96), color).save(buf, format="PNG")
    return buf.getvalue()


def _survey(single: bool) -> dict:
    return {
        "photos": [
            {
                "photo_number": 1,
                "usable": True,
                "single_product": single,
                "x": 100,
                "y": 100,
                "w": 700 if single else 300,
                "h": 700 if single else 300,
                "shape": "rectangle",
                "coverage": "outline",
                "technique": "printed",
                "color_hex": "#FFFFFF",
            }
        ]
    }


class FlakyVision(MockStructuredProvider):
    """Fails the first call with a transient error, records every request."""

    def __init__(self, fixtures, fail_first: bool) -> None:
        super().__init__(fixtures)
        self.fail_first = fail_first
        self.requests: list[VisionRequest] = []

    async def analyze(self, request: VisionRequest):  # type: ignore[override]
        self.requests.append(request)
        if self.fail_first:
            self.fail_first = False
            raise AIProviderError("unavailable", retryable=True)
        return await super().analyze(request)


def _seed(db_session, tmp_path):
    store = LocalObjectStore(tmp_path)
    src = Source(id=uuid4(), domain=f"res{uuid4().hex[:6]}.example.com")
    db_session.add(src)
    db_session.flush()
    prod = MarketProduct(
        id=uuid4(),
        source_id=src.id,
        canonical_url=f"https://{src.domain}/p",
        source_url=f"https://{src.domain}/p",
        title="Custom Acrylic",
        data_origin=DataOrigin.AUTHORIZED_LIVE,
    )
    db_session.add(prod)
    db_session.flush()
    images = []
    for position, (role, color) in enumerate(
        [(ImageRole.HERO, (200, 30, 30)), (ImageRole.LIFESTYLE, (30, 200, 30))], start=1
    ):
        data = _png(color)
        key = content_key(data)
        store.put(key, data)
        img = ProductImage(
            id=uuid4(),
            product_id=prod.id,
            source_url=f"https://{src.domain}/{position}.png",
            storage_key=key,
            image_role=role,
            position=position,
        )
        db_session.add(img)
        images.append(img)
    tpl = FaceTemplate(id=uuid4(), product_id=prod.id, status="planning")
    db_session.add(tpl)
    db_session.commit()
    return store, tpl, images


def _fixtures(survey_answers: list[dict]):
    answers = iter(survey_answers)
    return {
        "FaceTemplatePlanV1": lambda _k, _s: {
            "design_brief": "Original character on a rounded plaque.",
            "options": [],
            "text_fields": [{"field_key": "name", "label": "Name", "max_length": 12}],
        },
        "ProductMockupSurveyV1": lambda _k, _s: next(answers),
    }


@pytest.mark.asyncio
async def test_transient_gemini_error_requeues_planning(db_session, tmp_path) -> None:
    store, tpl, _images = _seed(db_session, tmp_path)
    sessions = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)
    settings = Settings(object_storage_path=str(tmp_path), ai_budget_unlimited=True)
    vision = FlakyVision(_fixtures([_survey(True)]), fail_first=True)

    assert await process_next_face_template(sessions, settings, store, "w1", vision=vision)
    db_session.expire_all()
    row = db_session.get(FaceTemplate, tpl.id)
    assert row.status == "planning"
    assert row.error is None
    assert row.lease_owner is None
    assert row.available_at > utcnow()

    row.available_at = utcnow()
    db_session.commit()
    assert await process_next_face_template(sessions, settings, store, "w1", vision=vision)
    db_session.expire_all()
    assert db_session.get(FaceTemplate, tpl.id).status == "drawing"


@pytest.mark.asyncio
async def test_non_retryable_error_fails_template(db_session, tmp_path) -> None:
    store, tpl, _images = _seed(db_session, tmp_path)
    sessions = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)
    settings = Settings(object_storage_path=str(tmp_path), ai_budget_unlimited=True)

    class Broken(FlakyVision):
        async def analyze(self, request):  # type: ignore[override]
            raise AIProviderError("invalid_request")

    assert await process_next_face_template(
        sessions, settings, store, "w1", vision=Broken({}, fail_first=False)
    )
    db_session.expire_all()
    row = db_session.get(FaceTemplate, tpl.id)
    assert row.status == "failed" and row.error["code"] == "invalid_request"


@pytest.mark.asyncio
async def test_survey_prefers_single_product_photo(db_session, tmp_path) -> None:
    store, tpl, images = _seed(db_session, tmp_path)
    sessions = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)
    settings = Settings(object_storage_path=str(tmp_path), ai_budget_unlimited=True)
    hero, single = _survey(False)["photos"][0], {**_survey(True)["photos"][0], "photo_number": 2}
    vision = FlakyVision(_fixtures([{"photos": [hero, single]}]), fail_first=False)

    assert await process_next_face_template(sessions, settings, store, "w1", vision=vision)
    db_session.expire_all()
    row = db_session.get(FaceTemplate, tpl.id)
    assert row.mockup_photo_id == images[1].id
    assert row.mockup_spec["single_product"] is True


@pytest.mark.asyncio
async def test_template_drawing_resends_not_accepted_once(db_session, tmp_path) -> None:
    from app.models import ImageGeneration

    store, tpl, _images = _seed(db_session, tmp_path)
    sessions = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)
    settings = Settings(object_storage_path=str(tmp_path), ai_budget_unlimited=True)
    vision = FlakyVision(_fixtures([_survey(True)]), fail_first=False)
    assert await process_next_face_template(sessions, settings, store, "w1", vision=vision)

    def fail_current() -> ImageGeneration:
        db_session.expire_all()
        row = db_session.get(FaceTemplate, tpl.id)
        gen = db_session.get(ImageGeneration, row.template_generation_id)
        gen.status = "failed"
        gen.error = {"code": "provider_error", "message": "x", "muse_code": "NOT_ACCEPTED"}
        row.available_at = utcnow()
        db_session.commit()
        return gen

    first = fail_current()
    assert await process_next_face_template(sessions, settings, store, "w1", vision=vision)
    db_session.expire_all()
    row = db_session.get(FaceTemplate, tpl.id)
    assert row.status == "drawing"
    assert row.template_generation_id != first.id
    copy = db_session.get(ImageGeneration, row.template_generation_id)
    assert copy.prompt == first.prompt and copy.mode == "text" and copy.status == "queued"

    fail_current()
    assert await process_next_face_template(sessions, settings, store, "w1", vision=vision)
    db_session.expire_all()
    assert db_session.get(FaceTemplate, tpl.id).status == "failed"
