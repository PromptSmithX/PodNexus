"""Bounded sandbox ZIP validation for layra-artwork-package.v0."""

import hashlib
import json
import stat
from io import BytesIO
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

import numpy as np
from PIL import Image
from pydantic import Field

from app.artwork.composer import ComposeLayer, compose, jpeg, preview_inputs
from app.artwork.contracts import LayerSpecV1, LayraManifestV0
from app.schemas.extraction import Contract


class PackageValidationV1(Contract):
    valid: bool
    errors: list[str] = Field(default_factory=list)
    file_count: int = 0
    preview_mean_error: float | None = None


def validate_package_zip(data: bytes) -> PackageValidationV1:
    errors: list[str] = []
    count = 0
    preview_error = None
    try:
        with (
            ZipFile(BytesIO(data)) as archive,
            TemporaryDirectory(prefix="podnexus-validate-") as sandbox,
        ):
            infos = archive.infolist()
            if len(infos) > 1000 or sum(i.file_size for i in infos) > 512 * 1024 * 1024:
                raise ValueError("archive exceeds safety limits")
            names = [i.filename for i in infos]
            if len(names) != len(set(names)):
                raise ValueError("duplicate archive entries")
            roots = set()
            for info in infos:
                name = info.filename
                path = PurePosixPath(name)
                if (
                    not name
                    or "\\" in name
                    or ":" in name
                    or path.is_absolute()
                    or any(p in (".", "..", "") for p in name.split("/"))
                    or stat.S_ISLNK(info.external_attr >> 16)
                    or info.is_dir()
                ):
                    raise ValueError("unsafe archive path or symlink")
                roots.add(path.parts[0])
                target = (Path(sandbox) / name).resolve()
                if not target.is_relative_to(Path(sandbox).resolve()):
                    raise ValueError("unsafe extraction path")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(info))
            if len(roots) != 1:
                raise ValueError("archive must have one product root")
            root = Path(sandbox) / next(iter(roots))
            manifest_bytes = (root / "manifest.json").read_bytes()
            manifest = LayraManifestV0.model_validate_json(manifest_bytes)
            if manifest.id != root.name:
                raise ValueError("manifest product root mismatch")
            sidecar = json.loads((root / "podnexus-sidecar.json").read_bytes())
            checksums = sidecar["checksums"]
            actual_files = {
                str(PurePosixPath(n).relative_to(root.name))
                for n in names
                if not n.endswith("/podnexus-sidecar.json")
            }
            if set(checksums) != actual_files:
                raise ValueError("checksum file inventory mismatch")
            for name in actual_files:
                if hashlib.sha256((root / name).read_bytes()).hexdigest() != checksums[name]:
                    raise ValueError("checksum mismatch")
            if sidecar["manifest_sha256"] != hashlib.sha256(manifest_bytes).hexdigest():
                raise ValueError("manifest checksum mismatch")
            layers = []
            packaged_ids = {
                layer.folder: f"layer-{order}"
                for order, layer in enumerate(manifest.layers, 1)
                if layer.folder
            }
            for order, layer in enumerate(manifest.layers, 1):
                folder = root / "layers" / (layer.folder or "")
                payload = dict(
                    id=f"layer-{order}",
                    order=order,
                    type=layer.type,
                    label=layer.label,
                    framing=layer.framing or "box",
                    box=layer.box,
                    role=layer.role or "packaged",
                    group=packaged_ids.get(layer.slot or "") or layer.group,
                    max_length=layer.maxLength,
                    font_id=layer.font,
                    color=layer.color,
                    strokes=layer.strokes or [],
                    align=layer.align,
                    fit=layer.fit,
                    text_transform=layer.textTransform,
                    max_font_px=layer.maxFontPx,
                    rotation=layer.rotation,
                    curve=layer.curve,
                    warp=layer.warp,
                    max_lines=layer.maxLines,
                    letter_spacing=layer.letterSpacing,
                    letter_weight=layer.letterWeight,
                    sample_text=layer.sampleText or None,
                    presets=layer.presets or [],
                )
                options: dict[str, bytes] = {}
                asset = None
                if layer.groups:
                    # A member slot: it has no files, its options are the member types.
                    payload.update(
                        options=[dict(key=g, label=g, derivation="generate") for g in layer.groups],
                        default=layer.default,
                    )
                elif layer.type == "choice":
                    options = {p.stem: p.read_bytes() for p in sorted(folder.glob("*.png"))}
                    if not options or layer.default not in options:
                        raise ValueError("choice assets/default missing")
                    payload.update(
                        options=[dict(key=k, label=k, derivation="generate") for k in options],
                        default=layer.default,
                    )
                elif layer.type == "photo":
                    asset = (folder / "mask.png").read_bytes()
                    payload["mask_shape"] = "rect"
                elif layer.type == "image":
                    images = list(folder.glob("*.png"))
                    if len(images) != 1:
                        raise ValueError("image layer requires one PNG")
                    asset = images[0].read_bytes()
                elif layer.type == "text":
                    fonts = root / "fonts"
                    if not (fonts / "LICENSE.txt").is_file() or not (
                        list(fonts.glob("*.woff2")) or list(fonts.glob("*.ttf"))
                    ):
                        raise ValueError("licensed font files missing")
                layers.append(
                    ComposeLayer(
                        LayerSpecV1.model_validate(payload),
                        asset,
                        options,
                        scene_box=layer.sceneBox,
                    )
                )
            for mockup in manifest.mockups:
                if not list((root / "mockups" / mockup.folder).glob("base.*")):
                    raise ValueError("mockup base missing")
            # Product mockups are optional flat JPEGs beside the manifest's licensed mockups.
            for photo in sorted((root / "mockups").glob("*.jpg")):
                with Image.open(photo) as mockup_image:
                    mockup_image.verify()
            inputs = preview_inputs(layers)
            # The preview was rendered with the original layers' sample text.
            for spec_layer, packaged in zip(layers, manifest.layers, strict=True):
                if packaged.type == "text" and packaged.sampleText is not None:
                    inputs["texts"][spec_layer.spec.id] = packaged.sampleText
            recomposed = jpeg(compose(layers, manifest.canvas, **inputs))
            expected = np.asarray(Image.open(BytesIO(recomposed))).astype(float)
            actual = np.asarray(Image.open(root / "preview.jpg").convert("RGB")).astype(float)
            if expected.shape != actual.shape:
                raise ValueError("preview dimensions mismatch")
            preview_error = float(np.abs(expected - actual).mean())
            if preview_error > 1:
                raise ValueError("preview does not match packaged layer composition")
            count = len(infos)
    except (
        BadZipFile,
        ValueError,
        KeyError,
        OSError,
        TypeError,
        RuntimeError,
        NotImplementedError,
        EOFError,
        Image.DecompressionBombError,
    ) as exc:
        errors.append(str(exc))
    return PackageValidationV1(
        valid=not errors, errors=errors, file_count=count, preview_mean_error=preview_error
    )
