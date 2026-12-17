import hashlib
import sys
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from PIL import Image, ImageDraw

from app.artwork.composer import FONT_DIR, ComposeLayer, compose, jpeg, png, preview_inputs
from app.artwork.contracts import ArtworkPlanV1
from app.artwork.layra_export import build_zip, json_bytes
from app.artwork.package_validation import validate_package_zip
from app.artwork.qa import deterministic_checks
from app.models import ArtworkAsset


@pytest.fixture
def sample(monkeypatch):
    monkeypatch.setitem(
        sys.modules,
        "app.artwork.fonts_registry",
        SimpleNamespace(APPROVED_FONTS={"geist-regular": FONT_DIR / "geist-regular.ttf"}),
    )
    plan = ArtworkPlanV1.model_validate(
        dict(
            idea_revision_id=str(uuid4()),
            supplier=dict(blank_revision_id=str(uuid4())),
            canvas=dict(width=200, height=200),
            print=dict(source="SYNTHETIC fixture"),
            art_direction=dict(style="original", palette=["#123456"], lighting="flat", motifs=[]),
            mockup=dict(strategy="flat_artwork_only"),
            package_grade="draft",
            prompt_version="test.v1",
            layers=[
                dict(
                    id="background",
                    order=1,
                    type="choice",
                    label="Color",
                    framing="canvas",
                    role="background",
                    options=[
                        dict(key="red", label="Red", derivation="master"),
                        dict(key="blue", label="Blue", derivation="recolor"),
                    ],
                    default="red",
                ),
                dict(
                    id="photo",
                    order=2,
                    type="photo",
                    label="Upload Photo",
                    framing="box",
                    box=dict(x=20, y=20, w=80, h=80),
                    fit="cover",
                    mask_shape="ellipse",
                    role="photo",
                ),
                dict(
                    id="name",
                    order=3,
                    type="text",
                    label="Enter Name",
                    framing="box",
                    box=dict(x=10, y=130, w=180, h=40),
                    max_length=12,
                    font_id="geist-regular",
                    color="#000000",
                    role="name",
                ),
            ],
            reserved_regions=[
                dict(id="photo-zone", kind="photo", box=dict(x=20, y=20, w=80, h=80)),
                dict(id="text-zone", kind="text", box=dict(x=10, y=130, w=180, h=40)),
            ],
        )
    )
    images = []
    for color in ("red", "blue"):
        im = Image.new("RGBA", (200, 200), color)
        draw = ImageDraw.Draw(im)
        draw.rectangle((20, 20, 99, 99), fill="white")
        draw.rectangle((10, 130, 189, 169), fill="white")
        images.append(png(im))
    mask = Image.new("RGBA", (80, 80))
    ImageDraw.Draw(mask).ellipse((0, 0, 79, 79), fill="black")
    layers = [
        ComposeLayer(plan.layers[0], options=dict(zip(("red", "blue"), images, strict=True))),
        ComposeLayer(plan.layers[1], png(mask)),
        ComposeLayer(plan.layers[2]),
    ]
    assets = [
        ArtworkAsset(id=uuid4(), rights={"source": "processed"}, provenance={"upscale_ratio": 1})
    ]
    return plan, layers, assets


def test_composer_order_photo_text_and_validation(sample):
    plan, layers, _ = sample
    data = compose(layers, plan.canvas, choices={}, texts={"name": "Nguyễn"}, photo="portrait")
    assert data == compose(
        layers, plan.canvas, choices={}, texts={"name": "Nguyễn"}, photo="portrait"
    )
    assert Image.open(BytesIO(data)).size == (200, 200)
    assert data != compose(
        layers, plan.canvas, choices={"background": "blue"}, texts={}, photo="landscape"
    )
    for choices, texts in [
        ({"bad": "red"}, {}),
        ({"background": "bad"}, {}),
        ({}, {"name": "W" * 13}),
        ({}, {"photo": "a"}),
        ({}, {"name": "a\nb"}),
    ]:
        with pytest.raises(ValueError):
            compose(layers, plan.canvas, choices=choices, texts=texts, photo="none")


def test_shared_preview_has_real_text_pixels_and_optional_photo(sample):
    plan, layers, _ = sample
    inputs = preview_inputs(layers)
    assert inputs["texts"] == {"name": "Emily"}
    assert inputs["photo"] == "portrait"
    preview = Image.open(BytesIO(compose(layers, plan.canvas, **inputs)))
    assert any(
        color[:3] == (0, 0, 0) for _, color in preview.crop((10, 130, 190, 170)).getcolors(100000)
    )
    assert (
        preview_inputs([layer for layer in layers if layer.spec.type != "photo"])["photo"] == "none"
    )


def test_all_deterministic_checks_pass_and_targeted_failures(sample):
    plan, layers, assets = sample
    checks = deterministic_checks(plan, assets, layers)
    assert {c.check_id for c in checks} >= {
        "text",
        "format_geometry",
        "alpha",
        "choice_alignment",
        "photo_mask",
        "rights",
        "composition",
        "upscale",
    }
    assert all(c.status == "pass" for c in checks), [
        (c.check_id, c.evidence) for c in checks if c.status != "pass"
    ]
    layers[0].options["blue"] = png(Image.new("RGBA", (200, 200), "blue"))
    assert any(
        c.check_id == "choice_alignment" and c.status == "fail"
        for c in deterministic_checks(plan, assets, layers)
    )
    assets[0].provenance = {"competitor_url": "restricted", "upscale_ratio": 3}
    checks = deterministic_checks(plan, assets, layers)
    assert any(c.check_id == "rights" and c.status == "fail" for c in checks)
    assert any(c.check_id == "upscale" and c.status == "warn" for c in checks)


def test_part_recolor_alignment_compares_its_style_and_handles_corrupt_bytes(sample):
    from app.artwork.contracts import ChoiceOptionV1

    plan, layers, assets = sample
    layers[0].spec.role = "part_hair"
    layers[0].spec.options.append(ChoiceOptionV1(key="braid", label="Braid", derivation="generate"))
    different = Image.new("RGBA", (200, 200))
    ImageDraw.Draw(different).ellipse((10, 10, 80, 100), fill="brown")
    layers[0].options["braid"] = png(different)
    assert (
        next(
            c
            for c in deterministic_checks(plan, assets, layers)
            if c.check_id == "choice_alignment"
        ).status
        == "pass"
    )
    layers[0].options["blue"] = b"SYNTHETIC corrupt image"
    checks = deterministic_checks(plan, assets, layers)
    assert any(c.check_id == "format_geometry" and c.status == "fail" for c in checks)


@pytest.mark.parametrize(
    "mutation,key",
    [
        ("format", "format_geometry"),
        ("mask", "photo_mask"),
        ("opaque", "alpha"),
        ("font", "text"),
        ("overlap", "composition"),
        ("missing", "layer_assets"),
    ],
)
def test_negative_checks(sample, mutation, key):
    plan, layers, assets = sample
    if mutation == "format":
        layers[0].options["red"] = png(Image.new("RGB", (10, 10)))
    if mutation == "mask":
        layers[1].asset = png(Image.new("RGBA", (80, 80)))
    if mutation == "opaque":
        layers[1].asset = png(Image.new("RGBA", (80, 80), "white"))
    if mutation == "font":
        layers[2].spec.font_id = "unapproved"
    if mutation == "overlap":
        layers[2].spec.box.y = 30
    if mutation == "missing":
        layers[0].options.pop("blue")
    assert any(
        c.check_id == key and c.status == "fail" for c in deterministic_checks(plan, assets, layers)
    )


def package(sample):
    plan, layers, _ = sample
    files = {
        "layers/01-background/red.png": layers[0].options["red"],
        "layers/01-background/blue.png": layers[0].options["blue"],
        "layers/02-photo/mask.png": layers[1].asset,
        "fonts/LICENSE.txt": (FONT_DIR / "LICENSE.txt").read_bytes(),
        "fonts/geist-latin.woff2": (FONT_DIR / "geist-latin.woff2").read_bytes(),
    }
    manifest = dict(
        schemaVersion="layra-artwork-package.v0",
        id="synthetic",
        title="SYNTHETIC fixture",
        canvas=plan.canvas.model_dump(),
        print={},
        layers=[
            dict(
                folder="01-background",
                type="choice",
                label="Color",
                framing="canvas",
                default="red",
            ),
            dict(
                folder="02-photo",
                type="photo",
                label="Photo",
                box=plan.layers[1].box.model_dump(),
                fit="cover",
            ),
            dict(
                type="text",
                label="Name",
                box=plan.layers[2].box.model_dump(),
                maxLength=12,
                font="geist-regular",
                color="#000000",
            ),
        ],
        mockups=[],
        generation=dict(tool="fixture", model="mock", upscaler="none", notes="DRAFT"),
        rights=dict(fonts="OFL", referenceImages="SYNTHETIC", humanEdited=False),
    )
    files["manifest.json"] = json_bytes(manifest)
    files["preview.jpg"] = jpeg(compose(layers, plan.canvas, **preview_inputs(layers)))
    hashes = {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}
    files["podnexus-sidecar.json"] = json_bytes(
        dict(checksums=hashes, manifest_sha256=hashes["manifest.json"])
    )
    return files


def test_zip_schema_checksums_preview_and_determinism(sample):
    files = package(sample)
    archive = build_zip(files, "synthetic")
    assert archive == build_zip(files, "synthetic")
    assert validate_package_zip(archive).valid
    files["preview.jpg"] = jpeg(png(Image.new("RGBA", (200, 200), "black")))
    assert not validate_package_zip(build_zip(files, "synthetic")).valid
    sidecar = __import__("json").loads(files["podnexus-sidecar.json"])
    sidecar["checksums"]["preview.jpg"] = hashlib.sha256(files["preview.jpg"]).hexdigest()
    files["podnexus-sidecar.json"] = json_bytes(sidecar)
    result = validate_package_zip(build_zip(files, "synthetic"))
    assert not result.valid and "preview" in result.errors[0]


@pytest.mark.parametrize(
    "name", ["../evil", "/absolute", "C:/evil", "root/../../evil", "root\\evil", "root//evil"]
)
def test_unsafe_zip_paths(name):
    from zipfile import ZipFile

    out = BytesIO()
    with ZipFile(out, "w") as archive:
        archive.writestr(name, b"bad")
    assert not validate_package_zip(out.getvalue()).valid


def test_symlinks_and_invalid_archives():
    from zipfile import ZipFile, ZipInfo

    out = BytesIO()
    info = ZipInfo("root/link")
    info.external_attr = 0o120777 << 16
    with ZipFile(out, "w") as archive:
        archive.writestr(info, b"target")
    assert not validate_package_zip(out.getvalue()).valid
    assert not validate_package_zip(b"not zip").valid


def test_halo_font_coverage_and_critical_unknown(sample):
    from app.artwork.contracts import QACheckResultV1, QAReportV1

    plan, layers, assets = sample
    # A white soft-edged photo mask is coverage by design, not a halo.
    layers[1].asset = png(Image.new("RGBA", (80, 80), (255, 255, 255, 80)))
    assert not any(
        c.check_id == "alpha" and c.status == "fail" and "photo" in c.affected_layer_ids
        for c in deterministic_checks(plan, assets, layers)
    )
    # Near-white semi-transparent pigment on a visible layer is still a matte risk.
    original = layers[0].options["red"]
    layers[0].options["red"] = png(Image.new("RGBA", (80, 80), (255, 255, 255, 80)))
    assert any(
        c.check_id == "alpha" and c.status == "fail" and "background" in c.affected_layer_ids
        for c in deterministic_checks(plan, assets, layers)
    )
    layers[0].options["red"] = original
    report = QAReportV1(
        plan_hash="a" * 64,
        checks=[
            QACheckResultV1(
                check_id="rights",
                check_version="v1",
                status="unknown",
                severity="critical",
                message="Unknown rights",
            )
        ],
        visual_qa={"overall": "pass"},
        overall="pass",
    )
    assert report.overall == "unknown"
    # Exercise the actual shipped font and report how coverage was measured.
    text = next(c for c in deterministic_checks(plan, assets, layers) if c.check_id == "text")
    assert not text.evidence["missing_glyphs"] and text.evidence["coverage_method"]


def test_zip_duplicate_entries_missing_refs_and_schema(sample):
    import json
    from zipfile import ZipFile

    files = package(sample)
    out = BytesIO()
    with ZipFile(out, "w") as zip:
        zip.writestr("root/a", b"1")
        with pytest.warns(UserWarning):
            zip.writestr("root/a", b"2")
    assert not validate_package_zip(out.getvalue()).valid
    del files["layers/02-photo/mask.png"]
    assert not validate_package_zip(build_zip(files, "synthetic")).valid
    files = package(sample)
    manifest = json.loads(files["manifest.json"])
    manifest["unexpected"] = True
    files["manifest.json"] = json_bytes(manifest)
    assert not validate_package_zip(build_zip(files, "synthetic")).valid


def test_composer_renders_non_geist_font_from_registry():
    from app.artwork.composer import font_path
    from app.artwork.fonts_registry import APPROVED_FONTS

    assert {"cinzel-regular", "playfair-display-regular", "oswald-regular"} <= set(APPROVED_FONTS)
    for font_id, entry in APPROVED_FONTS.items():
        assert font_path(font_id).is_file()
        assert (FONT_DIR / str(entry["license_file"])).is_file()
        assert entry["license"] in {"SIL OFL 1.1", "Apache License 2.0"} and entry["style"]
    from PIL import ImageFont

    sans = ImageFont.truetype(str(font_path("geist-regular")), 60).getbbox("Name")
    serif = ImageFont.truetype(str(font_path("cinzel-regular")), 60).getbbox("Name")
    assert sans != serif


def test_export_ships_only_the_used_fonts_with_licenses():
    from app.artwork.layra_export import font_files

    files, note = font_files(["cinzel-regular", "oswald-regular"])
    assert {"fonts/cinzel.ttf", "fonts/oswald.ttf", "fonts/LICENSE.txt"} <= set(files)
    assert "fonts/OFL-cinzel.txt" in files and "fonts/geist-latin.woff2" not in files
    assert b"Reserved Font Name" in files["fonts/LICENSE.txt"] or files["fonts/LICENSE.txt"]
    assert "Cinzel" in note and "Oswald" in note and "Geist" not in note
    default, default_note = font_files([])
    assert "fonts/geist-latin.woff2" in default and "Geist" in default_note


def test_choice_alignment_protects_photo_slots_only(sample):
    plan, layers, assets = sample

    def status(fill_box):
        im = Image.new("RGBA", (200, 200), "blue")
        draw = ImageDraw.Draw(im)
        draw.rectangle((20, 20, 99, 99), fill="white")
        draw.rectangle((10, 130, 189, 169), fill="white")
        draw.rectangle(fill_box, fill="navy")
        layers[0].options["blue"] = png(im)
        return next(
            c
            for c in deterministic_checks(plan, assets, layers)
            if c.check_id == "choice_alignment"
        ).status

    # Art under a text box changes colour with the rest; a photo slot must not.
    assert status((10, 130, 189, 169)) == "pass"
    assert status((20, 20, 99, 99)) == "fail"


def test_preset_text_renders_only_its_phrases_and_round_trips(sample):
    plan, layers, _ = sample
    name = layers[2]
    phrases = ["Home Sweet Home", "Our Happy Place"]
    layers[2] = ComposeLayer(
        spec=name.spec.model_copy(
            update={"presets": phrases, "sample_text": phrases[0], "max_length": 16}
        ),
        asset=name.asset,
        options=name.options,
    )
    other = compose(layers, plan.canvas, choices={}, texts={"name": phrases[1]}, photo="none")
    assert other != compose(layers, plan.canvas, **{**preview_inputs(layers), "photo": "none"})
    with pytest.raises(ValueError):
        compose(layers, plan.canvas, choices={}, texts={"name": "Typed"}, photo="none")
    files = package(sample)
    manifest = __import__("json").loads(files["manifest.json"])
    manifest["layers"][2].update(presets=phrases, maxLength=16)
    files["manifest.json"] = json_bytes(manifest)
    hashes = {
        k: hashlib.sha256(v).hexdigest() for k, v in files.items() if k != "podnexus-sidecar.json"
    }
    files["podnexus-sidecar.json"] = json_bytes(
        dict(checksums=hashes, manifest_sha256=hashes["manifest.json"])
    )
    result = validate_package_zip(build_zip(files, "synthetic"))
    assert result.valid, result.errors
