"""Synthetic branching storefront, entirely intercepted by FixtureFetcher."""

import json
from pathlib import Path
from uuid import UUID

from app.crawlers.base.context import ExtractionContext
from app.crawlers.browser import PlaywrightBrowserRunner
from app.crawlers.sources.pawfecthouse.adapter import Adapter
from app.schemas.enums import DataOrigin, EvidenceMethod
from app.schemas.extraction import DeepCrawlBudget
from tests.unit.browser.test_runner import _write_fixture_set


async def test_hybrid_resolves_numeric_branch_labels_without_losing_swatches(tmp_path):
    url = "https://synthetic.test/products/ornament"
    campaign_url = "https://api.teeinblue.com/api/merchant/campaigns/1.json?shop=test.myshopify.com"

    def dependency(element, value):
        return {"dependencies": [{"element": element, "value": [value]}]}

    payload = {
        "artworks": [
            {
                "data": [
                    {
                        "layers": [
                            {"id": "root", "type": "option", "form_label": "Member #1"},
                            {
                                "id": "gender",
                                "type": "option",
                                "form_label": "Gender #1",
                                "dependency": dependency("root", 100),
                            },
                            {
                                "id": "age",
                                "type": "option",
                                "form_label": "Age #1",
                                "dependency": dependency("gender", 10),
                            },
                            {
                                "id": "species",
                                "type": "option",
                                "form_label": "Pet #1",
                                "dependency": dependency("root", 200),
                            },
                            {
                                "id": "skin",
                                "type": "clipart",
                                "form_type": "clipart",
                                "form_label": "Skin #1",
                                "clipart": 1,
                                "dependency": dependency("age", 11),
                            },
                        ]
                    }
                ]
            }
        ],
        "clipart_categories": [
            {
                "id": 1,
                "options": [
                    {"id": n, "name": f"Skin {n}", "url": f"synthetic/{n}.png"} for n in range(100)
                ],
            }
        ],
    }
    html = """<main><script>Shopify = {shop: "test.myshopify.com"};</script>
      <script src="https://cdn.teeinblue.com/sdk.js"></script><script>{"productId":1,"shop":"test.myshopify.com"}</script>
      <div class="tee-field" id="tee-field--layer-root"><label>Member #1</label><select id="root"><option value="100">HUMAN</option><option value="200" selected>PET</option></select></div>
      <div class="tee-field" id="tee-field--layer-gender" hidden><label>Gender #1</label><select><option value="10">MAN</option><option value="20">WOMAN</option></select></div>
      <div class="tee-field" id="tee-field--layer-age" hidden><label>Age #1</label><select><option value="11">YOUNG MAN</option><option value="12">AGED MAN</option></select></div>
      <div class="tee-field" id="tee-field--layer-species"><label>Pet #1</label><select><option value="101">DOG</option><option value="102">CAT</option></select></div>
      <script>root.addEventListener('change', () => {
        document.getElementById('tee-field--layer-gender').hidden = root.value !== '100';
        document.getElementById('tee-field--layer-age').hidden = root.value !== '100';
        document.getElementById('tee-field--layer-species').hidden = root.value !== '200';
      });</script></main>"""
    fetcher = _write_fixture_set(
        tmp_path,
        {
            url: ("product.html", html),
            campaign_url: ("campaign.json", json.dumps(payload)),
            "https://cdn.teeinblue.com/sdk.js": ("sdk.js", ""),
        },
    )
    context = ExtractionContext(UUID(int=1), UUID(int=2), DataOrigin.FIXTURE, "test", "test")
    adapter = Adapter(
        fetcher, context, browser_runner=PlaywrightBrowserRunner(fixture_fetcher=fetcher)
    )
    result = await adapter.extract_personalization(
        url, DeepCrawlBudget(max_branches=10, max_interactions=20, timeout_seconds=15)
    )
    fields = {f.key: f for f in result.fields}
    assert [o.label_raw for o in fields["member"].options] == ["HUMAN", "PET"]
    assert [o.label_raw for o in fields["gender"].options] == ["MAN", "WOMAN"]
    assert [o.label_raw for o in fields["age"].options] == ["YOUNG MAN", "AGED MAN"]
    assert [o.label_raw for o in fields["pet"].options] == ["DOG", "CAT"]
    assert (
        fields["gender"].parent_field_key == "member"
        and fields["gender"].parent_option_key == "100"
    )
    assert fields["skin"].parent_field_key == "age" and fields["skin"].parent_option_key == "11"
    assert len(fields["skin"].options) == 100
    assert fields["skin"].options[-1].image_url == "https://cdn.teeinblue.com/synthetic/99.png"
    assert any(e.method == EvidenceMethod.RENDERED_DOM for e in result.evidence)


async def test_hybrid_selects_template_tile_and_resolves_teeinblue_clipart_labels(
    tmp_path: Path,
) -> None:
    url = "https://pawfecthouse.com/products/family-2026-ornament"
    campaign_url = "https://api.teeinblue.com/api/merchant/campaigns/88001.json?shop=pawfect-house.myshopify.com"
    payload = {
        "id": 88001,
        "title": "Custom 2026 Family",
        "clipart_categories": [
            {"id": 10, "name": "Characters", "options": [{"id": 1, "name": "Man", "url": "m.png"}]},
            {"id": 20, "name": "Dogs", "options": [{"id": 2, "name": "Corgi", "url": "c.png"}]},
        ],
        "artworks": [
            {
                "id": 1,
                "data": [
                    {
                        "name": "2",
                        "layers": [
                            {
                                "id": "layer-188319",
                                "type": "option",
                                "customization_type": "normal",
                                "visible": True,
                                "required": True,
                                "form_label": "Choose Your Option #1",
                                "additional_option": 999,
                            },
                            {
                                "id": "layer-char",
                                "type": "clipart-category",
                                "customization_type": "normal",
                                "visible": True,
                                "required": True,
                                "form_label": "Choose Character #1",
                                "clipart": 10,
                                "dependency": {
                                    "match_type": "all",
                                    "dependencies": [
                                        {"element": "layer-188319", "value": [21032181]}
                                    ],
                                },
                            },
                            {
                                "id": "layer-pet",
                                "type": "clipart-category",
                                "customization_type": "normal",
                                "visible": True,
                                "required": True,
                                "form_label": "Choose Pet #1",
                                "clipart": 20,
                                "dependency": {
                                    "match_type": "all",
                                    "dependencies": [
                                        {"element": "layer-188319", "value": [21032182]}
                                    ],
                                },
                            },
                        ],
                    },
                    {
                        "name": "3",
                        "layers": [],
                    },
                ],
            },
        ],
    }
    html = """<main><h1>Custom 2026 Family</h1>
      <script>{"productId":88001,"shop":"pawfect-house.myshopify.com"}</script>
      <script src="https://cdn.teeinblue.com/sdk.js"></script>
      <div class="tee-field tee-field--template">
        <div class="tee-field-label">Choose Number Of Family Members *</div>
        <div class="tee-clipart">
          <input class="tee-checkbox-input" id="tpl-2" type="radio" name="tee-template" value="1">
          <label class="tee-clipart-label" for="tpl-2" data-title="2">2</label>
          <input class="tee-checkbox-input" id="tpl-3" type="radio" name="tee-template" value="2">
          <label class="tee-clipart-label" for="tpl-3" data-title="3">3</label>
        </div>
      </div>
      <div id="tee-field--layer-188319" class="tee-field" hidden>
        <div class="tee-field-label">Choose Your Option #1 *</div>
        <div class="tee-clipart">
          <input class="tee-checkbox-input" id="layer-188319-21032181" type="radio" name="opt1" value="21032181">
          <label class="tee-clipart-label" for="layer-188319-21032181" data-title="Human">Human</label>
          <input class="tee-checkbox-input" id="layer-188319-21032182" type="radio" name="opt1" value="21032182">
          <label class="tee-clipart-label" for="layer-188319-21032182" data-title="Pets">Pets</label>
        </div>
      </div>
      <div id="tee-field--layer-char" class="tee-field" hidden><div class="tee-field-label">Choose Character #1 *</div></div>
      <div id="tee-field--layer-pet" class="tee-field" hidden><div class="tee-field-label">Choose Pet #1 *</div></div>
      <style>.tee-checkbox-input {{ display: none; }}</style>
      <script>
        document.querySelectorAll('input[name="tee-template"]').forEach(el => {{
          el.addEventListener('change', () => {{
            document.getElementById('tee-field--layer-188319').hidden = false;
          }});
        }});
        document.querySelectorAll('input[name="opt1"]').forEach(el => {{
          el.addEventListener('change', () => {{
            document.getElementById('tee-field--layer-char').hidden = el.value !== '21032181';
            document.getElementById('tee-field--layer-pet').hidden = el.value !== '21032182';
          }});
        }});
      </script></main>"""
    fetcher = _write_fixture_set(
        tmp_path,
        {
            url: ("product.html", html),
            campaign_url: ("campaign.json", json.dumps(payload)),
            "https://cdn.teeinblue.com/sdk.js": ("sdk.js", ""),
        },
    )
    context = ExtractionContext(UUID(int=1), UUID(int=2), DataOrigin.FIXTURE, "test", "test")
    adapter = Adapter(
        fetcher, context, browser_runner=PlaywrightBrowserRunner(fixture_fetcher=fetcher)
    )
    result = await adapter.extract_personalization(
        url, DeepCrawlBudget(max_branches=10, max_interactions=20, timeout_seconds=15)
    )
    fields = {f.key: f for f in result.fields}
    opt1 = fields["choose_your_option"]
    assert [o.label_raw for o in opt1.options or []] == ["Human", "Pets"]
    assert opt1.options_status == "complete"
    assert fields["choose_character"].visible_when == {
        "template": ["2"],
        "choose_your_option": [21032181],
    }
    assert fields["choose_pet"].visible_when == {
        "template": ["2"],
        "choose_your_option": [21032182],
    }
