# POD Intelligence Studio — Phase 1: Market Intelligence & Crawler

> **Implementation handoff cho coding agent** · v1.0 · 09/12/2026  
> Ngôn ngữ tài liệu: tiếng Việt; tên entity, code, API và field dùng tiếng Anh.  
> Source đầu tiên: https://pawfecthouse.com/  
> Phạm vi: thu thập, chuẩn hóa, lưu trữ và kiểm tra dữ liệu sản phẩm thị trường; chưa tích hợp AI.

## 0. Chỉ dẫn trực tiếp cho coding agent

Đọc toàn bộ tài liệu này trước khi code. Đây là đặc tả triển khai, không phải yêu cầu chỉ tạo mockup giao diện hoặc viết lại kế hoạch.

1. Kiểm tra repo hiện tại, stack, cấu trúc, migration và các convention có sẵn. Nếu repo đã có nền tảng phù hợp, tái sử dụng thay vì tạo project thứ hai hoặc thay framework tùy ý.
2. Nếu repo trống, dùng stack mặc định ở mục 5. Triển khai theo milestone ở mục 15; mỗi milestone phải có code chạy được và test.
3. Bắt đầu bằng fixture offline, sau đó mới kiểm chứng selector bằng dữ liệu nguồn được phép. Không coi selector ứng viên, ví dụ JSON hoặc số liệu minh họa trong tài liệu là dữ liệu đã xác thực.
4. Không tự động chạy crawler trên Pawfect House khi chưa có quyền thu thập phù hợp. Mặc định live fetch bị khóa; không vượt CAPTCHA, đăng nhập, paywall, rate limit hoặc cơ chế hạn chế truy cập.
5. Không tích hợp Gemini, agent sáng tạo, model ảnh, supplier API, vector DB hoặc hệ thống fulfillment trong Phase 1. Chuẩn bị interface dữ liệu cho các phase sau, không xây các module giả vờ đã hoạt động.
6. Không hardcode secret, dữ liệu KPI, selector chưa xác minh hoặc giá trị thuộc tính không quan sát được. Không dùng fixture như dữ liệu thật trên UI.
7. Khi hoàn tất, cung cấp README hướng dẫn chạy local, migrations, fixtures, test, danh sách endpoint, báo cáo các phần đã kiểm chứng và blocker. Nếu chưa có quyền truy cập nguồn, hoàn thành luồng offline và ghi rõ live integration chưa xác thực.

## 1. Bối cảnh và mục tiêu nghiệp vụ

Công ty là doanh nghiệp e-commerce bán sản phẩm Personalized Print on Demand (POD). Nhà cung cấp sản xuất phôi, in/cắt/khắc theo quy cách; công ty sáng tạo concept, artwork, pattern, layout và cơ chế cá nhân hóa. Mục tiêu dài hạn là có hệ thống tự động nghiên cứu thị trường và đề xuất khoảng 100 ý tưởng chất lượng/ngày, không chỉ tạo 100 ảnh hoặc 100 tên sản phẩm.

Luồng dài hạn:

```mermaid
flowchart LR
    A[Market Discovery] --> B[Product Intelligence]
    B --> C[Market Scoring]
    B --> D[Supplier Blank Matching]
    C --> E[AI Creative Engine]
    D --> E
    E --> F[Artwork and Personalization Plan]
    F --> G[Mockup and QA]
    G --> H[Human Review and Design]
    H --> I[Listing and Sales]
    I --> C
```

Phase 1 chỉ tập trung vào **A và B**, lưu dữ liệu lịch sử để hỗ trợ C về sau. D–I là định hướng mở rộng. Không đánh đồng sản phẩm đối thủ với phôi vật lý hoặc idea do công ty tạo ra.

### 1.1. Ba nhóm người dùng tương lai

| Người dùng | Nhu cầu ở Phase 1 |
|---|---|
| Product researcher / Idea team | Xem sản phẩm, hình ảnh, tín hiệu thị trường, lọc niche/phôi, xem form personalized và nguồn gốc dữ liệu |
| Designer | Hiểu bố cục tham khảo, thông số vật lý, cơ chế tùy chỉnh và các hạn chế đã biết |
| Admin / kỹ thuật | Quản lý nguồn, job, lỗi extractor, dữ liệu thiếu, selector version và lịch chạy |

### 1.2. Định nghĩa thành công

- Thu thập được dữ liệu có cấu trúc từ một nguồn đầu tiên khi có quyền truy cập; pipeline offline phải hoạt động ngay cả khi live source chưa được duyệt.
- Mỗi sản phẩm có định danh ổn định, URL nguồn, thời điểm ghi nhận và bằng chứng cho thông tin quan trọng.
- Có gallery, mô tả, variant, thông số vật lý, tín hiệu thị trường và cấu trúc personalization ở mức quan sát được.
- Lịch sử snapshot không bị mất khi crawl lại; phát hiện trùng sản phẩm, phân biệt thiếu dữ liệu với giá trị bằng 0.
- UI hiển thị dữ liệu thật từ backend, cho phép nghiên cứu và kiểm tra chất lượng dữ liệu.
- Đầu ra đủ rõ để module matching và AI ở phase sau sử dụng mà không cần biết selector/HTML cụ thể của nguồn.

## 2. Phạm vi MVP và non-goals

| Ưu tiên | Phạm vi |
|---|---|
| P0 | Source registry, permission gate, collection discovery, URL queue, product extraction, JSON-LD/HTML, normalized schema, gallery metadata, physical specs, market snapshots, raw evidence, UI danh sách/chi tiết/job, fixture tests |
| P1 | Playwright rendered DOM, personalization fields cơ bản, nhánh phụ thuộc có giới hạn, ảnh/screenshot bằng chứng khi được phép, retry/scheduling nâng cao, export cho downstream |
| P2 — Phase sau | AI Vision enrichment, supplier catalog matching, market opportunity scoring, AI Creative Agent, image generation, template/asset generation, live preview của sản phẩm mới, doanh số nội bộ |

Không nằm trong MVP: sao chép artwork, tải toàn bộ asset nhân vật của đối thủ, tái tạo hệ thống live preview độc quyền, đặt hàng, thu thập dữ liệu người mua, tạo sản phẩm Shopify, chạy ads, tự động in sản phẩm. Không cần duyệt mọi tổ hợp customization; số tổ hợp có thể tăng theo cấp số nhân.

## 3. Source Pawfect House — thông tin đầu vào và giới hạn

### 3.1. URL tham chiếu để khảo sát khi được phép

| Mục đích | URL |
|---|---|
| Homepage | https://pawfecthouse.com/ |
| Collections | https://pawfecthouse.com/collections |
| Trending | https://pawfecthouse.com/collections/trending-products |
| Friendship | https://pawfecthouse.com/collections/friendship-gifts |
| Gifts for bestie | https://pawfecthouse.com/collections/gifts-for-bestie |
| Pet gifts | https://pawfecthouse.com/collections/national-pet-day-gifts |
| Acrylic family sample | https://pawfecthouse.com/products/custom-acrylic-ornament-personalized-christmas-birthday-gifts-for-family-dog-cat-lovers-little-moments-big-memories |
| Ceramic friendship sample (URL ứng viên, cần xác minh) | https://pawfecthouse.com/products/custom-no-one-will-ever-be-as-entertained-by-us-as-us-bestie-christmas-gifts-personalized-ceramic-ornament |

Các URL là tham chiếu từ quá trình thảo luận trước đó, không phải danh sách endpoint đã được test trong repo. Không hardcode số lượng collection hoặc số sản phẩm. Các đường dẫn có thể đổi hoặc redirect.

### 3.2. Quyền thu thập (blocking requirement cho live mode)

Theo khảo sát trước đó, điều khoản của nguồn có hạn chế crawling/scraping. Xem https://pawfecthouse.com/pages/terms-of-service và https://pawfecthouse.com/robots.txt khi đánh giá quyền truy cập. Robots.txt không thay thế sự cho phép của chủ nguồn. Công ty cần xác nhận phạm vi sử dụng dữ liệu, lưu ảnh/HTML và giới hạn request trước khi bật live mode.

`source.access_status = pending | approved | revoked` mặc định `pending`. `approved` cần người quản trị có quyền nhập căn cứ phê duyệt, scope, ngày hết hạn nếu có, giới hạn tốc độ và chính sách lưu trữ. Đây không phải cơ chế tự cấp quyền; cờ cấu hình không thay thế sự cho phép thực tế. Worker kiểm tra lại trước khi fetch, kể cả redirect, ảnh và browser request; khi quyền bị thu hồi phải dừng job. API/fixture offline được tách riêng. Không dùng proxy rotation, fingerprint evasion hoặc endpoint nội bộ trái phép.

### 3.3. Hai trường hợp nghiệp vụ minh họa từ ảnh người dùng đã gửi

**A. Family With Pets 2026 — Acrylic Ornament**

- Giá hiển thị trong ảnh: $22.99 USD; giá gạch $32.99; rating 4.97; review count 3.538; badge `5K+ bought in past month`. Đây là tín hiệu hiển thị, không phải doanh số kiểm toán hoặc dữ liệu live hiện tại.
- Size UI: 3.7, 4.5, 5.5 IN; chọn 2–10 thành viên, Human/Pet; Human có character type, age group (nhánh nam), màu da/tóc, kiểu tóc, râu, mắt, kính, mũ, áo/quần, tên.
- Hình ảnh có hiệu ứng 3D; không suy ra sản phẩm là tượng 3D thật. Đọc material/printing method/thickness từ mô tả hoặc bằng chứng kỹ thuật trước khi chuẩn hóa.
- Nhánh Pet và các nhánh khác chưa được khảo sát đầy đủ.

**B. Best Friends — Round Ceramic Ornament**

- Artwork: viền hoa lá, quote trên, nhóm bạn nữ quay lưng ở giữa, tên dưới; đây là quan sát hình ảnh tham khảo, chưa phải AI enrichment.
- Form quan sát được: số người 2–6, choose quote, màu da cho từng người, tên tối đa 12 ký tự theo ảnh chụp. Danh sách quote cụ thể và các tùy chọn khác chưa biết.
- Ceramic, hình tròn; kích thước khoảng 72 mm, độ dày khoảng 3 mm và kỹ thuật in được nhắc đến trong phân tích trước, cần kiểm chứng lại từ mô tả nguồn được phép trước khi nhập như dữ liệu xác nhận.

## 4. Kiến trúc pipeline

```mermaid
flowchart TD
    S[Source Registry and Access Gate] --> C[Collection Discovery]
    C --> Q[Product URL Queue]
    Q --> X[Static Extractor]
    X --> V[Validate and Normalize]
    X --> P{Deep crawl requested?}
    P -->|Yes and allowed| D[Rendered DOM Extractor]
    D --> V
    V --> DB[(PostgreSQL)]
    V --> O[(Object Storage)]
    DB --> API[Backend API]
    O --> API
    API --> UI[Research Dashboard]
    DB --> Q
```

Ba mức thu thập: 

| Level | Nội dung | Khi nào |
|---|---|---|
| L1 discovery | URL/canonical nếu có, title, thumbnail, price, collection, position, badge quan sát được | Quét collection ưu tiên |
| L2 detail | Full metadata, description, gallery, variants, rating/reviews, sales signals, specs | URL mới, ứng viên ưu tiên, dữ liệu cũ cần refresh |
| L3 personalization | Form đã render, các field, option metadata, điều kiện quan sát được, screenshot bằng chứng | Sản phẩm có personalized, có nhu cầu phân tích sâu; theo budget |

Sản phẩm thiếu field optional vẫn được lưu với trạng thái `partial`. Chỉ `failed` khi lỗi không thể tạo/duy trì bản ghi đáng tin cậy (ví dụ không có identity). Không chạy browser cho toàn bộ L1/L2. Không giả định mỗi ngày crawl được 3.000 sản phẩm; thông lượng phải dựa trên quyền, giới hạn nguồn và benchmark thực tế.

## 5. Stack và cấu trúc repo mặc định

Nếu repo đã có stack ổn định, ưu tiên giữ nguyên. Nếu greenfield:

| Component | Stack đề xuất |
|---|---|
| Backend / crawler | Python 3.12+, FastAPI, HTTPX, BeautifulSoup hoặc selectolax, Pydantic v2 |
| Database | PostgreSQL, SQLAlchemy 2.x, Alembic |
| Worker / queue | PostgreSQL job queue cho MVP (`FOR UPDATE SKIP LOCKED`, lease, retry); chưa cần Redis/Temporal |
| Browser | Playwright Chromium, chỉ L3 và fallback được phép |
| File storage | Interface `ObjectStore`; local filesystem trong dev, S3-compatible/MinIO nếu cần deployment |
| Frontend | Next.js, TypeScript, Tailwind CSS, shadcn/ui hoặc component library có sẵn |
| Tests | pytest, HTTP fixture/mock, Playwright fixture local, frontend component/E2E smoke tests |
| Deployment | Docker Compose; tách API và worker process; DB volume; log có cấu trúc |

Không bắt buộc microservices. Một modular monolith + worker là đủ.

```text
pod-intelligence/
  backend/
    app/
      api/                 # routes, dependencies, pagination, auth
      core/                # settings, logging, access gate
      crawlers/
        base/              # SourceAdapter, Fetcher, contracts
        sources/
          pawfecthouse/
            adapter.py
            collection.py
            product.py
            personalization.py
            selectors.yaml
        pipeline/          # normalize, validate, deduplicate, persist
      jobs/                # queue, worker, scheduler, retry
      models/              # SQLAlchemy entities
      schemas/             # Pydantic contracts
      repositories/
      storage/             # ObjectStore interface and implementations
    migrations/
    tests/fixtures/
    tests/unit/
    tests/integration/
  frontend/
    app/
    components/
    lib/api/
  docs/
  docker-compose.yml
  .env.example
  README.md
```

## 6. Extraction strategy — không phụ thuộc duy nhất HTML selector

Ưu tiên theo mức độ đáng tin và quyền sử dụng:

1. API/feed có cấu trúc được cấp phép; nếu có Shopify storefront Ajax product JSON thì khảo sát đúng phạm vi quyền.
2. JSON-LD, metadata SEO, dữ liệu cấu trúc nhúng trong trang công khai được phép sử dụng.
3. HTML selector đối với giá, gallery, badge, description, spec, collection và form hiển thị.
4. Rendered DOM cho nội dung động; dùng Playwright locator theo role, label, stable attributes trước CSS phụ thuộc theme.
5. Screenshot chỉ khi cần bằng chứng hoặc UI không thể biểu diễn chính xác bằng text, có quyền lưu trữ.

Shopify có tài liệu về Ajax Product API tại https://shopify.dev/docs/api/ajax/reference/product (`/{locale}/products/{product-handle}.js`). Đây là tham chiếu kỹ thuật, **chưa xác nhận endpoint Pawfect House hoạt động hoặc được phép thu thập**. `products.json`, `sitemap.xml`, JSON-LD và các endpoint khác cần kiểm tra thực tế, không mặc định hoạt động. Không dựa vào API riêng không công khai.

### 6.1. Selector registry

Các selector sau là ứng viên chuẩn HTML, không phải selector Pawfect House đã kiểm thử. `verified: false` phải giữ nguyên cho đến khi có fixture đại diện hoặc xác minh live được phép. Ưu tiên scope vào product container sau khi đã xác định đúng root, tránh lấy recommendation/footer hoặc nhiều h1 không liên quan.

```yaml
source: pawfecthouse
version: 0.1.0
verified: false
collection:
  product_links: ['a[href*="/products/"]']
  collection_links: ['a[href*="/collections/"]']
  next_page: ['a[rel="next"]']
product:
  canonical: ['link[rel="canonical"]']
  title: ['h1', 'meta[property="og:title"]']
  json_ld: ['script[type="application/ld+json"]']
  og_image: ['meta[property="og:image"]']
  meta_description: ['meta[name="description"]']
  gallery_root: []     # TODO: verify with representative fixture
  price: []
  compare_at_price: []
  description_root: []
  rating: []
  review_count: []
  sales_badges: []
personalization:
  form_root: []        # TODO: verify, do not scan entire checkout/page
  field_groups: []
  native_controls: ['select', 'input[type="radio"]', 'input[type="text"]', 'input[type="file"]']
  custom_controls: ['[role="radio"]', '[role="combobox"]']
```

Mỗi extraction rule cần định nghĩa extraction mode (`text`, `attr`, `json`, `html`), attribute nếu có, scope, fallback, expected cardinality và evidence. Không dùng một `img` selector toàn trang để xác định gallery. Xử lý nhiều JSON-LD block, mảng và `@graph`, chọn `Product` phù hợp canonical/identity; tránh chọn product đề xuất.

### 6.2. Source adapter contract

```python
class SourceAdapter(Protocol):
    async def discover(self, collection_url: str, cursor: str | None) -> DiscoveryPage: ...
    async def extract_product(self, product_url: str) -> ExtractedProduct: ...
    async def extract_personalization(self, product_url: str, budget: DeepCrawlBudget) -> PersonalizationSchema: ...
```

Adapter chỉ extract dữ liệu gốc và mapping theo source; normalizer, persistence, policy, queue, retry dùng chung. Mọi network call đi qua `Fetcher` hoặc browser policy tương đương; không có đường tắt bỏ qua access gate. URL chỉ chấp nhận HTTPS/HTTP được cấu hình, host allowlist, chặn địa chỉ private/loopback/metadata, kiểm tra redirect và giới hạn response size (SSRF defense). Chỉ dùng host CDN được phê duyệt cho ảnh.

### 6.3. Discovery

- Seed collection thủ công; phát hiện collection con từ nguồn được phép. Không quét domain tùy ý. Phân trang dựa trên link/cursor thực tế, không tự suy ra page size.
- Normalize URL: giữ query có ý nghĩa về locale/variant khi cần context; bỏ tracking param; không gộp các sản phẩm chỉ vì title giống nhau.
- Lưu `collection_id`, `position`, `page`, `sort_order`, `captured_at`, market context. Một sản phẩm có nhiều collection membership.
- Stop khi không có next cursor, hết budget, cursor lặp, access bị thu hồi hoặc nguồn trả hạn chế.

### 6.4. Detail extraction và validation

- Merge field theo priority và evidence, giữ raw values; không ghi đè field đã xác nhận bằng dữ liệu null do lỗi parser.
- Parse price bằng Decimal, giữ currency ISO 4217; hiểu locale và tách giá hiển thị khỏi giá từng variant. Không tự quy đổi tỷ giá.
- Phân biệt `review_count`, `rating_count`, `rating_value`, phạm vi product/store/unknown. Không suy ra doanh số từ review.
- Description lưu text chuẩn hóa và bản gốc được phép; nếu cần HTML hiển thị, sanitize ở server/UI. Giữ variant SKU, title, size, options, availability nếu thực sự có.
- Tách thông số kỹ thuật từ mô tả bằng parser/rule đơn giản; nếu không có bằng chứng, để null, không phỏng đoán material/shape từ title mơ hồ.
- Lưu selector/parser version và lỗi từng field để phát hiện drift. Khi tỷ lệ missing tăng, tạo cảnh báo; không tự động coi dữ liệu cũ là mới.

## 7. Data contracts — đầu ra cần thiết

### 7.1. Product identity và market context

| Field | Type / note |
|---|---|
| `id`, `source_id` | UUID nội bộ, FK |
| `external_product_id` | string nullable, stable ID nếu có |
| `canonical_url`, `source_url`, `handle` | URL/slug, canonical làm fallback identity |
| `title`, `description_text`, `description_raw_ref` | text, raw reference optional |
| `vendor`, `source_product_type`, `tags` | nullable, tags array |
| `published_at`, `first_seen_at`, `last_seen_at` | timestamptz UTC; published nullable |
| `extraction_status` | discovered / partial / complete / failed |
| `market_context` | country, locale, currency, variant context; unknown nullable |
| `data_origin` | fixture / authorized_live / authorized_import |

### 7.2. Market snapshots

`price`, `compare_at_price`, `currency`, `available`, `rating_value`, `review_count`, `rating_count`, `rating_scope`, `badges`, `sales_signals`, `captured_at`, `market_context`, `crawl_run_id`, `evidence_ids`.

Một tín hiệu `5K+ bought in past month` nên lưu dạng:

```json
{
  "type": "displayed_purchase_claim",
  "raw_text": "5K+ bought in past month",
  "lower_bound": 5000,
  "exact_count": null,
  "period_days": 30,
  "scope": "unknown",
  "verification": "source_displayed_claim",
  "evidence_id": null
}
```

`period_days: 30` là cách chuẩn hóa gần đúng từ cụm “past month”, vẫn giữ nguyên raw text. Không sử dụng `lower_bound` như doanh số chính xác. Badge trending, bestseller position, review delta và claim là các tín hiệu riêng. Snapshot khác ngày hoặc run/context hợp lệ phải được lưu; retry cùng run không tạo bản ghi lặp. Thay đổi giữa các snapshot chỉ so sánh khi market/variant/rating scope tương thích.

### 7.3. Physical specification — dùng cho Supplier Matching

| Field | Type / ví dụ |
|---|---|
| `product_type` | ornament, mug, plaque, blanket, t_shirt, unknown |
| `material` | ceramic, acrylic, wood, fabric, unknown |
| `shape` | circle, rectangle, heart, custom, unknown |
| `shape_mode` | fixed / custom / unknown |
| `width_mm`, `height_mm`, `diameter_mm`, `thickness_mm` | Decimal nullable |
| `size_variants` | array kích thước với raw label và đơn vị |
| `print_technology`, `print_sides` | string/int nullable |
| `has_hanging_hole`, `is_faux_3d` | boolean nullable |
| `description_raw`, `specification_raw` | text/reference |
| `field_evidence` | mapping field → evidence + observed/inferred + confidence nếu có |

Đơn vị chuẩn mm; lưu giá trị nguyên gốc và nguồn. Nếu nguồn ghi cả inch và cm nhưng làm tròn khác nhau, giữ cả hai và ghi warning thay vì giả vờ chúng giống hoàn toàn. `printable_area`, `bleed`, `safe_area`, `min_dpi` **không tự suy ra từ kích thước thành phẩm**; đó là thông số kỹ thuật của supplier sẽ bổ sung về sau. Phase 1 không có supplier đã match.

### 7.4. Gallery & image metadata

Mỗi ảnh: `id`, `product_id`, `source_url`, `position`, `alt_text`, `width`, `height`, `mime_type`, `byte_size`, `sha256`, `phash` (optional), `storage_key` (nullable), `image_role`, `download_status`, `captured_at`, `evidence_id`.

`image_role`: hero / lifestyle / size_chart / customization_example / physical_detail / unknown. Lấy `hero` từ metadata/position có căn cứ; các role khác có thể để unknown cho Vision về sau. Không lấy ảnh banner, icon, recommendation làm gallery. Lưu URL gốc; resolve relative URL, `srcset`, lazy loading theo fixture đã kiểm chứng; không tự sửa query CDN để ép tải bản lớn.

Nếu được phép tải ảnh: giới hạn số lượng/kích thước, kiểm tra MIME bằng nội dung, timeout, hash SHA256 dedup blob, pHash tùy chọn, tạo thumbnail riêng, không làm thay đổi file gốc. Chặn ảnh quá lớn/decompression bomb. Nếu không được phép lưu, metadata-only và UI hiển thị placeholder/link nguồn phù hợp; không proxy/hotlink trái chính sách. Không tải toàn bộ option assets của đối thủ. Ảnh tham khảo chỉ dùng nghiên cứu nội bộ, không làm artwork thương mại.

### 7.5. Personalization schema — dùng cho Creative Agent

Phân biệt variant mua hàng (size/material) và personalization (name/character/quote). Cần model được field có điều kiện và lặp theo số thành viên, không chỉ flat list.

```json
{
  "schema_version": 1,
  "has_personalization": true,
  "has_live_preview": true,
  "coverage": "partial",
  "fields": [
    {
      "key": "people_count",
      "label_raw": "Choose Number Of People",
      "type": "image_radio",
      "required": true,
      "options": [2, 3, 4, 5, 6],
      "default_value": null,
      "repeat_by": null,
      "visible_when": null
    },
    {
      "key": "quote",
      "label_raw": "Choose Quote",
      "type": "select",
      "required": true,
      "options": null,
      "options_status": "not_observed"
    },
    {
      "key": "person.skin_color",
      "label_raw": "Choose Woman's Skin Color #1",
      "type": "color_swatch",
      "repeat_by": "people_count",
      "options": null,
      "options_status": "partial"
    },
    {
      "key": "person.name",
      "label_raw": "Enter Name #1",
      "type": "text",
      "max_length": 12,
      "repeat_by": "people_count",
      "required": true
    }
  ],
  "observed_paths": [],
  "unexplored_paths": ["quote_options", "other_person_fields"],
  "evidence_ids": []
}
```

Ví dụ chuẩn hóa từ ảnh người dùng, không phải config nội bộ lấy từ Pawfect House. `options` null nghĩa là chưa biết; array rỗng nghĩa là đã quan sát không có option. Option object trong production nên có `value_raw`, `label_raw`, `position`, `thumbnail_ref` (nếu được phép), `selected`, `evidence_id`. Field có `field_id`, `parent_group`, `index`, `constraints`, `observed_in_path`, `default_value`, `visible_when`, `repeat_by`. Điều kiện visibility là observation từ path đã kiểm tra, không khẳng định đầy đủ logic nội bộ.

### 7.6. Evidence & provenance

Mỗi evidence: `id`, `source_id`, `product_id?`, `crawl_run_id`, `url`, `captured_at`, `method` (`json_ld`, `html`, `rendered_dom`, `authorized_import`, `fixture`, `derived_rule`), `selector_or_json_path`, `raw_excerpt` (giới hạn độ dài), `raw_document_id?`, `parser_version`, `data_origin`.

Lưu raw document tách khỏi normalized: type, content hash, storage key, HTTP status, fetch timestamp, content type, retention metadata. Không lưu cookies, authorization headers, session token, dữ liệu người mua hoặc nội dung cá nhân không cần thiết. TTL và quyền truy cập raw/ảnh phải cấu hình theo policy nguồn. Nếu không được phép lưu raw, lưu bằng chứng tối thiểu theo phạm vi cho phép.

### 7.7. Handoff contract cho AI và catalog (chưa tích hợp)

Một product research export versioned có dạng:

```json
{
  "schema_version": "1.0",
  "product_id": "internal-uuid",
  "source": {"domain": "pawfecthouse.com", "url": "https://example.invalid/product", "data_origin": "fixture"},
  "title": "Example personalized round ornament",
  "description_text": "Example fixture description",
  "collections": [],
  "market_snapshot": null,
  "physical_spec": {"product_type": "ornament", "material": "ceramic", "shape": "circle", "diameter_mm": null, "field_evidence": {}},
  "images": [],
  "personalization": null,
  "ai_analysis": null,
  "supplier_matches": [],
  "quality": {"status": "partial", "missing_fields": ["diameter_mm", "personalization"]},
  "evidence_refs": []
}
```

Module catalog tương lai nhận `physical_spec`, variants, description, ảnh có quyền và evidence. Module AI Vision tương lai nhận title, description, hero + size chart + customization example được chọn (thường 2–4 ảnh), personalization schema, market signals, collections. Agent sáng tạo sẽ nhận thêm supplier spec đã xác nhận, không chỉ ảnh đối thủ. Phase 1 tuyệt đối không điền niche/style/pattern/selling angle giả bằng LLM hoặc dữ liệu hardcode; các field này nằm trong `ai_analysis` tương lai.

## 8. Database design

Dùng PostgreSQL, UUID PK, FK, timestamptz UTC, migrations. JSONB cho schema tùy biến/evidence metadata; không nhét toàn bộ product vào một cột JSON duy nhất. Các field lọc/sort cần column/index riêng.

| Table | Core fields và constraints |
|---|---|
| `sources` | domain unique, config JSONB, access_status, permission_ref, permission_scope, approved_by, expires_at, rate_limit, retention_policy |
| `collections` | source_id FK, canonical_url, title, last_seen_at; unique(source_id, canonical_url) |
| `market_products` | source_id, external_product_id nullable, canonical_url, title, description, status, origin, timestamps; unique(source_id, canonical_url); unique partial(source_id, external_product_id) when not null |
| `product_collections` | product_id, collection_id, first_seen_at, last_seen_at; composite PK |
| `collection_observations` | product_id, collection_id, crawl_run_id, position, page/cursor, sort_order, market_context, captured_at |
| `product_variants` | product_id, external_variant_id nullable, stable variant_key, sku, options JSONB, price, currency, available; unique(product_id, variant_key) |
| `product_snapshots` | product_id, crawl_run_id, context_key, price, compare_at_price, currency, rating, review_count, rating_scope, signals JSONB, captured_at; unique(product_id, crawl_run_id, context_key) |
| `product_specs` | product_id unique, normalized physical fields, raw values, evidence map, parser_version, updated_at |
| `product_images` | product_id, source_url, position, role, storage_key nullable, hash, metadata JSONB; unique(product_id, source_url) |
| `personalization_configs` | product_id, version, schema JSONB, coverage, evidence, captured_at, content_hash; unique(product_id, version) |
| `raw_documents` | source_id, crawl_run_id, URL, document_type, content hash, storage_key, captured_at, retention_until |
| `source_evidence` | source_id, product_id nullable, run_id, raw_document_id nullable, method, locator, excerpt, parser_version, captured_at |
| `crawl_runs` | source_id, level, trigger, origin, status, counters JSONB, started_at, finished_at, policy_version |
| `crawl_jobs` | run_id, job_type, target_url, dedup_key unique, state, attempt, max_attempts, available_at, lease_until, last_error, priority |

Future `product_ai_analysis` and `supplier_matches` are documented interfaces only; create migrations when their phase starts unless existing architecture already has them. Review labels/notes can be a simple optional table if UI requires persistent review state; do not conflate them with extraction status.

Indexes: product(source_id, extraction_status), product(last_seen_at), specs(product_type, material, shape), snapshots(product_id, captured_at DESC), jobs(state, available_at, priority), images(sha256). Add search using PostgreSQL full-text/trigram when necessary, no vector database yet.

Dedup rules: prefer stable external ID within source; fallback canonical URL. Resolve ID/URL conflicts transactionally; flag ambiguous merges instead of silent overwrite. Same title across sources is not identity. Store alias/redirect when useful. Market snapshot idempotency by run and context; normalized detail update does not delete history. Use a canonical context key including country/locale/currency/variant; explicit unknown when absent.

## 9. Deep personalization extraction (P1)

1. Fetch detail and check access scope for rendered browser. Use browser context with stable locale/market settings where supported.
2. Wait for known form root / configured sentinel with bounded timeout; `Loading customization options` or missing selector is not evidence of no personalization. No arbitrary sleep loops.
3. Read labels, required flags, selected/default state, max length, native/custom controls. Never submit cart or order, never fill real customer names, upload user photos or enter checkout.
4. Explore small allowlisted branches (example: member_count min/max, Human/Pet, Man/Woman), only if UI supports safe non-submitting changes. Record action path, visible fields, changes and evidence. Restore context or open fresh page per branch when needed.
5. Bound traversal by max depth, max interaction count, max branches and timeout. Detect repeated field signatures to avoid enumerating all hair/skin/hat combinations.
6. Capture screenshot only when permitted and valuable. Store evidence path; if permissions do not allow screenshot, use structured observations only.
7. Mark `coverage = not_attempted | partial | complete_for_observed_scope | failed`. Do not claim full customization coverage based on one path.

Suggested dev fixture budgets: max 3 branch levels, 15 interactions, 60s/page; adjust for authorized source. P0 may return `not_attempted` and remain valid.

## 10. Worker, scheduling và vận hành

Job lifecycle: `queued → running → succeeded | partial | retry_wait | failed | blocked | canceled`. Run lifecycle: `queued → running → succeeded | partial | failed | blocked | canceled`. Use lease with heartbeat; expired lease recoverable; idempotent writes. Stop/cancel should prevent new fetches and let in-flight work finish safely or close context.

- Start worker with conservative concurrency 1 per source until approved policy defines otherwise. Per-host rate limit and request budgets; respect `Retry-After`.
- Retry network timeout, 429, selected 5xx with bounded exponential backoff/jitter. Do not retry 401/403/CAPTCHA/policy errors aggressively; block source/run and surface reason. 404 may mark unavailable/stale after verification, not delete historical data.
- Scheduler supports disabled by default and authorized manual runs. Store schedule/timezone `Asia/Ho_Chi_Minh` or user-configured; actual timestamps UTC. Daily refresh priorities based on freshness and product relevance; do not schedule collection + detail jobs redundantly.
- Logs include run_id, job_id, source, extraction level, timing, error code; redact secrets and sensitive query strings. Metrics: discovered, deduped, extracted, partial, blocked, failures, image status, selector missing rate, queue backlog.
- No promises about throughput. After authorization, run a small acceptance batch and tune budgets based on real response time and limits.

Example local env (values illustrative):

```dotenv
APP_ENV=development
DATABASE_URL=postgresql+psycopg://pod:pod@db:5432/pod
OBJECT_STORAGE_BACKEND=local
OBJECT_STORAGE_PATH=/data/objects
CRAWL_LIVE_ENABLED=false
CRAWL_DEFAULT_CONCURRENCY=1
CRAWL_SCHEDULER_ENABLED=false
CRAWL_MAX_ATTEMPTS=3
APP_TIMEZONE=Asia/Ho_Chi_Minh
```

Production secrets must be injected securely. API/worker must not trust a client request to bypass source policy. Basic RBAC: researcher read/export permitted records; admin configure sources and jobs. Local-only demo mode clearly labeled, no unauthenticated production admin endpoints.

## 11. Internal API specification

Prefix `/api/v1`. OpenAPI generated from typed schemas. All timestamps ISO 8601 UTC, UUID internal IDs, money decimal string. Responses include pagination and origin; expose explicit nulls. Use consistent error envelope `{code, message, details, request_id}`. Return 403 for permission denial, 422 invalid config, 409 conflicting jobs where applicable. No arbitrary URL fetching endpoint.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/sources` | List source, authorization status, latest run |
| GET | `/sources/{id}` | Source config and access policy summary |
| PATCH | `/sources/{id}` | Admin update allowed config; permission change audited separately |
| GET | `/collections?source_id=...` | List collections and product count |
| POST | `/crawl-runs` | Create authorized run or offline fixture run |
| GET | `/crawl-runs` | Run list, counters, filters |
| GET | `/crawl-runs/{id}` | Run detail, progress, errors |
| POST | `/crawl-runs/{id}/cancel` | Cancel pending work |
| POST | `/crawl-jobs/{id}/retry` | Retry eligible job, respecting policy |
| GET | `/products` | Filter/search/paginate normalized products |
| GET | `/products/{id}` | Product detail + latest market snapshot + spec |
| GET | `/products/{id}/snapshots` | Historical data, filter by market/variant context |
| GET | `/products/{id}/images` | Authorized gallery metadata and thumbnail references |
| GET | `/products/{id}/personalization` | Latest observed schema and coverage |
| GET | `/products/{id}/evidence` | Evidence per field, authorized raw refs |
| GET | `/products/{id}/export` | Versioned research export from section 7.7 |
| GET | `/dashboard/summary` | Aggregated counts, run state, missing fields |
| GET | `/health` | Liveness/readiness without secrets |

`GET /products` parameters: `source_id`, `collection_id`, `q`, `product_type`, `material`, `shape`, `has_personalization` (true/false/unknown), `extraction_status`, `data_origin`, `sort` (`last_seen_desc`, `first_seen_desc`, `review_count_desc`, `price_asc`, `title_asc`), `limit` default 25 max 100, `cursor`. Sort price only with compatible currencies or explicit currency filter; null last. Stable tie-break by ID. Do not offer “best seller” sorting from fabricated score; show signal-based ordering with source/scope caveat.

Example run request (offline, safe by default):

```json
{
  "source_id": "source-uuid",
  "mode": "fixture",
  "levels": ["discovery", "detail"],
  "collection_ids": [],
  "limits": {"max_products": 20, "max_pages": 2},
  "fixture_set": "pawfecthouse-demo"
}
```

Live mode requires approved scope, global live enabled, server-side policy verification and validated targets. `202 Accepted` returns run ID and queued state only, not a fabricated success. Do not expose raw filesystem paths. Signed URLs or authenticated file serving must honor retention and access policy.

## 12. UI/UX requirements

### 12.1. Product philosophy

Đây là công cụ nội bộ cho team Idea/Research, không phải chatbot hoặc dashboard kỹ thuật thuần túy. Hình ảnh sản phẩm là trọng tâm, nhưng mọi dữ liệu phải truy được về nguồn. UI tiếng Việt hoặc ngôn ngữ theo repo; tên sản phẩm/quote gốc giữ tiếng Anh. Desktop-first (1280–1440px), responsive tablet/mobile. Clean, neutral palette, bố cục rõ ràng, khoảng trắng vừa đủ, font dễ đọc. Trạng thái màu dùng có ý nghĩa: xanh cho đã quan sát/đạt, vàng cho partial/thiếu, đỏ cho lỗi/blocked. Không dùng badge trang trí mọi nơi.

Navigation MVP:

```text
POD Intelligence Studio
  Overview
  Market Products
  Collections
  Sources
  Crawl Runs
  Settings (admin)
```

Không tạo menu AI Ideas / Creative Studio / Supplier Catalog hoạt động giả; chỉ thêm khi phase tương ứng được triển khai. Không có nút bấm vô tác dụng.

### 12.2. Overview `/`

KPI cards lấy từ backend: tổng sản phẩm unique, mới phát hiện trong khoảng chọn, detail complete/partial, personalization observed, job lỗi/blocked. Tách số liệu fixture/live; mặc định hiển thị rõ “Demo / fixture” khi chưa có live data. Hiển thị lần cập nhật gần nhất, source status, pipeline progress, lỗi cần xử lý. Có link drill-down vào filter tương ứng. Không gắn chart tăng trưởng nếu chưa có lịch sử.

### 12.3. Market Products `/products`

- Default visual grid (4 card/row trên desktop rộng, responsive 2–3 hoặc 1 trên màn nhỏ), toggle table để xử lý nhiều record. Ảnh ratio 1:1, giữ nguyên aspect ratio; thumbnail fallback khi thiếu ảnh.
- Card: ảnh hero, title tối đa 2–3 dòng, source, product type, material, giá + currency, rating/review count, sales claim raw nếu có, trạng thái extraction/personalization, last seen. Click vào card mở detail; link source mở đúng URL gốc.
- Filter/search: source, collection, product type, material, shape, personalization, status, origin; search title/description; sort theo API; URL query giữ filter khi back.
- Khi không có dữ liệu: hướng dẫn import fixture/chạy job được phép. Khi lỗi: thông báo cụ thể và retry, không thay bằng số mẫu. Skeleton/loading, empty state, accessible keyboard focus và pagination.
- Không hiển thị claim bán hàng thành doanh số xác nhận. `null` hiển thị “Chưa thu thập”, 0 hiển thị 0. Không trộn ảnh không liên quan vào gallery.

Wireframe desktop (layout direction, không phải ảnh UI đã triển khai):

```text
┌─────────────────────────────────────────────────────────────────────┐
│ POD Intelligence    Market Products                  Source: All   │
├─────────────┬───────────────────────────────────────────────────────┤
│ Overview    │ [Search...] [Type] [Material] [Status] [Grid / Table]│
│ Products *  │  Results: actual count                 Sort: Recent  │
│ Collections │ ┌───────────┐ ┌───────────┐ ┌───────────┐             │
│ Sources     │ │ Hero image│ │ Hero image│ │ Hero image│             │
│ Crawl Runs  │ │ Title     │ │ Title     │ │ Title     │             │
│ Settings    │ │ Spec/Price│ │ Spec/Price│ │ Spec/Price│             │
│             │ │ Signals   │ │ Signals   │ │ Signals   │             │
│             │ │ Coverage  │ │ Coverage  │ │ Coverage  │             │
│             │ └───────────┘ └───────────┘ └───────────┘             │
│             │                               [Previous] [Next]     │
└─────────────┴───────────────────────────────────────────────────────┘
```

### 12.4. Product Detail Inspector `/products/[id]`

Header: hero thumbnail, title gốc, source, canonical URL, origin, first/last seen, extraction status, export JSON. Tabs:

| Tab | Nội dung |
|---|---|
| Overview | Gallery preview, product info, collections, description, latest market context |
| Physical Specs | Bảng thuộc tính vật lý, raw unit/normalized unit, evidence link, missing/conflict indicators |
| Images | Gallery đầy đủ, position, role, dimensions, download status; zoom nếu được phép |
| Personalization | Tree các group/field, type, option count, required, constraints, dependency, observed/unexplored paths |
| Market History | Snapshot table và chart chỉ khi đủ điểm dữ liệu cùng context; raw sales claims và badge |
| Evidence / Raw | Field-level source, extraction method, selector/JSON path, timestamp, raw excerpt, parser version; admin access raw full nếu có |

UX personalization: tree accordion theo group (Person #N, Human, Pet), hiển thị “chưa quan sát” cho branch thiếu. Không cần dựng live preview của đối thủ. Đây là data inspector chứ không phải storefront clone.

UX physical specs: chú thích thông số đối thủ chỉ dùng để tìm phôi, không phải quy cách in của supplier. Field nào inferred phải ghi rõ; field unknown không tự điền. UX evidence: click field có thể mở evidence tương ứng ở drawer hoặc tab, không bắt nhân viên đọc raw HTML.

### 12.5. Sources & Crawl Runs

Sources: domain, mode, authorization state, scope, selector version, latest success, last error. Admin được cấu hình seed collection, budget, lịch chạy và retention theo quyền đã có. Live action bị disable khi pending/revoked, hiện lý do và hướng dẫn cấu hình; không có nút bypass.

Crawl Runs: list run ID, source, start/end, level, mode, status, discovered/extracted/partial/failed counts, progress theo job thực tế. Detail show per-stage/job errors, attempts, target URL, selector diagnostics; cancel/retry có xác nhận và permission gate. Lọc errors để debug selector drift. Không dùng progress phần trăm giả nếu chưa biết tổng số job; hiển thị count và indeterminate state.

### 12.6. Future UI handoff

Sau Phase 1, Idea Detail có thể trình bày 3 cột: Market Reference → Supplier Blank → Original AI Concept, kèm market evidence, artwork direction, personalization, production readiness, design brief. Dữ liệu Phase 1 phải hỗ trợ màn hình này mà chưa cần xây trước màn hình hoặc chạy model.

## 13. Testing strategy và data fixtures

Tạo fixtures synthetic có cấu trúc tương tự hai ví dụ trên; nếu có HTML được phép sử dụng, thêm fixture đã làm sạch và ghi nguồn/permission. Tất cả fixture có `data_origin=fixture`, không trộn vào dashboard live. Không dùng network trong unit tests.

| Fixture / test | Expected result |
|---|---|
| Collection 2 trang, URL có tracking và trùng nhiều collection | 1 product identity, nhiều membership, pagination kết thúc đúng |
| JSON-LD Product object/array/@graph + recommendation | Chọn product chính, giữ title/price/ảnh đúng scope |
| HTML fallback và missing selector | Extract field quan sát được; partial + diagnostics, không crash |
| Giá `$22.99`, currency khác, review `3,538`, `5K+` | Decimal/locale đúng, raw claim lưu riêng, không suy ra exact sales |
| Specs inch/cm, số làm tròn không nhất quán | Normalization mm, giữ raw và warning |
| Hero/gallery/lazy image + banner | Gallery đúng scope, order đúng, dedup, không lấy banner |
| Invalid MIME, oversized file, unapproved image host | Reject an toàn, ghi lỗi, không fetch ngoài scope |
| Form static/dynamic, delayed load, count 2–6, conditional Human/Pet | Schema fields, paths và coverage đúng; không enumerate mọi tổ hợp |
| Hai snapshot khác run | Lưu cả hai; latest query đúng; retry cùng run idempotent |
| Source pending/revoked, redirect ngoài allowlist, private URL | Không gửi network request hoặc dừng ngay; status blocked |
| 429/5xx/timeout, 403, worker crash | Backoff đúng, không retry bypass, lease recovery/idempotency |
| API filters/pagination/export | Stable ordering, không bỏ/trùng bản ghi, schema version + provenance |
| UI fixture/live/empty/error/partial | Label đúng, click/filter/tab thật hoạt động, không KPI giả |

Test quan trọng cho P0: permission gate phải có test chứng minh HTTP client không được gọi khi live chưa được phép. Test L3 chạy trên local fixture page, không tương tác storefront thực trong CI. Mock browser network hoặc chặn external requests.

## 14. Acceptance criteria / Definition of Done

### P0

- [ ] `docker compose up` (hoặc lệnh theo repo hiện tại) khởi động được API, worker, database, frontend; migration chạy thành công.
- [ ] Seed source và fixture offline; chạy discovery/detail end-to-end qua API/worker, không cần Internet/API key.
- [ ] Có tối thiểu 2 loại product fixture (ceramic và acrylic) + pagination/dedup/missing field fixture.
- [ ] Canonical identity, collection many-to-many, title/description, variants, gallery, specs, market signals và snapshot được persist đúng.
- [ ] Raw/normalized và provenance tách rõ; dữ liệu chưa biết là null; source claims không biến thành doanh số xác nhận.
- [ ] Crawl lại idempotent trong cùng run, khác run giữ history; lỗi job hiển thị rõ, retry bounded.
- [ ] Live mode mặc định disabled, access gate và SSRF protection có tests, không có đường tắt thông qua frontend.
- [ ] Overview, Market Products, Product Inspector, Sources, Crawl Runs sử dụng API thật; UI có filter, pagination, empty/loading/error states, fixture labels.
- [ ] Export JSON versioned đủ identity/spec/market/images/personalization/evidence cho downstream, không giả định AI đã chạy.
- [ ] Unit/integration tests chạy được; README, `.env.example`, migrations, source/selector verification report đầy đủ.

### P1

- [ ] Rendered DOM extractor hoạt động trên local test fixture có form động; có bounded traversal và coverage.
- [ ] Job/image/screenshot policy và retention được áp dụng; screenshot không cần thiết thì không lưu.
- [ ] UI Personalization Tree và Evidence drawer hiển thị observation/unknown/partial rõ ràng.
- [ ] Scheduler có enable/disable, timezone, budget, cancel và retry an toàn.
- [ ] Nếu đã có quyền source: thử một batch nhỏ được phép (ví dụ 5–10 sản phẩm đại diện), xác minh từng field bằng tay, ghi rõ selector/version và lỗi. Nếu chưa có quyền: live acceptance bị blocked, không tuyên bố crawler Pawfect House đã kiểm chứng.

### Chỉ số đánh giá thử nghiệm sau khi có dữ liệu hợp lệ

- Identity accuracy, gallery precision, specification accuracy, personalization field coverage, missing-field rate, duplicate rate, job failure rate, thời gian xử lý mỗi cấp và chi phí storage.
- Mục tiêu khởi tạo đề xuất: 100% fixture deterministic tests pass; kiểm tra thủ công toàn bộ batch nhỏ trước khi mở rộng. Không đặt phần trăm accuracy live nếu chưa có ground truth.
- Không lấy số lượng sản phẩm crawl được làm tiêu chí duy nhất; chất lượng dữ liệu và khả năng downstream sử dụng quan trọng hơn.

## 15. Implementation backlog — thứ tự agent thực hiện

| Milestone | Tasks | Deliverable |
|---|---|---|
| M0 — Foundation | Inspect repo, setup config, Docker/DB, health, models/migrations, access gate | Project chạy local, permission tests |
| M1 — Source + Discovery | Adapter interface, Pawfect fixture, collection discovery, URL normalization, queue, dedup | Collection + product records từ fixture |
| M2 — Detail + Storage | JSON-LD/HTML fallback, variants, price/signals, physical specs, gallery, provenance, snapshot persistence | Product export đầy đủ P0 |
| M3 — API + UI | Typed APIs, list/detail, filters, dashboard, sources, jobs, evidence, export | UI end-to-end sử dụng backend thật |
| M4 — Reliability | Retry/lease/idempotency, log metrics, SSRF, retention, integration/E2E test, docs | P0 release candidate |
| M5 — Dynamic Personalization | Playwright fixture, bounded paths, schema/coverage, screenshot policy, UI tree, scheduler | P1 release candidate |
| M6 — Authorized Live Validation | Xác minh quyền, kiểm tra URL/selector thực tế, small batch, manual compare, tune policy | Báo cáo live validation hoặc blocker minh bạch |

Agent không cần triển khai đồng thời tất cả. Mỗi milestone có migration, test, tài liệu và commit theo convention repo. Sau M2 nên có CLI/import fixture để kiểm chứng dữ liệu trước khi đầu tư sâu UI. Sau M3, người dùng có thể đánh giá xem dữ liệu đủ cho Idea team hay chưa.

## 16. Phase 2+ — extension points (không triển khai hiện tại)

| Module | Input từ Phase 1 | Output tương lai |
|---|---|---|
| Supplier Catalog | Product type, material, shape, size, print sides, images, evidence | Blank SKU, supplier spec, template, match score + reason |
| Vision Enrichment | Title, description, ảnh đại diện/chi tiết, personalization schema | Niche, occasion, recipient, style, pattern, composition, palette, artwork complexity |
| Market Scoring | Snapshot history, review velocity, collection rank, source claims | Opportunity score + confidence + evidence, không tự bịa doanh số |
| Creative Engine | Market evidence, supplier capability, vision analysis, idea history | Original concept + artwork direction + dynamic personalization plan |
| Image Generation | Original concept brief, supplier print constraints | Concept image, mockup, assets; không mặc định print-ready |
| Template & Rendering | Approved layout, fields, assets, constraints | Preview và print-ready artwork được kiểm chứng |

Gemini hoặc API cloud khác có thể được tích hợp qua provider abstraction. Model ID, quota, giá và quyền truy cập cần kiểm tra ở thời điểm tích hợp; không hardcode model list từ trao đổi trước. Không yêu cầu GPU/local inference cho Phase 1.

Dữ liệu tham khảo của đối thủ và asset sở hữu/được cấp phép của công ty phải tách riêng. Creative Agent về sau học nhu cầu, cơ chế, style ở mức khái quát; tạo artwork nguyên bản, kiểm tra trùng lặp và rủi ro IP trước khi phát triển thương mại.

## 17. Assumptions, open decisions & blockers

| Vấn đề | Trạng thái / quyết định tạm thời |
|---|---|
| Quyền crawl Pawfect House và lưu ảnh/HTML | Chưa xác nhận; live mode là blocker, offline development không bị chặn |
| HTML selectors/endpoint thật | Chưa kiểm thử; registry ứng viên, phải verify từ representative fixture/authorized live |
| Repo/stack hiện tại | Chưa được cung cấp; dùng default stack chỉ khi greenfield |
| Queue | Đề xuất PostgreSQL queue để đơn giản MVP; Redis/Temporal có thể bổ sung khi volume cần |
| Storage | Local dev + interface S3; chính sách lưu thực tế phụ thuộc quyền sử dụng và hạ tầng công ty |
| Tần suất và khối lượng crawl | Chưa benchmark, chưa có rate limit được cấp; không mặc định quét toàn bộ catalog |
| Market/currency mục tiêu | Chưa xác định; lưu market context theo quan sát, không giả định US mặc định |
| KPI và scoring | Chưa có doanh số nội bộ hoặc ground truth; chỉ lưu signals, chưa chạy market score |
| Supplier catalog | Chưa có; chưa thực hiện matching hoặc khẳng định khả năng sản xuất |
| AI/model API | Ngoài scope MVP |
| Auth/SSO production | Theo hạ tầng công ty; admin endpoints không được deploy công khai không bảo vệ |

## 18. Prompt handoff ngắn để gửi coding agent

> Hãy đọc `POD_Market_Intelligence_Crawler_Handoff.md` và triển khai Phase 1 theo các milestone. Bắt đầu bằng kiểm tra repo hiện tại; nếu greenfield dùng stack đề xuất. Xây modular crawler + worker + PostgreSQL, fixture offline cho Pawfect House, discovery/detail extraction, normalized product contracts, raw evidence, historical snapshots, gallery và internal API. Sau đó xây UI Overview, Market Products, Product Inspector, Sources, Crawl Runs sử dụng dữ liệu thật từ backend. Tuân thủ access gate; live crawl phải disabled mặc định, không bypass hạn chế của nguồn. Không tự coi selector ứng viên là verified. Không tích hợp Gemini, supplier matching hay Creative Agent ở phase này. Hoàn thành P0 với tests, README và migration; tiếp theo P1 dynamic personalization theo bounded traversal nếu phù hợp. Khi báo cáo, nêu lệnh chạy, phần đã test, phần chưa xác minh và blocker, không claim tính năng đã chạy khi mới có mock.

---

**Nguyên tắc sản phẩm:** Crawler không chỉ thu thập link và ảnh. Nó xây dựng lớp dữ liệu Market Intelligence đáng tin cậy: thông số vật lý để tìm phôi, hình ảnh để hiểu artwork, cấu trúc personalization để học cơ chế tùy chỉnh, và lịch sử tín hiệu thị trường để đánh giá cơ hội. Mọi phase AI phía sau đều phụ thuộc vào chất lượng lớp dữ liệu này.
