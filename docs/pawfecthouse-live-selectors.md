# Pawfect House Live HTML & Personalization Findings

Observed against real pages captured on 2026-12-09 in `backend/tests/fixtures/pawfecthouse_live/`.

## Discovery & Collection Pages
- Product grid uses `ul.seekly-grid > li.seekly-card` (36 card nodes with 24 unique `/products/<handle>` URLs per collection page; header/footer/menu links are excluded).
- Card fields: `.seekly-card__link`, `.seekly-card__title`, `.seekly-card__sale` / `.seekly-card__price`, `.seekly-card__media img`, `.seekly-badge`.
- Pagination uses `<link rel="next" href="...">` in `<head>` (fallback to `a[rel="next"]` for synthetic fixtures).
- `/collections` index exposes collection links under `main a[href*="/collections/"]` (18 unique collections).

## Product Pages
- **JSON-LD**: Two identical `script[type="application/ld+json"]` `Product` blocks appear per page. Matching checks `offers.url` in addition to `url`, `@id`, and `mainEntityOfPage`, and deduplicates identical `Product` objects so duplicate blocks do not emit `ambiguous_json_ld`.
- **Reviews & Ratings**: Provided by Judge.me in `.jdgm-prev-badge` (`data-average-rating`, `data-number-of-reviews`).
- **Gallery**: Main product media lives in `.product_gallery .gallery-cell img` (excluding `.product_gallery_nav` thumbnail duplicates, banners, and recommendation widgets).
- **Description & Specs**: Full product description and specs (`Material`, `Thickness`, `Size`) live in `main .rte`.
- **Variants**: Exposed in `script#teeinblue-product-data` (`window.teeinblueCampaign.variantsById`) with Shopify variant IDs, titles, `option1`/`option2`/`option3`, SKUs, prices (cents), compare-at prices (cents), and availability.

## Personalization on Static HTML
- Captured product pages embed `script#teeinblue-product-data` (`window.teeinblueCampaign` with `isTeeInBlueProduct: true`, `productId`, `variantsById`, and shop-level UI `config`) and load `https://sdk.teeinblue.com/shopify/app-v1.js`.
- Theme markup also contains `.customily-preview-button` / `.pfh-customily-preview-button` styling classes for the preview modal button, while the active personalization engine is Teeinblue.
- **No per-product personalization option/field config is embedded in the static HTML**: Teeinblue fetches campaign options, conditional rules, and repeaters dynamically at runtime via JS.
- Therefore, static extraction sets `has_personalization=True`, `coverage=Coverage.NOT_ATTEMPTED`, `unexplored_paths=["dynamic_provider:teeinblue"]`, and emits a `personalization` diagnostic `dynamic_provider:teeinblue`. Full field/option extraction requires the Playwright browser runner (`CrawlLevel.PERSONALIZATION`).
