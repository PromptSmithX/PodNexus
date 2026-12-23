"""Integration tests for face templates and finishing pipeline."""

from io import BytesIO
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.ai.providers.mock import MockStructuredProvider
from app.api.auth import authenticate, require_admin
from app.api.main import create_app
from app.core.settings import Settings
from app.db import get_session
from app.face_swap.worker import process_next_face_swap
from app.imagegen.worker import process_next as process_image
from app.models import FaceTemplate, ImageGeneration, MarketProduct, ProductImage, Source, utcnow
from app.schemas.enums import DataOrigin, ImageRole
from app.storage import LocalObjectStore, content_key

pytestmark = pytest.mark.database


def _png_bytes(
    color: tuple[int, int, int] = (200, 100, 50), size: tuple[int, int] = (64, 64)
) -> bytes:
    buf = BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.asyncio
async def test_template_and_order_finishing_flow(db_session, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OBJECT_STORAGE_PATH", str(tmp_path))
    app = create_app()
    app.dependency_overrides[authenticate] = lambda: "test-user"
    app.dependency_overrides[require_admin] = lambda: "test-admin"
    app.dependency_overrides[get_session] = lambda: db_session
    client = TestClient(app)

    store = LocalObjectStore(tmp_path)
    ref_bytes = _png_bytes((20, 30, 40), (128, 128))
    ref_key = content_key(ref_bytes)
    store.put(ref_key, ref_bytes)

    src = Source(id=uuid4(), domain="tpl.example.com")
    db_session.add(src)
    db_session.flush()
    prod = MarketProduct(
        id=uuid4(),
        source_id=src.id,
        canonical_url="https://tpl.example.com/p",
        source_url="https://tpl.example.com/p",
        title="Custom Acrylic",
        data_origin=DataOrigin.AUTHORIZED_LIVE,
    )
    db_session.add(prod)
    db_session.flush()
    pimg = ProductImage(
        id=uuid4(),
        product_id=prod.id,
        source_url="https://tpl.example.com/p.png",
        storage_key=ref_key,
        image_role=ImageRole.HERO,
    )
    db_session.add(pimg)
    db_session.commit()

    # Create template
    r_tpl = client.post("/api/v1/face-templates", json={"product_id": str(prod.id)})
    assert r_tpl.status_code == 202

    # Order before template ready -> 409
    r_409 = client.post(
        "/api/v1/face-swaps",
        data={"product_id": str(prod.id)},
        files={"face": ("face.png", _png_bytes(), "image/png")},
    )
    assert r_409.status_code == 409

    sessions = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)
    settings = Settings(
        object_storage_path=str(tmp_path),
        muse_provider="mock",
        ai_budget_unlimited=True,
    )
    vision = MockStructuredProvider(
        fixtures={
            "FaceTemplatePlanV1": lambda _k, _s: {
                "design_brief": "Original playful character on a rounded plaque with pastel palette.",
                "options": [
                    {
                        "field_key": "bg_color",
                        "kind": "background_color",
                        "label": "Background",
                        "choices": [
                            {
                                "key": "blue",
                                "label": "Blue",
                                "hex": "#0000FF",
                                "description": "blue",
                            }
                        ],
                    }
                ],
                "text_fields": [{"field_key": "name", "label": "Name", "max_length": 20}],
            },
            "FaceTemplateLayoutV1": lambda _k, _s: {
                "text_box": {"x": 200, "y": 750, "w": 600, "h": 150},
                "font": "sans_rounded",
                "text_color_hex": "#000000",
            },
            "ProductMockupSurveyV1": lambda _k, _s: {
                "photos": [
                    {
                        "photo_number": 1,
                        "usable": True,
                        "single_product": True,
                        "x": 100,
                        "y": 100,
                        "w": 800,
                        "h": 800,
                        "shape": "rectangle",
                        "coverage": "outline",
                        "technique": "printed",
                        "color_hex": "#FFFFFF",
                    }
                ]
            },
            "FaceSwapPromptV1": lambda _k, _s: {
                "prompt": "Put face 2 onto character 1.",
                "target_note": "character",
            },
        }
    )

    # 1. planning -> drawing
    assert await process_next_face_swap(sessions, settings, store, "w1", vision=vision) is True
    db_session.expire_all()
    tpl = db_session.scalar(select(FaceTemplate).where(FaceTemplate.product_id == prod.id))
    assert tpl is not None and tpl.status == "drawing"

    # Run template drawing ImageGeneration (must be text mode, no competitor reference)
    gen_draw = db_session.get(ImageGeneration, tpl.template_generation_id)
    assert gen_draw is not None
    assert gen_draw.mode == "text"
    assert gen_draw.reference_key is None
    for _ in range(5):
        if gen_draw.status not in ("queued", "submitting", "running"):
            break
        gen_draw.available_at = utcnow()
        db_session.commit()
        await process_image(sessions, settings, store, "w1")
        db_session.expire_all()
    assert gen_draw.status == "succeeded"

    # 2. drawing -> mockup
    assert await process_next_face_swap(sessions, settings, store, "w1", vision=vision) is True
    db_session.expire_all()
    tpl = db_session.scalar(select(FaceTemplate).where(FaceTemplate.product_id == prod.id))
    assert tpl is not None and tpl.status == "mockup"

    # Run blank mockup ImageGeneration
    gen_blank = db_session.get(ImageGeneration, tpl.blank_generation_id)
    assert gen_blank is not None
    for _ in range(5):
        if gen_blank.status not in ("queued", "submitting", "running"):
            break
        gen_blank.available_at = utcnow()
        db_session.commit()
        await process_image(sessions, settings, store, "w1")
        db_session.expire_all()

    # 3. mockup -> ready
    assert await process_next_face_swap(sessions, settings, store, "w1", vision=vision) is True
    db_session.expire_all()
    tpl = db_session.scalar(select(FaceTemplate).where(FaceTemplate.product_id == prod.id))
    assert tpl is not None and tpl.status == "ready"
    assert tpl.mockup_status == "ready"

    # Now create order with template
    r_order = client.post(
        "/api/v1/face-swaps",
        data={"product_id": str(prod.id), "options": '{"bg_color": "blue"}', "name_text": "Leo"},
        files={"face": ("face.png", _png_bytes((220, 200, 180)), "image/png")},
    )
    assert r_order.status_code == 202, r_order.text
    fs_id = r_order.json()["id"]

    # Prompting -> generating
    assert await process_next_face_swap(sessions, settings, store, "w1", vision=vision) is True
    db_session.expire_all()
    r_get = client.get(f"/api/v1/face-swaps/{fs_id}")
    gen_swap = db_session.get(ImageGeneration, r_get.json()["image_generation_id"])
    assert gen_swap is not None
    for _ in range(5):
        if gen_swap.status not in ("queued", "submitting", "running"):
            break
        gen_swap.available_at = utcnow()
        db_session.commit()
        await process_image(sessions, settings, store, "w1")
        db_session.expire_all()

    # generating -> finishing (separation)
    await process_next_face_swap(sessions, settings, store, "w1", vision=vision)
    db_session.expire_all()
    gen_sep = db_session.scalar(
        select(ImageGeneration).where(ImageGeneration.job_type == "face_swap_separation")
    )
    assert gen_sep is not None
    for _ in range(5):
        if gen_sep.status not in ("queued", "submitting", "running"):
            break
        gen_sep.available_at = utcnow()
        db_session.commit()
        await process_image(sessions, settings, store, "w1")
        db_session.expire_all()

    # Replace mock separation output with a flat-green-background PNG for remove_flat_background
    green_img = Image.new("RGBA", (100, 100), (0, 255, 0, 255))
    for x in range(25, 75):
        for y in range(25, 75):
            green_img.putpixel((x, y), (200, 80, 60, 255))
    gbuf = BytesIO()
    green_img.save(gbuf, format="PNG")
    store.put(gen_sep.outputs[0]["key"], gbuf.getvalue())

    # finishing -> succeeded
    await process_next_face_swap(sessions, settings, store, "w1", vision=vision)
    db_session.expire_all()
    final = client.get(f"/api/v1/face-swaps/{fs_id}").json()
    assert final["status"] == "succeeded"
    assert final["print_ready"] is True
    assert final["mockup_ready"] is True
    assert client.get(f"/api/v1/face-swaps/{fs_id}/print").status_code == 200
    assert client.get(f"/api/v1/face-swaps/{fs_id}/white").status_code == 200
    assert client.get(f"/api/v1/face-swaps/{fs_id}/mockup").status_code == 200
