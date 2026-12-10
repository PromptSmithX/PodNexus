# SYNTHETIC contract fixtures

Both JSON documents are schema examples with `data_origin=fixture` semantics.
They describe no actual supplier product, generated asset or Layra import.

`ornament-plan.example.json` uses illustrative UUIDs and symbolic pixel geometry,
unknown physical size/DPI, and a font placeholder without rights verification.
Its source is explicitly SYNTHETIC and it remains a blocked draft.

`layra-brief.example.json` reproduces the proposed manifest in the Layra brief
section 4, with the required schema version. Its example dimensions and font
name are retained solely to test serialization fidelity. The strict manifest
has no data_origin field; origin labeling lives here and in ancestor DB rows.
