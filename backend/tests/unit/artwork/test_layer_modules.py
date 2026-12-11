"""SYNTHETIC profiles: instructions are composed from mechanisms, never product types."""

from app.artwork.character_graph import garment_probe, is_garment
from app.artwork.prompts import layer_plan_v1 as plan
from app.creative.context import SourceFieldV1
from app.schemas.intelligence import PersonalizationProfileV1


def test_modules_follow_the_profile_dimensions():
    body = PersonalizationProfileV1(
        subject="drawn_character",
        stacked_parts=True,
        print_method="all_over_print",
    )
    assert plan.modules_for(body) == ["character_parts"]
    engraved = PersonalizationProfileV1(
        subject="text_only", text_fields=True, design_choice=True, print_method="mono_engraving"
    )
    assert plan.modules_for(engraved) == ["text", "design_choice", "mono_engraving"]
    photo = PersonalizationProfileV1(subject="customer_photo", photo_kind="face")
    assert plan.modules_for(photo) == ["customer_photo"]
    system = plan.compose(plan.modules_for(engraved))
    assert "MODULE engraving" in system and "MODULE stacked parts" not in system


def test_fallback_profile_reads_only_source_structure():
    fields = [SourceFieldV1(key="upload_photo", type="file", option_count=0)]
    profile = plan.fallback_profile(fields)
    assert profile.subject == "customer_photo" and profile.confidence == "low"


def test_any_garment_is_probed_by_its_label():
    assert is_garment("underwear") and is_garment("shorts") and not is_garment("hair")
    assert "swim shorts" in garment_probe("Swim Shorts")


def test_eyes_are_a_lifted_region_only_when_their_options_are_colours():
    from app.artwork.character_graph import is_region
    from app.artwork.contracts import LayerSpecV1

    def eyes(*keys):
        return LayerSpecV1.model_validate(
            dict(
                id="eyes",
                type="choice",
                label="Eyes",
                role="part_eyes",
                order=1,
                framing="box",
                box=dict(x=0, y=0, w=10, h=10),
                options=[dict(key=k, label=k, derivation="generate") for k in keys],
                default=keys[0],
            )
        )

    assert is_region(eyes("brown", "hazel-green", "deep-blue"))
    assert not is_region(eyes("open", "wink", "closed"))


def test_photo_guide_marks_slots_in_grey_on_white():
    import io

    from PIL import Image

    from app.artwork.contracts import Box
    from app.artwork.processors import GUIDE_GREY, photo_guide

    png = photo_guide(
        Box(x=0, y=0, w=1000, h=500), [(Box(x=100, y=100, w=200, h=200), "ellipse", 0)], 1000
    )
    image = Image.open(io.BytesIO(png)).convert("RGB")
    assert image.size == (1000, 500)
    assert image.getpixel((200, 200)) == GUIDE_GREY and image.getpixel((900, 50)) == (255,) * 3
