"""Real Postgres/storage service replay, draft policy, advisory QA and routes."""

import hashlib
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import pytest
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.artwork.composer import png
from app.artwork.contracts import ArtworkPlanV1
from app.artwork.layra_export import export_package, validate_package_zip
from app.artwork.qa import digest, run_artwork_qa
from app.core.settings import Settings
from app.models import (
    ArtworkAsset,
    ArtworkPackage,
    ArtworkPlan,
    ArtworkQARun,
    ArtworkTask,
    ProductIdea,
)
from app.schemas.ai import ProviderUsage, StructuredResult
from app.storage import LocalObjectStore, content_key
from tests.integration.migrations.test_m4_artwork import seed_phase2


@pytest.fixture
def persisted(db_engine, tmp_path):
    sessions = sessionmaker(db_engine, expire_on_commit=False)
    store = LocalObjectStore(tmp_path / "objects")
    settings = Settings(object_storage_path=tmp_path / "objects")
    with sessions.begin() as session:
        ids = seed_phase2(session)
        session.get(ProductIdea, ids["idea"]).current_revision_id = ids["revision"]
        plan = ArtworkPlanV1.model_validate(
            dict(
                idea_revision_id=str(ids["revision"]),
                supplier=dict(blank_revision_id=str(ids["blank_revision"])),
                canvas=dict(width=100, height=100),
                print=dict(source="SYNTHETIC fixture"),
                art_direction=dict(
                    style="original", palette=["#123456"], lighting="flat", motifs=[]
                ),
                mockup=dict(strategy="flat_artwork_only"),
                package_grade="draft",
                prompt_version="fixture.v1",
                layers=[
                    dict(
                        id="background",
                        order=1,
                        type="image",
                        label="Original Background",
                        framing="canvas",
                        role="background",
                    )
                ],
            )
        )
        row = ArtworkPlan(
            idea_revision_id=ids["revision"],
            blank_revision_id=ids["blank_revision"],
            revision=1,
            plan=plan.model_dump(mode="json"),
            plan_hash=digest(plan.model_dump(mode="json")),
        )
        session.add(row)
        session.flush()
        task = ArtworkTask(
            plan_id=row.id,
            task_key="bg-master",
            operation="generate",
            provider="muse",
            spec=dict(prompt=dict(prompt="Original abstract design", prompt_version="fixture.v1")),
            request_hash="f" * 64,
            state="succeeded",
        )
        session.add(task)
        session.flush()
        data = png(Image.new("RGBA", (100, 100), "#123456"))
        key = content_key(data)
        store.put(key, data)
        asset = ArtworkAsset(
            plan_id=row.id,
            task_id=task.id,
            layer_id="background",
            role="master",
            storage_key=key,
            sha256=hashlib.sha256(data).hexdigest(),
            mime="image/png",
            width=100,
            height=100,
            mode="RGBA",
            has_alpha=True,
            rights={"source": "generated"},
            provenance={"provider": "mock", "data_origin": "fixture"},
        )
        session.add(asset)
        session.flush()
        plan_id, asset_id = row.id, asset.id
    return sessions, store, settings, plan_id, asset_id, ids


class Vision:
    def __init__(self, findings=None):
        self.calls = 0
        self.findings = findings or []

    async def analyze(self, request):
        self.calls += 1
        assert request.images and request.response_json_schema["additionalProperties"] is False
        return StructuredResult(
            parsed_json=dict(findings=self.findings, baked_personalization="absent"),
            raw_text="",
            usage=ProviderUsage(),
            provider="mock",
            model="fixture",
            latency_ms=0,
            finish_reason="stop",
        )


async def test_qa_export_replay_draft_and_download(persisted):
    sessions, store, settings, plan_id, asset_id, ids = persisted
    vision = Vision()
    qa_id = await run_artwork_qa(sessions, settings, store, plan_id=plan_id, vision=vision)
    assert qa_id == await run_artwork_qa(sessions, settings, store, plan_id=plan_id, vision=vision)
    assert vision.calls == 1
    package_id = export_package(sessions, settings, store, plan_id=plan_id)
    assert package_id == export_package(sessions, settings, store, plan_id=plan_id)
    with sessions() as session:
        qa = session.get(ArtworkQARun, qa_id)
        assert qa.overall == "pass" and len(qa.report["previews"]) == 6
        package = session.get(ArtworkPackage, package_id)
        assert package.status == "draft" and package.layra_status == "waiting_layra_import"
        assert session.scalar(select(func.count()).select_from(ArtworkPackage)) == 1
        archive = store.get(package.zip_storage_key)
        assert validate_package_zip(archive).valid
        with ZipFile(BytesIO(archive)) as zip:
            assert all(i.date_time == (1980, 1, 1, 0, 0, 0) for i in zip.infolist())
            combined = b"".join(zip.read(name) for name in zip.namelist())
            assert b"DRAFT" in combined and b"waiting_layra_import" in combined
            assert all(
                term not in combined
                for term in (b"competitor", b"session_token", b"api_key", b"pawfecthouse")
            )
        # The authenticated dependencies remain on the router; direct calls verify service scoping.
        from app.api.artwork import download_artwork_package, get_artwork_packages

        assert get_artwork_packages(ids["idea"], session)[0].id == package_id
        response = download_artwork_package(ids["idea"], package_id, session, settings)
        assert (
            response.status_code == 200 and "attachment" in response.headers["content-disposition"]
        )
        assert download_artwork_package(uuid4(), package_id, session, settings).status_code == 404


async def test_unknown_visual_and_deterministic_fail_cannot_be_overridden(persisted):
    sessions, store, settings, plan_id, asset_id, _ = persisted
    qa_id = await run_artwork_qa(sessions, settings, store, plan_id=plan_id, vision=None)
    with sessions() as session:
        assert session.get(ArtworkQARun, qa_id).overall == "unknown"
    with sessions.begin() as session:
        session.get(ArtworkAsset, asset_id).rights = {}
        # Hash change causes a fresh QA input set.
        session.get(ArtworkAsset, asset_id).sha256 = "a" * 64
    qa_id = await run_artwork_qa(sessions, settings, store, plan_id=plan_id, vision=Vision())
    with sessions() as session:
        assert session.get(ArtworkQARun, qa_id).overall == "fail"
    with pytest.raises(ValueError, match="hash mismatch"):
        export_package(sessions, settings, store, plan_id=plan_id)


@pytest.mark.parametrize(
    "value", [{"competitor_url": "https://example.test"}, {"session_token": "secret"}]
)
def test_restricted_provenance_blocks_export(persisted, value):
    sessions, store, settings, plan_id, asset_id, _ = persisted
    with sessions.begin() as session:
        session.get(ArtworkAsset, asset_id).provenance = value
    with pytest.raises(ValueError, match="restricted"):
        export_package(sessions, settings, store, plan_id=plan_id)


async def test_http_auth_qa_preview_and_packages(persisted, monkeypatch):
    from fastapi.testclient import TestClient

    from app.api.main import create_app
    from app.core.settings import get_settings
    from app.db import get_session

    sessions, store, settings, plan_id, _, ids = persisted
    await run_artwork_qa(sessions, settings, store, plan_id=plan_id, vision=Vision())
    package_id = export_package(sessions, settings, store, plan_id=plan_id)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("API_KEYS", "SYNTHETIC-reader:researcher:fixture")
    app = create_app()

    def session_override():
        with sessions() as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_settings] = lambda: Settings(
        object_storage_path=settings.object_storage_path
    )
    root = f"/api/v1/ideas/{ids['idea']}"
    with TestClient(app) as client:
        assert client.get(root + "/artwork-qa").status_code == 401
        headers = {"X-API-Key": "SYNTHETIC-reader"}
        assert client.get(root + "/artwork-qa", headers=headers).status_code == 200
        preview = client.post(
            root + "/artwork-preview", headers=headers, json={"photo": "portrait"}
        )
        assert (
            preview.status_code == 200 and preview.headers["x-artwork-preview-kind"] == "qa_preview"
        )
        assert preview.content.startswith(b"\x89PNG")
        assert (
            client.post(
                root + "/artwork-preview",
                headers=headers,
                json={"choices": {"background": "invalid"}},
            ).status_code
            == 422
        )
        assert client.get(root + "/packages", headers=headers).json()[0]["id"] == str(package_id)
        response = client.get(root + f"/packages/{package_id}/download", headers=headers)
        assert response.status_code == 200 and validate_package_zip(response.content).valid
        assert (
            client.get(
                f"/api/v1/ideas/{uuid4()}/packages/{package_id}/download", headers=headers
            ).status_code
            == 404
        )


def _add_asset(session, store, plan_id, task_id, role, data, mime, **fields):
    key = content_key(data)
    store.put(key, data)
    session.add(
        ArtworkAsset(
            plan_id=plan_id,
            task_id=task_id,
            role=role,
            storage_key=key,
            sha256=hashlib.sha256(data).hexdigest(),
            mime=mime,
            width=40,
            height=30,
            mode="RGB",
            has_alpha=False,
            rights={"source": "source_reference"},
            provenance=fields.get("provenance", {}),
        )
    )


async def test_mockups_are_exported_and_helper_assets_never_become_layers(persisted):
    from app.artwork.qa import load_layers

    sessions, store, settings, plan_id, _, _ = persisted
    before = export_package(sessions, settings, store, plan_id=plan_id)
    shot = BytesIO()
    Image.new("RGB", (40, 30), "#887766").save(shot, "JPEG")
    with sessions.begin() as session:
        task_id = session.scalar(select(ArtworkTask.id).where(ArtworkTask.plan_id == plan_id))
        _add_asset(
            session,
            store,
            plan_id,
            task_id,
            "mockup",
            shot.getvalue(),
            "image/jpeg",
            provenance={"label": "Default"},
        )
        # helper assets (a crawled photo crop and its cleaned version) must stay private
        crop = png(Image.new("RGBA", (40, 30), "#112233"))
        _add_asset(
            session,
            store,
            plan_id,
            task_id,
            "mockup_source",
            crop,
            "image/png",
            provenance={"photo_size": [40, 30]},
        )
        _add_asset(session, store, plan_id, task_id, "mockup_clean", crop, "image/png")
        # the flat-preview marker keeps role "mockup" but is JSON
        _add_asset(session, store, plan_id, task_id, "mockup", b"{}", "application/json")
    with sessions() as session:
        _, _, assets, layers = load_layers(session, store, plan_id)
        assert {a.role for a in assets} == {"master", "mockup"}
        assert [a.mime for a in assets if a.role == "mockup"] == ["application/json"]
        assert len(layers) == 1
    package_id = export_package(sessions, settings, store, plan_id=plan_id)
    assert package_id != before  # new mockups give a new package version
    with sessions() as session:
        package = session.get(ArtworkPackage, package_id)
        assert package.validation["valid"]
        archive = store.get(package.zip_storage_key)
        with ZipFile(BytesIO(archive)) as zip:
            names = zip.namelist()
            assert any(name.endswith("/mockups/default.jpg") for name in names)
            assert not any("mockup_source" in name or "mockup_clean" in name for name in names)
            sidecar = __import__("json").loads(
                zip.read(next(n for n in names if n.endswith("podnexus-sidecar.json")))
            )
            assert sidecar["mockups"] == ["mockups/default.jpg"]
