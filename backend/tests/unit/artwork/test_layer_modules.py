"""SYNTHETIC profiles: instructions are composed from mechanisms, never product types."""

from app.artwork.character_graph import is_garment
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


def test_any_part_that_is_not_a_listed_non_garment_is_a_garment():
    assert is_garment("underwear") and is_garment("shorts") and not is_garment("hair")


def test_eyes_are_a_separated_region_only_when_their_options_are_colours():
    from app.artwork.character_graph import is_region
    from app.artwork.contracts import LayerSpecV1

    def eyes(*keys, colours=False):
        return LayerSpecV1.model_validate(
            dict(
                id="eyes",
                type="choice",
                label="Eyes",
                role="part_eyes",
                order=1,
                framing="box",
                box=dict(x=0, y=0, w=10, h=10),
                options=[
                    dict(key=k, label=k, derivation="generate")
                    | ({"color_hex": "#336699"} if colours else {})
                    for k in keys
                ],
                default=keys[0],
            )
        )

    assert is_region(eyes("a", "b", "c", colours=True))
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


def test_fit_to_guide_moves_drawn_slots_onto_the_photo_boxes():
    import io

    import numpy as np
    from PIL import Image, ImageDraw

    from app.artwork import overlay, processors
    from app.artwork.contracts import Box

    frame = Box(x=0, y=0, w=1000, h=1000)
    slot = Box(x=400, y=300, w=200, h=200)
    guide = processors.photo_guide(frame, [(slot, "rect", 0)], 1000)
    art = Image.new("RGB", (1000, 1000), "white")
    ImageDraw.Draw(art).rectangle((250, 200, 442, 392), fill=processors.GUIDE_GREY)  # shifted
    buffer = io.BytesIO()
    art.save(buffer, "PNG")
    want = processors.guide_slot_boxes(frame, [slot], 1000)
    fitted, meta = overlay.fit_to_guide(buffer.getvalue(), guide, want)
    image = np.array(Image.open(io.BytesIO(fitted)).convert("RGB"))
    x, y, w, h = want[0]
    assert meta["slots"] == 1
    assert tuple(image[y + h // 2, x + w // 2]) == processors.GUIDE_GREY


def test_a_swapped_subject_is_not_a_character_with_parts():
    pet = PersonalizationProfileV1(
        subject="fixed_scene", swapped_subject=True, text_fields=True, print_method="flat_print"
    )
    assert plan.modules_for(pet) == ["subject_choice", "text"]
    system = plan.compose(plan.modules_for(pet))
    assert "MODULE swappable subject" in system and "MODULE stacked parts" not in system
    assert "popular entries" in system  # real kinds follow the source list


def test_swapped_subject_never_overrides_parts_or_a_group():
    parts = PersonalizationProfileV1(
        subject="drawn_character", stacked_parts=True, swapped_subject=True
    )
    assert plan.modules_for(parts) == ["character_parts"]
    group = PersonalizationProfileV1(
        subject="drawn_character",
        swapped_subject=True,
        subject_count="variable",
        max_subjects=4,
    )
    modules = plan.modules_for(group)
    assert "subject_choice" not in modules and "multi_subject" in modules
    one = PersonalizationProfileV1(subject="drawn_character", swapped_subject=True)
    assert "subject_choice" in plan.modules_for(one)
