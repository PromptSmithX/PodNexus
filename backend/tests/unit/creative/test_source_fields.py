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
