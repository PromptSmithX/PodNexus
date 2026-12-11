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
