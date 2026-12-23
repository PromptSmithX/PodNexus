"""Immutable deterministic Layra candidate packages; importer receipts are separate."""

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.artwork.composer import FONT_DIR, compose, jpeg, preview_inputs
from app.artwork.contracts import LayraManifestV0
from app.artwork.fonts_registry import APPROVED_FONTS
from app.artwork.package_validation import PackageValidationV1, validate_package_zip
from app.artwork.qa import RULES_VERSION, digest, load_layers
from app.core.settings import Settings
from app.models import (
    ArtworkAsset,
    ArtworkPackage,
    ArtworkPlan,
    ArtworkQARun,
    ArtworkTask,
    IdeaRevision,
    ProductIdea,
)
from app.schemas.enums import DataOrigin
from app.storage import ObjectStore, content_key

if TYPE_CHECKING:
    from app.models import WorkflowRun, WorkflowStageJob
    from app.workflows.stages.context import StageContext, StageResult


__all__ = ["export_package", "validate_package_zip", "PackageValidationV1"]
EXPORTER_VERSION = "layra-export.v0.2"


def json_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def safe_source(value: Any) -> Any:
    """Fail closed on unsafe context rather than copying arbitrary provider metadata."""
    if isinstance(value, str) and any(
        t in value.lower()
        for t in (
            "http:",
            "https:",
            "competitor",
            "pawfecthouse",
            "teeinblue",
            "api_key",
            "api-key",
            "bearer ",
            "session",
            "token",
            "secret",
            "market",
        )
    ):
        raise ValueError("restricted production provenance")
    if isinstance(value, dict):
        return {safe_source(k): safe_source(v) for k, v in value.items()}
    if isinstance(value, list):
        return [safe_source(v) for v in value]
    return value


def build_zip(files: dict[str, bytes], product_code: str) -> bytes:
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            info = ZipInfo(f"{product_code}/{name}", date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
    return output.getvalue()


def font_files(font_ids: list[str]) -> tuple[dict[str, bytes], str]:
    """Font files (with license texts) for the fonts the text layers use, plus a rights note.

    Geist ships its web fonts; the other approved fonts ship as TTF.
    """
    used = font_ids or [next(iter(APPROVED_FONTS))]
    files: dict[str, bytes] = {}
    for font_id in used:
        entry = APPROVED_FONTS[font_id]
        if font_id == "geist-regular":
            for name in ("geist-latin.woff2", "geist-latin-ext.woff2"):
                files[f"fonts/{name}"] = (FONT_DIR / name).read_bytes()
        else:
            ttf = Path(entry["ttf_path"])
            files[f"fonts/{ttf.name}"] = ttf.read_bytes()
        license_name = str(entry["license_file"])
        files[f"fonts/{license_name}"] = (FONT_DIR / license_name).read_bytes()
    files["fonts/LICENSE.txt"] = b"\n\n".join(
        (FONT_DIR / str(APPROVED_FONTS[f]["license_file"])).read_bytes() for f in used
    )
    note = ", ".join(f"{APPROVED_FONTS[f]['family']}; {APPROVED_FONTS[f]['license']}" for f in used)
    return files, note


def _mockup_images(session: Session, store: ObjectStore, plan_id: UUID) -> dict[str, bytes]:
    """Finished product mockups (JPEG) by unique file stem, newest asset per label."""
    rows = session.scalars(
        select(ArtworkAsset)
        .where(
            ArtworkAsset.plan_id == plan_id,
            ArtworkAsset.role == "mockup",
            ArtworkAsset.mime == "image/jpeg",
            ArtworkAsset.stale.is_(False),
        )
        .order_by(ArtworkAsset.created_at, ArtworkAsset.id)
    )
    found: dict[str, bytes] = {}
    for row in rows:
        label = re.sub(r"[^a-z0-9]+", "-", str(row.provenance.get("label", "")).lower())
        label = label.strip("-")[:40] or "mockup"
        found[label] = store.get(row.storage_key)
    return dict(sorted(found.items()))


def _mockup_template(session: Session, store: ObjectStore, plan_id: UUID) -> dict[str, bytes]:
    """The layer-stack mockup template files (base, mask, shade, light, template.json)."""
    rows = session.scalars(
        select(ArtworkAsset)
        .where(
            ArtworkAsset.plan_id == plan_id,
            ArtworkAsset.role == "mockup_template",
            ArtworkAsset.stale.is_(False),
        )
        .order_by(ArtworkAsset.created_at, ArtworkAsset.id)
    )
    found: dict[str, bytes] = {}
    for row in rows:
        name = str(row.provenance.get("template_file", ""))
        if re.fullmatch(r"[a-z]+\.(jpg|png|json)", name):
            found[name] = store.get(row.storage_key)
    return dict(sorted(found.items())) if "template.json" in found else {}


def export_package(
    sessions: Callable[[], Session], settings: Settings, store: ObjectStore, *, plan_id: UUID
) -> UUID:
    with sessions() as session, session.begin():
        # Lock idea as well as plan: package versions are unique across its plans.
        row, plan, assets, layers = load_layers(session, store, plan_id)
        revision = session.get(IdeaRevision, row.idea_revision_id)
        assert revision is not None
        idea = session.scalar(
            select(ProductIdea).where(ProductIdea.id == revision.idea_id).with_for_update()
        )
        assert idea is not None
        session.execute(select(ArtworkPlan).where(ArtworkPlan.id == plan_id).with_for_update())
        mockups = _mockup_images(session, store, plan_id)
        template = _mockup_template(session, store, plan_id)
        input_hash = digest([row.plan_hash, {str(a.id): a.sha256 for a in assets}, RULES_VERSION])
        qa = session.scalar(
            select(ArtworkQARun).where(
                ArtworkQARun.plan_id == plan_id,
                ArtworkQARun.input_hash == input_hash,
                ArtworkQARun.rules_version == RULES_VERSION,
                ArtworkQARun.status == "completed",
            )
        )
        # The package grade depends on the QA verdict: a re-run QA yields a new package.
        export_key = digest(
            [
                row.plan_hash,
                sorted(a.sha256 for a in assets),
                sorted(hashlib.sha256(data).hexdigest() for data in mockups.values()),
                sorted(hashlib.sha256(data).hexdigest() for data in template.values()),
                EXPORTER_VERSION,
                str(qa.id) if qa is not None else None,
            ]
        )
        existing = session.scalar(
            select(ArtworkPackage).where(ArtworkPackage.export_key == export_key)
        )
        if existing:
            return existing.id
        rights_complete = bool(assets) and all(
            a.rights.get("source") in {"generated", "processed", "licensed_font", "cpu"}
            for a in assets
        )
        production = (
            plan.package_grade == "production"
            and idea.data_origin != DataOrigin.FIXTURE
            and not plan.blockers
            and plan.supplier.geometry_status == "verified"
            and qa is not None
            and qa.overall == "pass"
            and rights_complete
        )
        grade = "production" if production else "draft"
        title = (
            str(revision.spec.get("title_en") or revision.spec.get("title") or "Original Artwork")
            if isinstance(revision.spec, dict)
            else "Original Artwork"
        )
        title = safe_source(title)
        stem = (
            re.sub(
                r"[^a-z0-9]+",
                "-",
                unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower(),
            )
            .strip("-")[:35]
            .rstrip("-")
            or "artwork"
        )
        product_code = f"{stem}-{export_key[:8]}"
        files: dict[str, bytes] = {}
        manifest_layers = []
        folders = {item.spec.id: f"{item.spec.order:02d}-{item.spec.id}" for item in layers}
        for item in layers:
            spec = item.spec
            folder = folders[spec.id]
            payload: dict[str, Any] = dict(type=spec.type, label=spec.label)
            if spec.group or spec.role == "member_slot":
                payload.update(role=spec.role, group=spec.group)
            if spec.type == "text":
                if spec.group in folders:
                    payload["slot"] = folders[spec.group]
                    payload["group"] = None
                payload.update(
                    box=spec.box,
                    maxLength=spec.max_length,
                    font=spec.font_id,
                    color=spec.color,
                    strokes=spec.strokes,
                    align=spec.align,
                    textTransform=spec.text_transform,
                    maxFontPx=spec.max_font_px,
                    rotation=spec.rotation,
                    curve=spec.curve,
                    warp=spec.warp,
                    maxLines=spec.max_lines,
                    letterSpacing=spec.letter_spacing,
                    letterWeight=spec.letter_weight,
                    sampleText=preview_inputs(layers)["texts"].get(spec.id),
                    presets=spec.presets or None,
                )
            else:
                payload.update(
                    folder=folder,
                    framing=spec.framing,
                    box=item.scene_box if item.scene_box is not None else spec.box,
                    sceneBox=item.scene_box,
                    fit=spec.fit,
                    default=spec.default,
                )
                if spec.role == "member_slot":
                    payload["groups"] = [option.key for option in spec.options]
                elif spec.type == "choice":
                    for option in spec.options:
                        files[f"layers/{folder}/{option.key}.png"] = item.options[option.key]
                else:
                    if item.asset is None:
                        raise ValueError("missing export asset")
                    name = "mask" if spec.type == "photo" else spec.id
                    files[f"layers/{folder}/{name}.png"] = item.asset
            manifest_layers.append(payload)
        font_files_, font_note = font_files(
            sorted(
                {
                    item.spec.font_id
                    for item in layers
                    if item.spec.type == "text" and item.spec.font_id
                }
            )
        )
        files.update(font_files_)
        for name, data in mockups.items():
            files[f"mockups/{name}.jpg"] = data
        for name, data in template.items():
            files[f"mockup-template/{name}"] = data
        sources = []
        tasks = list(
            session.scalars(
                select(ArtworkTask)
                .where(ArtworkTask.plan_id == plan_id)
                .order_by(ArtworkTask.task_key, ArtworkTask.revision)
            )
        )
        for task in tasks:
            task_spec = task.spec
            sources.append(
                safe_source(
                    {
                        "task_key": task.task_key,
                        "operation": task.operation,
                        "provider": task.provider,
                        "state": task.state,
                        "blocked_reason": task.blocked_reason,
                        "prompt": task_spec.get("prompt"),
                        "processors": task_spec.get("params", {}),
                    }
                )
            )
            if task.operation == "generate":
                originals = [a for a in assets if a.task_id == task.id]
                if originals:
                    original = originals[0]
                    safe_source(original.provenance)
                    files[f"source/{task.task_key}-master.png"] = store.get(original.storage_key)
        for asset in assets:
            safe_source(asset.provenance)
            if hashlib.sha256(store.get(asset.storage_key)).hexdigest() != asset.sha256:
                raise ValueError("stored asset hash mismatch")
        files["source/generation.json"] = json_bytes(
            {
                "exporter_version": EXPORTER_VERSION,
                "prompt_version": plan.prompt_version,
                "planner_model": plan.planner_model,
                "tasks": sources,
                "assets": [
                    safe_source(
                        {"sha256": a.sha256, "rights": a.rights, "provenance": a.provenance}
                    )
                    for a in assets
                ],
            }
        )
        manifest = LayraManifestV0.model_validate(
            dict(
                id=product_code,
                title=title,
                canvas=plan.canvas,
                print=dict(
                    widthMm=plan.print.width_mm, heightMm=plan.print.height_mm, dpi=plan.print.dpi
                ),
                layers=manifest_layers,
                mockups=[],
                generation=dict(
                    tool="PodNexus",
                    model=plan.planner_model or "unknown",
                    upscaler="CPU; see source/generation.json",
                    notes=f"{grade.upper()} candidate; qa_preview; no licensed mockup; waiting_layra_import",
                ),
                rights=dict(
                    fonts=f"{font_note}; see fonts/LICENSE.txt",
                    referenceImages="Own generated/processed production assets"
                    if rights_complete
                    else "Incomplete rights evidence; DRAFT",
                    humanEdited=False,
                ),
            )
        )
        files["manifest.json"] = manifest.model_dump_json().encode()
        files["preview.jpg"] = jpeg(compose(layers, plan.canvas, **preview_inputs(layers)))
        checksums = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())}
        product_url = plan.supplier.product_url
        if product_url:
            parsed_url = urlsplit(product_url)
            host = parsed_url.hostname or ""
            product_url = (
                urlunsplit(("https", host, parsed_url.path, "", ""))
                if parsed_url.scheme == "https"
                and (host == "printify.com" or host.endswith(".printify.com"))
                and not parsed_url.username
                and not parsed_url.password
                else None
            )
        files["podnexus-sidecar.json"] = json_bytes(
            dict(
                schema_version="podnexus-sidecar.v1",
                supplier={
                    "external_ids": safe_source(plan.supplier.external_ids),
                    "product_url": product_url,
                    "url_kind": plan.supplier.url_kind,
                    "geometry_status": plan.supplier.geometry_status,
                },
                plan_id=str(plan_id),
                plan_hash=row.plan_hash,
                qa_summary={
                    "overall": qa.overall if qa else "unknown",
                    "qa_run_id": str(qa.id) if qa else None,
                },
                package_grade=grade,
                layra_status="waiting_layra_import",
                blockers=["licensed_mockup_unavailable"],
                # Realistic mockups: a source product photo with our layers composited on it.
                mockups=sorted(f"mockups/{name}.jpg" for name in mockups),
                manifest_sha256=checksums["manifest.json"],
                checksums=checksums,
            )
        )
        archive = build_zip(files, product_code)
        validation = validate_package_zip(archive)
        status = ("package_validated" if production else "draft") if validation.valid else "invalid"
        key = content_key(archive)
        store.put(key, archive)
        version = (
            session.scalar(
                select(func.max(ArtworkPackage.version)).where(ArtworkPackage.idea_id == idea.id)
            )
            or 0
        ) + 1
        package = ArtworkPackage(
            plan_id=plan_id,
            idea_id=idea.id,
            export_key=export_key,
            version=version,
            status=status,
            layra_status="waiting_layra_import",
            manifest=manifest.model_dump(mode="json"),
            manifest_sha256=checksums["manifest.json"],
            zip_storage_key=key,
            zip_sha256=hashlib.sha256(archive).hexdigest(),
            size_bytes=len(archive),
            validation=validation.model_dump(mode="json"),
            stale=False,
        )
        session.add(package)
        session.flush()
        return package.id


async def handle_export_package(
    ctx: "StageContext", run: "WorkflowRun", job: "WorkflowStageJob"
) -> "StageResult":
    """Wave C registers this adapter in the shared stage map."""
    from app.workflows.stages.context import StageResult

    refs = job.input_refs if isinstance(job.input_refs, dict) else {}
    plan_id = UUID(str(refs.get("plan_id", job.entity_id)))
    package_id = export_package(ctx.sessions, ctx.settings, ctx.store, plan_id=plan_id)
    with ctx.sessions() as session:
        package = session.get(ArtworkPackage, package_id)
        assert package is not None
        return StageResult(
            output_refs={
                "plan_id": str(plan_id),
                "package_id": str(package_id),
                "status": package.status,
            }
        )
