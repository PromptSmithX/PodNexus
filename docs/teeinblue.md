# Teeinblue Personalization Reader

Pawfect House renders product personalization dynamically via the Teeinblue app. Instead of driving a headless browser over the rendered DOM, `backend/app/crawlers/sources/pawfecthouse/teeinblue.py` fetches and parses the Teeinblue campaign JSON directly through the adapter's `Fetcher`.

## Campaign URL Resolution

1. `Adapter.extract_personalization` fetches the product HTML at `CrawlLevel.PERSONALIZATION`.
2. `_detect_static_provider(document)` checks for `teeinblue` (`script#teeinblue-product-data` or `script[src*='teeinblue.com']`).
3. `extract_teeinblue_campaign_url(document)` locates:
   - Shopify product ID (`"productId": <id>` or `ShopifyAnalytics.meta.product.id`)
   - Shopify shop domain (`Shopify.shop = "<shop>.myshopify.com"`)
4. It builds:
   ```
   https://api.teeinblue.com/api/merchant/campaigns/<product_id>.json?shop=<shop>
   ```
5. `api.teeinblue.com` is included in `SEED_HOSTS["allowed_hosts"]` in `backend/app/cli.py` so `HttpFetcher` permits it under `UrlGuard` and rate limiting. The `shop` query parameter is a store identifier, not a credential.
6. Non-Teeinblue pages fall back to `browser_runner` (when configured) or static HTML presence detection.

## Campaign JSON -> PersonalizationSchema Mapping

- **`has_live_preview`**: `bool(config["show_preview"])` when present in `config`.
- **Template chooser** (`artworks[i]`): When an artwork has more than one named template in `artworks[i].data[]`, a chooser field (`key="template"`, `type=template_settings.display_type or "radio"`) is emitted with `options` equal to the template names (e.g. `2..6` for ceramic, `2..8` for long-distance acrylic).
- **Layer filtering**:
  - Skipped: `static-photo`, `group`, `customization_type in ("no_customization", "linked")`, `visible is False`, and `additional-option` layers whose label is purely a divider (e.g. `---`).
- **Field types**:
  - `clipart-category` / `group-clipart-categories`: `display_type == "dropdown"` -> `select`, `"text"` -> `radio`, default/`"image"` -> `image_choice`. Options are resolved from `clipart_categories[]` (using child categories by `parent_id` for `group-clipart-categories`), with `https://cdn.teeinblue.com/` thumbnails.
  - `text`: `textarea` when `form_input_type == "textarea"`, else `text`; preserves `max_length` and `form_placeholder`.
  - `photo`: `file` (`options=None`).
  - `additional-option`: `select` if `options` exist, else `checkbox`.
  - Any unknown layer type is recorded in `unexplored_paths` and sets `coverage = partial`; otherwise `coverage = complete_for_observed_scope`.
- **Deduplication, `repeat_by`, and `visible_when`**:
  - Layers sharing the same normalized `form_label` across templates or conditional branches are merged into a single `PersonalizationField`.
  - Labels with `#N` set `index = N` and `repeat_by = template` when a template chooser is present.
  - `visible_when` combines template membership (when a field appears in a strict subset of templates) and `dependency` rules (mapping controlling `layer-id` references to the controlling field `key`, option values, and `show_by_default: false`).
- **Evidence**: Each field and `personalization.has_personalization` emits an `EvidenceItem` pointing to the campaign JSON URL with `selector_or_json_path` prefixed by `teeinblue_campaign_json:`.
