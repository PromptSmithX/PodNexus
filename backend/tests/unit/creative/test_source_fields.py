from app.creative.context import source_fields


def test_source_fields_keep_structure_without_quote_text():
    schema = {
        "fields": [
            {"key": "choose_quote", "type": "radio", "options": [{"label_raw": "Some quote"}] * 3},
            {
                "key": "hair_color",
                "type": "image_choice",
                "options": [{"label_raw": "Blonde"}, {"label_raw": "Brown"}],
            },
            {"key": "hair_color", "type": "image_choice", "options": []},
            {"key": "enter_name", "type": "text"},
        ]
    }
    fields = source_fields(schema)
    assert [f.key for f in fields] == ["choose_quote", "hair_color", "enter_name"]
    assert fields[0].option_count == 3 and fields[0].option_labels == []
    assert fields[1].option_labels == ["Blonde", "Brown"]
    assert source_fields(None) == []


def test_deep_cascades_fold_into_their_root_and_text_fields_are_never_cut():
    def options(*labels):
        return [{"label_raw": label} for label in labels]

    fields = [
        {"key": "pick_colour", "type": "image_choice", "options": options("bg1", "bg2")},
        {"key": "pick_pet", "type": "select", "options": options("DOG", "CAT")},
        {
            "key": "dog",
            "type": "image_choice",
            "options": options("A dogs", "B dogs"),
            "visible_when": {"pick_pet": ["DOG"]},
        },
        {
            "key": "cat",
            "type": "image_choice",
            "options": options("Short Hair 1", "Sphynx 2"),
            "visible_when": {"pick_pet": ["CAT"]},
        },
        {
            "key": "dog_a",
            "type": "image_choice",
            "options": options("Akita 1", "Akita 2", "Afghan Hound 3"),
            "visible_when": {"dog": ["A dogs"]},
        },
        {
            "key": "dog_b",
            "type": "image_choice",
            "options": options("Beagle 1", "Boxer 2"),
            "visible_when": {"dog": ["B dogs"]},
        },
        *[{"key": f"extra_{i}", "type": "select", "options": options("x")} for i in range(14)],
        {"key": "enter_name", "type": "text"},
    ]
    out = source_fields({"fields": fields})
    pet = next(f for f in out if f.key == "pick_pet")
    assert set(pet.nested_keys) == {"dog", "cat", "dog_a", "dog_b"}
    assert pet.option_count == 2 + 2 + 2 + 3 + 2
    assert {"Akita", "Beagle", "Short Hair", "Sphynx"} <= set(pet.option_labels)
    assert "A dogs" not in pet.option_labels  # group pickers are not kinds
    assert not any(f.key in {"dog", "dog_a"} for f in out)
    assert out[-1].key == "enter_name"  # kept although the choices hit the cap


def test_long_forms_keep_every_field_with_fewer_labels():
    # A family form with a set of part fields per member: none may be dropped, or the
    # planner cannot give it a layer.
    fields = [
        {
            "key": f"{who}_{part}",
            "type": "image_choice",
            "options": [{"label_raw": f"{part} {chr(65 + n)}x"} for n in range(26)],
        }
        for who in ("man", "woman", "kid", "baby", "dog", "cat")
        for part in ("skin", "hair", "top", "bottom", "hat", "eyes")
    ]
    out = source_fields({"fields": [*fields, {"key": "enter_name", "type": "text"}]})
    assert [f.key for f in out] == [f["key"] for f in fields] + ["enter_name"]
    assert all(4 <= len(f.option_labels) <= 8 for f in out[:-1])
