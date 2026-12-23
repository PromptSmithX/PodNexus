"""Unit tests for face_swap prompting and worker error handling."""

from io import BytesIO
from uuid import uuid4

import pytest
from PIL import Image
from pydantic import ValidationError
from sqlalchemy import select

from app.ai.base import AIProviderError
from app.ai.providers.mock import MockStructuredProvider
from app.core.settings import Settings
from app.face_swap.prompting import FaceSwapPromptV1, build_request, write_prompt
from app.face_swap.worker import process_next_face_swap
from app.models import (
    AIBudgetReservation,
    AIUsageEvent,
    FaceSwap,
    MarketProduct,
    ProductImage,
    Source,
)
from app.schemas.enums import DataOrigin
from app.storage import LocalObjectStore


def test_build_request_orders_reference_then_face_with_mimes() -> None:
    req = build_request(b"ref-bytes", "image/jpeg", b"face-bytes", "image/png")
    assert len(req.images) == 2
    assert req.images[0].data == b"ref-bytes"
    assert req.images[0].mime == "image/jpeg"
    assert req.images[1].data == b"face-bytes"
    assert req.images[1].mime == "image/png"
    assert req.response_json_schema == FaceSwapPromptV1.model_json_schema()
    assert req.max_output_tokens == 400


def test_schema_limits() -> None:
    with pytest.raises(ValidationError):
        FaceSwapPromptV1(prompt="")
    with pytest.raises(ValidationError):
        FaceSwapPromptV1(prompt="x" * 401)
    with pytest.raises(ValidationError):
        FaceSwapPromptV1(prompt="ok", target_note="n" * 201)
    ok = FaceSwapPromptV1(prompt="Put face 2 on character 1.", target_note="girl in red")
    assert ok.prompt == "Put face 2 on character 1."


@pytest.mark.asyncio
async def test_write_prompt_collapses_newlines_and_whitespace(db_session, tmp_path) -> None:
    from sqlalchemy.orm import sessionmaker

    sessions = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)
    settings = Settings(object_storage_path=str(tmp_path), ai_budget_unlimited=True)
    vision = MockStructuredProvider(
        fixtures={
            "FaceSwapPromptV1": lambda _k, _s: {
                "prompt": "  Put the face\n  from image 2\tonto  the main character.  ",
                "target_note": "  girl\n in red  ",
            }
        }
    )
    res = await write_prompt(
        sessions,
        settings,
        uuid4(),
        vision,
        b"ref",
        b"face",
        reference_mime="image/png",
        face_mime="image/jpeg",
    )
    assert "\n" not in res.prompt
    assert res.prompt == "Put the face from image 2 onto the main character."
    assert res.target_note == "girl in red"


@pytest.mark.asyncio
async def test_ai_not_ready_fails_row_with_clear_code(db_session, tmp_path) -> None:
    from sqlalchemy.orm import sessionmaker

    sessions = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)
    store = LocalObjectStore(tmp_path)
    store.put("ref-k", b"ref")
    store.put("face-k", b"face")

    src = Source(id=uuid4(), domain="example.com")
    db_session.add(src)
    db_session.flush()
    prod = MarketProduct(
        id=uuid4(),
        source_id=src.id,
        canonical_url="https://example.com/p1",
        source_url="https://example.com/p1",
        title="Shirt",
        data_origin=DataOrigin.FIXTURE,
    )
    db_session.add(prod)
    db_session.flush()
    pimg = ProductImage(
        id=uuid4(),
        product_id=prod.id,
        source_url="https://example.com/p1.png",
        storage_key="ref-k",
        mime_type="image/png",
    )
    db_session.add(pimg)
    db_session.flush()
    fs = FaceSwap(
        id=uuid4(),
        product_id=prod.id,
        product_image_id=pimg.id,
        reference_key="ref-k",
        face_key="face-k",
        face_mime="image/png",
        status="prompting",
    )
    db_session.add(fs)
    db_session.commit()

    settings = Settings(object_storage_path=str(tmp_path), gemini_api_key="")
    worked = await process_next_face_swap(sessions, settings, store, "test-worker")
    assert worked is True

    db_session.expire_all()
    updated = db_session.get(FaceSwap, fs.id)
    assert updated is not None
    assert updated.status == "failed"
    assert updated.error is not None
    assert updated.error["code"] == "disabled"


def _img_bytes(fmt: str) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (8, 8), (10, 20, 30)).save(buf, format=fmt)
    return buf.getvalue()


@pytest.mark.asyncio
async def test_invalid_answer_reconciles_and_repairs_once(db_session, tmp_path) -> None:
    from sqlalchemy.orm import sessionmaker

    from app.schemas.ai import ProviderUsage, StructuredResult

    sessions = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)
    settings = Settings(object_storage_path=str(tmp_path), ai_budget_unlimited=True)
    calls: list[list[str]] = []

    class _RepairVision:
        async def analyze(self, request):
            calls.append(request.untrusted_data_blocks)
            if len(calls) == 1:
                return StructuredResult(
                    parsed_json={},
                    raw_text="not-json",
                    usage=ProviderUsage(input_tokens=10, output_tokens=5),
                    provider="mock",
                    model="mock-1",
                    latency_ms=1,
                    finish_reason="stop",
                )
            return StructuredResult(
                parsed_json={"prompt": "Repaired prompt", "target_note": "person"},
                raw_text='{"prompt": "Repaired prompt", "target_note": "person"}',
                usage=ProviderUsage(input_tokens=12, output_tokens=6),
                provider="mock",
                model="mock-1",
                latency_ms=1,
                finish_reason="stop",
            )

    fs_id = uuid4()
    res = await write_prompt(
        sessions,
        settings,
        fs_id,
        _RepairVision(),  # type: ignore[arg-type]
        _img_bytes("PNG"),
        _img_bytes("JPEG"),
        reference_mime="image/png",
        face_mime="image/jpeg",
    )
    assert res.prompt == "Repaired prompt"
    assert len(calls) == 2

    reservations = list(db_session.scalars(select(AIBudgetReservation)))
    assert len(reservations) == 2
    assert all(r.status != "reserved" for r in reservations), [r.status for r in reservations]

    ops = sorted(
        e.operation
        for e in db_session.scalars(select(AIUsageEvent).where(AIUsageEvent.entity_id == fs_id))
    )
    assert ops == ["face_swap_prompt", "face_swap_prompt_repair"]


@pytest.mark.asyncio
async def test_invalid_answer_still_reconciles_on_final_failure(db_session, tmp_path) -> None:
    from sqlalchemy.orm import sessionmaker

    from app.schemas.ai import ProviderUsage, StructuredResult

    sessions = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)
    settings = Settings(object_storage_path=str(tmp_path), ai_budget_unlimited=True)

    class _BadVision:
        async def analyze(self, request):
            return StructuredResult(
                parsed_json={},
                raw_text="still-not-json",
                usage=ProviderUsage(input_tokens=5, output_tokens=2),
                provider="mock",
                model="mock-1",
                latency_ms=1,
                finish_reason="stop",
            )

    fs_id = uuid4()
    with pytest.raises(AIProviderError) as exc_info:
        await write_prompt(
            sessions,
            settings,
            fs_id,
            _BadVision(),  # type: ignore[arg-type]
            _img_bytes("PNG"),
            _img_bytes("PNG"),
        )
    assert exc_info.value.code == "invalid_output"
    reservations = list(db_session.scalars(select(AIBudgetReservation)))
    assert len(reservations) == 2
    assert all(r.status != "reserved" for r in reservations), [r.status for r in reservations]


@pytest.mark.asyncio
async def test_worker_detects_mime_from_bytes_and_rejects_bad_bytes(db_session, tmp_path) -> None:
    from sqlalchemy.orm import sessionmaker

    sessions = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)
    store = LocalObjectStore(tmp_path)
    store.put("ref-bad", b"not-an-image")
    store.put("face-ok", _img_bytes("JPEG"))

    src = Source(id=uuid4(), domain="mime.example.com")
    db_session.add(src)
    db_session.flush()
    prod = MarketProduct(
        id=uuid4(),
        source_id=src.id,
        canonical_url="https://mime.example.com/p1",
        source_url="https://mime.example.com/p1",
        title="Shirt",
        data_origin=DataOrigin.FIXTURE,
    )
    db_session.add(prod)
    db_session.flush()
    pimg = ProductImage(
        id=uuid4(),
        product_id=prod.id,
        source_url="https://mime.example.com/p1.png",
        storage_key="ref-bad",
        mime_type="image/png",
    )
    db_session.add(pimg)
    db_session.flush()
    fs = FaceSwap(
        id=uuid4(),
        product_id=prod.id,
        product_image_id=pimg.id,
        reference_key="ref-bad",
        face_key="face-ok",
        face_mime="image/jpeg",
        status="prompting",
    )
    db_session.add(fs)
    db_session.commit()

    settings = Settings(object_storage_path=str(tmp_path), ai_budget_unlimited=True)
    vision = MockStructuredProvider()
    assert await process_next_face_swap(sessions, settings, store, "w1", vision=vision) is True

    db_session.expire_all()
    updated = db_session.get(FaceSwap, fs.id)
    assert updated is not None
    assert updated.status == "failed"
    assert updated.error is not None
    assert updated.error["code"] == "invalid_image"


@pytest.mark.asyncio
async def test_build_options_note_and_write_prompt_includes_it(db_session, tmp_path) -> None:
    from sqlalchemy.orm import sessionmaker

    from app.face_swap.prompting import build_options_note
    from app.schemas.ai import ProviderUsage, StructuredResult

    template_options = [
        {
            "field_key": "choose_design_color",
            "label": "Choose Design Color",
            "kind": "other",
            "choices": [
                {
                    "key": "bg-lav",
                    "label": "Lavender",
                    "hex": "#A78BFA",
                    "description": "Lavender color theme",
                }
            ],
        },
        {
            "field_key": "choose_skin_tone",
            "label": "Choose Skin Tone",
            "kind": "other",
            "choices": [
                {"key": "Skin 02", "label": "Skin 02", "hex": "#FACC15", "description": "Fair skin tone"}
            ],
        },
    ]
    note = build_options_note(
        template_options, {"choose_design_color": "bg-lav", "choose_skin_tone": "Skin 02"}
    )
    assert note is not None
    assert "Lavender" in note and "#A78BFA" in note
    assert "Skin 02" in note and "Fair skin tone" in note
    assert "#FACC15" not in note
    assert build_options_note(template_options, {}) is None

    captured: list[list[str]] = []

    class _CaptureVision:
        async def analyze(self, request):
            captured.append(request.untrusted_data_blocks)
            return StructuredResult(
                parsed_json={"prompt": "Swap face, lavender bg, fair skin.", "target_note": "main"},
                raw_text='{"prompt": "Swap face, lavender bg, fair skin.", "target_note": "main"}',
                usage=ProviderUsage(input_tokens=5, output_tokens=5),
                provider="mock",
                model="mock-1",
                latency_ms=1,
                finish_reason="stop",
            )

    sessions = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)
    settings = Settings(object_storage_path=str(tmp_path), ai_budget_unlimited=True)
    await write_prompt(
        sessions,
        settings,
        uuid4(),
        _CaptureVision(),  # type: ignore[arg-type]
        _img_bytes("PNG"),
        _img_bytes("JPEG"),
        reference_mime="image/png",
        face_mime="image/jpeg",
        options_note=note,
    )
    assert captured == [[note]]
