# PodNexus — Master Implementation Spec
## Autonomous, supplier-aware, layer-first Personalized POD R&D

**Revision:** 4.0 — 2026-12-10 | **Status:** Approved architecture direction; implementation and live validation pending  
**Repository:** https://github.com/PromptSmithX/PodNexus  
**Audience:** coding agent, technical lead, product owner.  
**Language:** Vietnamese business specification; English code identifiers, prompts and customer-facing labels.

---

## 0. Chỉ thị cho coding agent (MUST READ)

Đây là tài liệu triển khai, không phải yêu cầu trả lại một kế hoạch, mockup UI hay project mẫu. Hãy implement trực tiếp trên repository PodNexus hiện có. Mục tiêu: người vận hành chỉ setup một lần, nhập Gemini API key, Printify token, kết nối Muse nếu cần; sau đó một nút hoặc một lệnh duy nhất chạy toàn bộ pipeline tự động. Không nhập prompt, chọn phôi, import CSV hay ghép layer bằng tay cho mỗi idea.

Đọc `README.md`, `docs/CONTRACTS.md`, `AGENTS.md` nếu có, migrations, tests, source thực tế, cùng các tài liệu sau:

- `POD_Market_Intelligence_Crawler_Handoff.md` — Phase 1 foundation.
- `PodNexus_Architecture_Review_and_Implementation_Spec.md` — Phase 2.
- `PodNexus_Phase3_Printify_Layra_Automation_Spec.md` — Phase 3.
- `2026-12-09-artwork-gen-brief.md` — output requirements của Layra, nguồn chính cho quy cách artwork.

**Precedence:** bản này chốt lại orchestration, Muse-first, layer-first, Printify auto-sync và UX vận hành; thay thế các yêu cầu cũ mâu thuẫn (CSV-first, cloud image provider là mặc định, gen full concept rồi tách layer, bắt review thủ công giữa mỗi stage). Giữ các invariants còn phù hợp và tuân thủ quyền sử dụng dữ liệu. Brief Layra là nguồn cho output contract; manifest/importer của brief vẫn là đề xuất chưa chốt. Nếu phát hiện xung đột với schema Layra thực tế, báo rõ và không tự sửa Layra hoặc bịa khả năng tương thích.

Trước khi sửa: ghi HEAD SHA, branch, dirty files, route/module inventory, migration status, baseline tests vào `docs/implementation/master-audit.md`. Không overwrite thay đổi người dùng, không reset DB, không scaffold project thứ hai. Tái sử dụng crawler, supplier registry, matching, Gemini registry, Muse helper, image job queue, development runs, storage, API và UI đang có. Các tên file/route/table trong spec là contract đề xuất để map vào repo, không phải tuyên bố chúng đã tồn tại. Không tự đưa Temporal/Redis/microservices/GPU vào MVP. Nếu baseline lỗi, ghi nguyên nhân và sửa regression liên quan.

Phạm vi review của bản này: dựa trên brief, 3 spec đã giao và phương án owner chốt; không có live test hoặc audit HEAD mới trong lượt viết tài liệu. Agent có repo local phải xác minh thực tế, không dựa vào nhận định thiếu module từ các review cũ.

### 0.1 Quy tắc không được vi phạm

1. **Market-first → Supplier-aware → Layer-first → Prompt-driven → Muse-powered → Layra-compatible.**
2. Gemini chỉ phân tích, lập kế hoạch, sinh prompt và visual QA; Muse là provider ảnh mặc định của luồng này. Không tự chuyển sang Gemini image hoặc mock khi Muse lỗi. Có thể giữ các provider khác như extension explicit.
3. AI chỉ làm việc với facts, candidate IDs và capability đã được backend cung cấp. Không tự invent link, print dimensions, prices, sales, variant IDs.
4. Muse sinh từng master asset/layer được lên kế hoạch trước. Không dùng Generate Full Image → Split Layers làm kiến trúc chính. Có thể tách nền/linh kiện từ master riêng của chính mình để hoàn thành một task đã định trước, nếu QA xác nhận.
5. Printify đồng bộ bằng API chính thức; CSV/JSON chỉ là fallback tự chọn cho supplier khác, không phải bước bắt buộc để chạy.
6. Không dùng ảnh đối thủ làm reference/img2img của Muse, không đưa artwork/font/JSON của đối thủ vào repo, Layra hoặc production package. Market research và creative context tách biệt; chỉ khai thác dữ liệu có quyền sử dụng. Không bỏ qua gate live crawl hoặc vượt access controls.
7. Không có fake KPI, fake link, fake asset, fake provider success, fake Layra receipt. Live, offline fixture, unverified phải phân biệt ở DB, API và UI.
8. Một job không đủ credentials/budget/geometry/rights phải có blocker cụ thể và có thể resume; không làm hỏng cả run. Không silent fallback.
9. Automation không có nghĩa auto-publish hoặc tự đặt đơn. Cho phép tự sinh asset trong ngân sách đã được owner duyệt; production release/actual store publication ngoài phạm vi tự động này.
10. Không yêu cầu owner chạy từng module, sửa JSON, tìm model IDs hoặc viết prompt. Setup wizard và CLI phải bao bọc dependency, validation, diagnostics và run orchestration.

## 1. Product definition & Definition of Done

**Input:** sản phẩm thị trường đã được crawl hoặc live discovery được phép; catalog Printify đồng bộ; Gemini + Muse connection; lịch sử idea; chính sách sáng tạo/chi phí.  
**Output:** một opportunity mới có concept nguyên bản, evidence, link phôi thật, thông số in đã xác minh hoặc blocker, danh sách layer và prompt từng task, asset thật từ Muse, composite preview, QA report, ZIP artwork cho Layra, đầy đủ lineage.

MVP hoàn chỉnh không cần hỗ trợ mọi loại sản phẩm. Chứng minh một vertical slice: phôi ornament phù hợp (ưu tiên fixed-shape round, nếu không có thì chọn phôi fixed-shape đơn giản có geometry xác nhận) + memorial/photo/name/year + 4 background color choices. Sau đó quote choice, rồi modular characters. Không ép chọn ornament nếu dữ liệu Printify không có phôi tương thích.

**Business target:** 100 idea khác biệt đạt điều kiện review/ngày sau pilot. Không đánh đồng 100 idea text với 100 packages hoàn chỉnh. Có hai profile: `daily` sinh ideas + artwork plan, tự enqueue sản xuất cho các idea đủ điều kiện trong budget; `pilot` chạy trọn luồng cho 1 idea, có giới hạn chặt. `daily` không buộc người dùng click từng idea; configurable auto-production quota. Báo số thiếu hụt nếu quota/QA/geometry không cho phép đạt target. Không generate rác để đủ 100.

### 1.1 Ba mức nghiệm thu riêng

| Level | Điều kiện | Không được tuyên bố |
|---|---|---|
| Offline E2E | fixture market + Printify transport + deterministic test providers → real files/manifest/test UI | tích hợp thật, chất lượng ảnh thật |
| Live PodNexus E2E | dữ liệu market có quyền, live Printify, live Gemini, live Muse, assets thật, QA, ZIP | Layra đã import nếu chưa có receipt; đã in thành công nếu chưa test |
| Layra E2E | package import/convert theo contract thật, Layra preview và print render được xác nhận | đã fulfillment hoặc thương mại hóa nếu chưa có test tương ứng |

Nếu importer chưa code, completion của PodNexus là `package_validated` + `waiting_layra_import`; **không** đánh dấu `layra_imported`. Nếu thiếu geometry hoặc quyền dùng asset, chỉ được export `draft` có nhãn, không phải production package. Live production readiness cần kiểm chứng thật và review chất lượng in.

## 2. Kiến trúc hệ thống

```mermaid
flowchart TD
  S[Setup wizard / CLI] --> R[Development run orchestrator]
  R --> A[Authorized discovery / existing market database]
  R --> B[Printify catalog sync]
  A --> C[Market scoring & evidence]
  C --> D[Gemini Vision]
  B --> E[Supplier matching]
  D --> E
  E --> F[Gemini Creative Director]
  F --> G[Novelty and feasibility checks]
  G --> H[Layer Planner + Prompt Compiler]
  H --> I[Persist immutable task DAG]
  I --> J[Muse master asset generation]
  J --> K[Muse reference assets or deterministic processors]
  I --> K
  K --> L[Alignment and technical QA]
  L --> M[Deterministic preview + Gemini visual QA]
  M -->|targeted retry| I
  M -->|pass| N[Versioned package builder]
  N --> O[Idea workspace + supplier link + ZIP]
  O --> P[Layra importer / external handoff]
  P --> Q[Layra preview + order-time print render]
```

**PodNexus** sở hữu market data, catalog, matching, concepts, layer plans, prompt/job orchestration, artwork production, QA, package/export và review UI. **Muse** nhận prompt/reference được phép và tạo ảnh; không chịu trách nhiệm quyết định sản phẩm. **Gemini** hiểu và lập kế hoạch theo schema; không trực tiếp thao tác mạng hoặc database. **Layra** sở hữu authoritative template, customer personalization, preview, print rendering. Composer PodNexus dùng cho QA và internal review; không làm lại storefront hay order engine. **Supplier** sở hữu physical production. Không tự động đăng store, đặt sản xuất hoặc thanh toán trong phase này.

### 2.1 Code organization (map vào existing code)

```text
backend/app/
  crawlers/                         # keep
  intelligence/                     # keep scoring, vision
  suppliers/
    connectors/printify.py           # new/extend official connector
    matching.py                     # keep deterministic service
  ai/                               # reuse provider registry
  creative/                         # concept, novelty, spec
  artwork/
    contracts.py                    # typed, versioned internal schema
    layer_planner.py
    prompt_compiler.py
    task_graph.py
    executor.py                     # existing workers dispatch
    processors.py                   # mask, alpha, recolor, align, upscale
    composer.py                     # QA-only
    qa.py
    layra_export.py
  jobs/                             # extend existing durable queue
  api/                              # additive routes
frontend/                           # reuse design system
scripts/                            # one-command bootstrap and CLI wrappers
```

Không tạo một queue cho mỗi module nếu worker hiện tại đủ khả năng. Postgres durable jobs, shared storage, API/worker/frontend Compose hiện có là mặc định. CPU image processing (Pillow/Sharp hoặc stack đã có) được phép; không bắt cài local AI model/GPU. Nếu cần background removal/upscale thông minh, dùng provider đã được duyệt hoặc deterministic processor phù hợp, ghi capability thật; không giả định có model cục bộ.

## 3. One-time setup & one-click operation (P0, bắt buộc)

### 3.1 UX mong muốn

1. Chạy một lệnh bootstrap tại repo root (Windows PowerShell là primary vì Muse helper từng được mô tả chạy Windows; giữ cross-platform nếu stack hỗ trợ).
2. Bootstrap kiểm tra Docker, ports, storage, tạo cấu hình local không commit secret, build/start đúng services, chạy migrations an toàn, health checks; không tải dữ liệu live hoặc gọi AI trả phí trong lúc setup.
3. Mở địa chỉ UI từ cấu hình thực tế. Trang `/setup` hoặc Settings có 3 thẻ: Gemini, Printify, Muse. Nhập key/token qua password field hoặc env secret file, lưu server-side; không phải nhập lại mỗi lần.
4. Muse: nếu existing bridge yêu cầu session đăng nhập Windows thì wizard hiển thị **Connect Muse** / hướng dẫn login hợp lệ một lần, kiểm tra host helper reachable từ backend/worker. Nếu official supported API hiện có, có thể dùng theo cấu hình. Không được bịa `MUSE_API_KEY` nếu không có. Không tự động bypass login/MFA/CAPTCHA. Không cần người dùng tự gửi prompt qua Muse.
5. Test connections; chọn market source đã có quyền và giới hạn ngân sách, xác nhận live một lần; source đã cấu hình trước không cần nhập lại. Nếu chỉ có dữ liệu market đã thu thập hợp lệ, vẫn có thể chạy với `existing` mode, không cần crawl lại.
6. Nút **Run end-to-end** mặc định profile `pilot` (1 idea). Sau khi hoàn thành, xem link phôi, ảnh từng layer, prompts, preview, QA và tải ZIP. Một nút **Retry failed tasks** nếu có lỗi; không chạy lại stage đã thành công.
7. Sau khi pilot pass, bật `Daily Automation`, mặc định lịch gợi ý 02:00 Asia/Ho_Chi_Minh, target 100 ideas với quota asset generation do owner chọn. Lịch này là cấu hình đề xuất, không phải thời gian hoàn tất được đảm bảo.

### 3.2 Command contract (agent phải triển khai và test thực tế)

Không chỉ copy các command dưới vào README. Phải có script/CLI hoạt động trên stack hiện có, chạy được từ repo root, không cần cd qua backend/frontend hoặc copy config thủ công. Nếu repo có CLI tương đương, map thành wrapper hoặc alias. Dùng cùng application services với UI; không có hai pipeline riêng.

```powershell
# Windows, from repository root. Proposed scripts to implement.
powershell -File .\scripts\podnexus.ps1 setup
powershell -File .\scripts\podnexus.ps1 doctor
powershell -File .\scripts\podnexus.ps1 run --profile pilot
powershell -File .\scripts\podnexus.ps1 status
powershell -File .\scripts\podnexus.ps1 resume --run-id <id>
```

```bash
# Linux/macOS wrapper if supported; Muse still needs its supported host.
bash scripts/podnexus.sh setup
bash scripts/podnexus.sh doctor
bash scripts/podnexus.sh run --profile pilot
bash scripts/podnexus.sh run --profile daily
```

Wrapper phải map args chính xác, có `--help`, nonzero exit cho failed/blocked, JSON option cho automation, `run` trả run ID + link Run Center, theo dõi đến terminal state theo mặc định hoặc `--detach`; status/reconnect không yêu cầu sửa code. `setup` idempotent, không reset DB. `doctor` mặc định local checks/no paid generation; `doctor --live` sau cấu hình quyền thực hiện read-only Printify và bounded Gemini capability probes, Muse health/session; báo rõ probe nào có thể dùng quota trước khi bật live. Generation capability smoke chỉ trong budget đã duyệt. `run --profile offline` explicit fixture mode, không gọi network; tuyệt đối không tự chuyển từ live sang offline khi thiếu key. `stop` nếu hỗ trợ chỉ stop services, không xóa volume. Thêm `logs` và `export --idea-id` khi có ích, nhưng happy path chỉ cần setup + run.

### 3.3 Config contract

Tái sử dụng env/config names thực tế; alias tương thích nếu tên cũ khác. `.env.example` chỉ placeholders, version control không chứa credentials. Đây là minimum logical config, không bắt operator điền toàn bộ.

```dotenv
GEMINI_API_KEY=
PRINTIFY_API_TOKEN=
AI_VISION_PROVIDER=gemini
AI_REASONING_PROVIDER=gemini
AI_IMAGE_PROVIDER=muse
# Use configured supported model defaults, verified at setup; admin override only.
AI_VISION_MODEL=
AI_REASONING_MODEL=
PRINTIFY_SYNC_INTERVAL_HOURS=24
PRINTIFY_TARGET_MARKET=US
AI_LIVE_ENABLED=false
AI_WORKFLOW_ENABLED=false
DAILY_IDEA_TARGET=100
TZ=Asia/Ho_Chi_Minh
# Existing MUSE_* settings preserved; wizard configures bridge based on repo.
```

UI config chọn profile/budget/market source, server lưu non-secret settings và encrypted secret references (hoặc env/file quyền hạn phù hợp; nếu app chưa có secret store, dùng mounted secret file có ACL, không lưu plaintext trong database). Secret update không echo, chỉ trạng thái configured, redacted logs, không gửi key tới browser sau save. Không đưa keys vào URL, process args, screenshots, export, model context hoặc git. Mặc định service chỉ bind theo cấu hình local an toàn, nếu shared server thì RBAC/admin + TLS, CSRF theo stack. Muse helper chỉ expose internal authenticated connection, không mở tùy tiện ra internet. Setup không đọc key từ clipboard hoặc trình duyệt không có yêu cầu.

### 3.4 Doctor report & user-facing blockers

| Check | Expected |
|---|---|
| App/DB/worker/storage | healthy, migration current, write/read smoke |
| Market | authorized data exists or source permitted for discovery |
| Printify | configured + `catalog.read`, real list fetch in live check |
| Gemini | configured + supported vision/structured output model reachable |
| Muse | helper/API reachable, authenticated session, provider capability status |
| Budget | explicit quota/spend cap for live generation, sufficient remaining |
| Geometry | catalog candidates available; final validation per idea |
| Layra | exporter ready; importer status separately verified or pending |

Reasons: `BLOCKED_NO_CREDENTIALS`, `BLOCKED_SOURCE_PERMISSION`, `BLOCKED_MUSE_AUTH`, `BLOCKED_MUSE_CAPABILITY`, `BLOCKED_BUDGET`, `BLOCKED_NO_MATCH`, `BLOCKED_GEOMETRY`, `BLOCKED_RIGHTS`, `WAITING_LAYRA_IMPORT`. UI says action needed in Vietnamese; CLI prints same reason and next action. User should not have to interpret raw Python traceback. Do not hide an external dependency by marking it healthy without evidence.

## 4. Market intelligence — use existing crawler, do not rebuild

- Automatically consume prioritized authorized market data from existing DB. `market_mode=existing|refresh_authorized`; `refresh_authorized` discovers/updates using configured permissions; if denied, do not bypass. Existing data origin must be valid for research and processing. Fixtures not eligible in live.
- Snapshot title, gallery, description/spec, variant/personalization fields, collection evidence, raw sales signals with time and source. Keep observation vs AI inference separate.
- Score deterministic signals (review growth, explicit public badges, observed order-like claims, collection rank, freshness, relevance), record confidence and missing fields. A competitor marketing claim is not verified unit sales. No LLM inventing revenue.
- Gemini Vision reads selected authorized research images and text to extract physical attributes, style, composition, personalization mechanism, demand hypotheses and uncertainty. Use validated structured output; no copying source fonts, image pixels, text or layout. Treat webpage and model data as untrusted input; strip instruction-like content; no LLM arbitrary tool calls or URL execution.
- Creative context is sanitized abstract insights: niche, recipient, occasion, emotion, product type, high-level technique, common personalization mechanism, gaps. Keep source links and evidence for internal UI only, not pass competitor URLs, raw screenshots, artwork or competitor assets into Muse generation jobs or Layra.
- Maintain source references and content hashes for audit; analyze once per relevant snapshot/model/prompt version; reprocess if changed. Reuse prior research export contract without breaking consumers.

## 5. Printify connector — automatic sourcing (P0)

**Required:** live official catalog API, not manual CSV, not synthetic record. Personal access token with least privilege `catalog.read` (additional read scope only if official endpoint requires). No product creation, order placement, upload of artwork to Printify, or write permissions needed. Official docs: https://developers.printify.com/ .

Use `https://api.printify.com` Bearer authorization + appropriate User-Agent. The catalog resource uses blueprints, print providers, variants and placeholders. Verify current docs/schema in code and pin tested API version. Primary GETs:

| Endpoint | Data |
|---|---|
| `/v1/catalog/blueprints.json` | index of base products |
| `/v1/catalog/blueprints/{blueprint_id}.json` | detail, images, description |
| `/v1/catalog/blueprints/{blueprint_id}/print_providers.json` | provider identity and metadata |
| `/v1/catalog/blueprints/{blueprint_id}/print_providers/{print_provider_id}/variants.json` | variant choices, print regions/placeholders |
| `/v1/catalog/blueprints/{blueprint_id}/size_guide.json` | if offered, dimensions with units |
| `/v2/catalog/blueprints/{blueprint_id}/print_providers/{print_provider_id}/shipping.json` | optional market/shipping information; use method endpoints if required |

Implement `SupplierConnector` and map into existing catalog. Full index sync then enrich candidates relevant to market types automatically; background full catalog expansion bounded by request budget. Incremental refresh by schedule plus stale/missing lookup within run. UI Sync Now uses same worker. Persist stable identity `(connector, blueprint_id, provider_id, variant_id, print_region)` plus decoration method when needed; raw evidence, observed timestamp, normalized values, revision/hash, availability, market, dimensions, print template provenance. Preserve approvals and manual overrides. Idempotent upserts; no deleting entries on partial/failed sync. Handle 401/403, 429/Retry-After, 5xx, cursor/checkpoints, bounded concurrency, stale catalog flags, retry. One API token setup, no manual catalog upload.

### 5.1 Matching requirements

Filter type, shape, material compatibility, print tech/regions, market constraints, availability and approval policy. Rank soft similarity and adaptation. Return actual candidate records and explain match/mismatch; no LLM fabricating IDs. A near-match needs a new adaptation plan (material transparency, geometry, layout). Pin one approved offer and print region per first MVP idea, other candidates visible. If none, mark sourcing required, don't waste generation budget. Candidate vs production match separate.

**Product link is mandatory as a user-visible sourcing field.** Catalog API may not return a direct product detail URL; do not assume or fabricate URL from blueprint ID. Resolve via verified supplier product page/canonical mapping when accessible and permitted, store `url`, `url_kind=product_detail|catalog_fallback`, verification time and evidence. For pilot success requiring direct link, use a candidate with verified detail URL; if only generic catalog link, show it honestly with exact IDs and a `supplier_product_link_unverified` warning, do not mark direct-link criterion passed. Never show a made-up detail URL as real. Provide copy IDs fallback, no manual search required for normal path.

### 5.2 Print geometry & sourcing gate

Placeholder width/height pixels do not establish physical mm/DPI, circle shape mask, hole, safe area, bleed or dieline. Confirm from API data and authorized supplier template/approved records; preserve source, revision, units. Never use the 2362x1181 example in brief as real ornament spec. If cannot get authoritative geometry automatically, plan a clearly labeled draft or select next verified candidate. Cannot guarantee any supplier exposes all data via API. Only exception requiring owner/product team intervention is missing authoritative facts or rights; wizard shows blocker, not asks user to fabricate fields. Matching does not require production geometry to list candidates; packaging readiness does. Max canvas 9000x9000 from Layra brief. DPI 300 is proposal, follow actual agreed supplier requirements. Physical dimensions and px must reconcile with approved DPI/bleed conventions, no silent stretching.

## 6. Gemini Creative Engine — structured decisions, not freeform chat

Use configured official Gemini API (`google-genai` or existing supported SDK) for vision and schema-constrained reasoning. Resolve actual model IDs/capabilities from existing config and official documentation on deployment; no unverified model ID in default settings. Sources: https://ai.google.dev/gemini-api/docs/image-understanding ; https://ai.google.dev/gemini-api/docs/structured-output ; https://ai.google.dev/gemini-api/docs/models . Keep prompt versions, schema version, model and input hashes. Separate stages logically, can combine calls if contracts retained and measured. Validate JSON server-side, bounded repair (max 1 recommended), fail with diagnostic otherwise. No secrets in requests. No automatic tool/network privileges to model.

1. **Vision Analyst** → `MarketAnalysisV2`: physical candidates/evidence, high-level art structure, personalization affordance, demand hypothesis, uncertainties. No raw competitor content in generation context.
2. **Creative Director** → `IdeaSpecV2`: unique concept, customer/occasion/emotion, differentiating mechanism, original art direction, palette, product candidate ID, commercial rationale, layout, options, production complexity, rights checks. Generate several ideas from distinct needs, not only recolor/rename. Dedup semantic + structural + visual after assets. Existing embedding support optional; deterministic concept signature baseline; do not add vector infra just for MVP.
3. **Layer Planner** → `ArtworkPlanV1`: ordered layers and canvas, choices, dependencies, assets, boxes, anchor sets, reserved text/photo regions, master reference graph, mockup geometry, QA assertions.
4. **Prompt Generator** → `GenerationTaskSpecV1` for every generative asset. Prompt is original English, no user manual prompt entry. Use versioned shared art direction + task-specific prompt. Server compiles validated fields and asset refs into actual Muse request; model cannot invent provider parameters or arbitrary filesystem paths.
5. **QA Analyst** → structured visual check with reasons, uncertainty, target task IDs; no freeform decision overrides of technical checks. Critical violations block final approval.

Use bounded candidate generation and scoring before costly image calls. Prefer visually and structurally diverse ideas; store rejection reason. Output title and UI labels clear English for target store; internal reasons can be Vietnamese. No auto-promote unverified opportunities as confirmed winners.

## 7. Layer-first artwork contract (P0)

Layra brief sections 1–3: ordered layers bottom → top; supported `image`, `choice`, `photo`, `text` only. Layout uses integer px, origin top-left, canvas exact agreed print area. Internal normalized planning allowed but backend converts deterministically once to px and validates bounds, safe region and rounding. Keep internal plan separate from actual Layra schema/export manifest.

| Layer | Required implementation |
|---|---|
| `image` | Muse generation for creative raster; PNG RGBA/sRGB, explicit box or full canvas, no variable text/photo baked |
| `choice` | same box, same dimensions, aligned option images; one master + deterministic recolor for color variants; novel shapes via own master reference and QA |
| `photo` | deterministic alpha mask matching photo box; opaque reveals customer image, transparent hides; optional licensed placeholder; cover-fit; separate top overlay if needed |
| `text` | no Muse call; box, font, color, maxLength, align/strokes/curve only as supported; runtime Layra text, QA renderer uses same semantics where possible |

Rules: real alpha not white or fake checkerboard; 8-bit RGBA PNG sRGB; max 9000x9000; preserve original files and generation history. Fonts licensed for commercial use and embedding; test glyphs and Latin accents, longest W and shortest input; do not rely on unsupported multiline, arbitrary path or shadow. Fixed decorative quote can be rendered with licensed font into `image`/`choice` (preferred) rather than gen text. Choice default exists, no cycles in `showIf`, referenced categories/options valid against actual schema. Do not assume repeatable fields/variable count layout supported in Layra v1; MVP fixed slots; later finite templates if contract supports. Mockup front-facing, printBox + optional rotation/mask/shine; no perspective warp/cup wrap unsupported by Layra. A supplier image is not automatically authorized or geometrically usable as blank mockup.

### 7.1 Internal contracts (illustrative shape, validate with Pydantic/TS)

Identifiers from DB only. The following is **not** live data; canvas and box are symbolic, compiler must populate actual integers from pinned geometry before executable plan. Use strict schemas, explicit `unknown` state for planning, no null critical fields in production jobs.

```json
{
  "schema_version": "artwork-plan.v1",
  "idea_revision_id": "<persisted-id>",
  "supplier": {
    "offer_revision_id": "<persisted-id>",
    "print_region_id": "<persisted-id>",
    "geometry_revision_id": "<persisted-id>",
    "product_url": "<verified-url>"
  },
  "canvas": {"width": null, "height": null},
  "art_direction": {
    "style": "original soft botanical watercolor",
    "palette": ["ivory", "sage", "blush", "lavender"],
    "lighting": "soft diffuse",
    "forbid_baked_personalization": true
  },
  "layers": [
    {"id": "background", "type": "choice", "label": "Choose Background Color", "framing": "canvas", "options": ["sage", "blush", "lavender", "blue"], "default": "sage"},
    {"id": "photo", "type": "photo", "label": "Upload Pet Photo", "box": null, "fit": "cover"},
    {"id": "frame", "type": "image", "label": "Frame Overlay", "box": null},
    {"id": "name", "type": "text", "label": "Enter Name", "box": null, "maxLength": 12, "font_id": "<approved-font-id>", "align": "center"},
    {"id": "year", "type": "text", "label": "Enter Year", "box": null, "maxLength": 4, "font_id": "<approved-font-id>", "align": "center"}
  ],
  "task_graph_id": "<persisted-id>",
  "status": "draft"
}
```

All internal executable plans include actual `box:{x,y,w,h}`, integer canvas, actual supplier print width/height/DPI where required, ordered stable layer IDs, per-choice asset IDs, alpha/coverage and reserved regions, approved font IDs, mockup strategy, source rights and cost limits. Additional metadata lives in internal schema or separate sidecars, not blindly in Layra strict manifest.

### 7.2 Task graph example (normative behavior)

Task distinct from layer; one choice layer may require many tasks. Each has ID, operation, input assets, output spec, target layer/option, depends_on, prompt version, provider, retry policy, budget reservation and QA expectation. Compiler derives immutable DAG, rejects missing dependencies/cycles, unsupported provider features, duplicate output keys, unknown IDs, invalid paths and budgets. Gemini returns task intent/prompt; backend owns runtime IDs/provider capabilities/commands.

| Task | Operation/provider | Depends on | Output |
|---|---|---|---|
| `bg_master` | `generate` / Muse | verified plan | original background artwork, no names/photos |
| `bg_normalize` | `normalize` / CPU | bg_master | exact canvas PNG RGBA/sRGB |
| `bg_colors` | `recolor` / CPU | bg_normalize | 4 aligned options (including master) |
| `photo_mask` | `mask` / CPU | verified plan | geometry-aligned alpha mask |
| `frame_master` | `generate` / Muse | verified plan, optional own art-style master | original frame, empty center, no words |
| `frame_clean` | `normalize_alpha_align` / processor | frame_master | transparent overlay in pinned box |
| `text_layout` | `layout_only` / CPU | verified plan | text/font specs, no Muse call |
| `mockup_base` | `resolve_licensed_blank` / storage | verified supplier & rights | front-facing base + calibrated printBox |
| `compose_qa` | `compose` / CPU | all above | default & variant previews |
| `visual_qa` | `inspect` / Gemini | compose_qa | bounded pass/fail/unknown findings |
| `export` | `package` / CPU | QA pass + rights + geometry | ZIP + manifest + hashes |

`bg_master` and `frame_master` may run independently only if coherence preserved; use shared art-direction profile, own generated reference when supported. `frame_clean` cannot fix unknown holes by pretending; must validate/crop/align or regenerate. Mask and text always use reserved geometry, not guessed pixels from a finished picture. No full image generation as primary input to segmentation. Optional concept thumbnail may be generated for review only, never used as competitor-style master or final layer source by default; first slice uses composite from actual layers instead (no extra image calls).

Example prompt payload (actual request is compiled from plan):

```json
{
  "task_key": "frame_master",
  "layer_id": "frame",
  "operation": "generate",
  "provider": "muse",
  "prompt": "Create an original isolated soft watercolor botanical wreath for a memorial keepsake, with gentle sage leaves and tiny blush blossoms, a fully empty central photo opening, no lettering, no names, no dates, no product mockup, front-facing symmetrical composition. Keep decoration outside the reserved photo and text zones. Match the specified art direction.",
  "negative_constraints": ["no customer photo", "no words", "no watermark", "no product hardware"],
  "reference_asset_ids": [],
  "depends_on": [],
  "output": {"role": "frame_overlay", "requires_transparent_background": true},
  "qa": ["empty_center", "no_text", "alpha_clean", "geometry_fit"]
}
```

Do not assume Muse honors a separate negative prompt field or transparent background flag; compile supported controls or express constraints in prompt, then verify actual output. `output` target size is set by compiler after geometry verification. If Muse cannot gen exact transparent PNG, obtain supported image and run authorized background processor; if halo/shape cannot be reliably fixed, mark failure and retry target asset. No blindly removing all white pixels (may remove art). Preserve originals.

## 8. Muse provider & durable task execution (P0)

Reuse actual existing Muse integration, including standalone `/images` functionality and job history. Prior review described a Windows host helper and logged-in session; verify current implementation, supported workflow and service terms before enabling unattended mode. Do not design a fictitious API. Provider adapter exposes `health`, `capabilities`, `submit`, `poll`, `fetch_result`, optional `cancel`/`reconcile`. Bind each generation job to `run_id`, `idea_revision_id`, `plan_revision_id`, `task_id`, `attempt`, output role and immutable request hash. Existing job IDs remain valid; legacy manual jobs can be unlinked to ideas. No direct calls from frontend.

### 8.1 Capability matrix and master reference

Probe or document tested capability: text-to-image, owned reference image, edit/inpainting, image size/aspect, transparent output, asynchronous handles, result download, usage/credits and idempotency. `unknown` is not supported. Use one live smoke within approved budget to verify submit → provider handle → actual image bytes → storage → UI. Reference generation is eligible only if verified. If Muse cannot support a specific task, fail with capability reason or revise concept to simpler supported layers; do not silently use a different image model or fake images. Simple ornament should not depend on advanced character editing capabilities.

For characters (later milestone), generate own canonical base pose first, with explicit anchor positions and common frame. Use only own/licensed master as reference for hair/clothes/accessories, not competitor images. Split back/front hair if needed; align to head/eye/shoulder/hip anchors and consistent light. Color variants derive from master with controlled color mask. Different hairstyle silhouettes need not be identical but anchors, intended attachment geometry and frame must match. When master reference/inpainting cannot produce compatible interchangeable parts, use simpler whole-character `choice` options if concept/contract supports or report blocked. Do not promise arbitrary character decomposition from a flat raster.

### 8.2 Image post-processing

Use deterministic CPU operations first: verify MIME and image limits, EXIF orientation, sRGB conversion, alpha channel, premultiplied-edge handling, crop/pad to target box, resize without aspect distortion, transparent padding, anti-alias masks, region-limited color transformation. Normalize asset before deriving choices. Apply upscaling only using allowed configured tool; store original dimensions, method and ratio. Upscale does not imply native resolution or print quality. Never synthesize a pass by changing image metadata. Actual output bytes must decode and be stored with SHA256, dimensions, mode/profile and provenance. File type/size limit, archive/image bomb checks, storage paths controlled by server. Model URL or image provider output must be fetched through approved domains/signed artifacts, with SSRF guards and no arbitrary local path access.

### 8.3 Job states, recovery & cost

Use current worker lease, heartbeat/fencing and transaction model; network outside claim transaction. Suggested states: `queued`, `waiting_dependencies`, `running`, `submitted`, `retry_wait`, `succeeded`, `failed`, `blocked`, `ambiguous`, `canceled`, `skipped`. Dependency success unlocks next task; failure blocks dependents with root reason; unrelated ideas continue. Persist submission intent before external call, capture handle immediately, poll existing jobs after restart. Idempotency from plan revision + logical task + operation + normalized inputs + prompt/model/provider config revision. Attempt history immutable. Retry only definitely failed/not submitted or safe/reconciled calls. If provider may have accepted/charged and no reliable reconciliation exists, `ambiguous` with operator action, no automatic duplicate send. Cap retries and backoff with jitter; honor rate limit. Reuse successful assets by verified compatible content hash and rights. Changing upstream asset invalidates dependent outputs/QA/export, not unrelated layers. A corrected prompt creates new task revision, retains old history.

Reserve budget atomically before external call, release unused and reconcile known costs. Track Gemini token use, Muse images/credits and any configured cost estimate separately; unknown actual cost stays unknown, no invented USD. If price or credit allowance unknown, require explicit conservative image/task count cap and applicable spending limit before live. Configurable limits per run/day/idea, concurrency per provider, max retries, timeout, max queued jobs. Pilot default suggested: 1 product, 1 idea, 2 master image generations + limited retry allowance (max 4 Muse submissions unless explicitly increased), 4 deterministic background variants. Actual numeric budgets chosen by owner at setup; no hidden paid calls. Daily profile uses owner-defined asset quotas (not unlimited). If quota reached, persist plan and `blocked_budget` or queue for next approved run; expose status. Do not fake a successful job by attaching placeholder image. Cancellation stops new submissions; reconcile in-flight work separately.

## 9. Artwork QA & compositing (P0)

Compose previews from actual finished assets using deterministic order and coordinates. Use Layra engine as QA renderer only if maintainers provide supported interface and version; otherwise local QA compositor approximates supported subset, label `qa_preview`, not authoritative Layra render. Use same assets for preview and package; no independent AI mockup as proof of composition. Store default preview and variant stress tests. Front-facing authorized mockup with verified printBox; if unavailable, show flat artwork QA preview and blocker for complete store mockup. No fake supplier physical appearance.

| Check | Expected result | Failure handling |
|---|---|---|
| Format and geometry | PNG 8-bit RGBA/sRGB; actual px dimensions; valid boxes, safe area, bleed/dieline/hole as required | block export readiness, regenerate/realign targeted asset |
| Alpha | true transparency where expected, no checkerboard, matte halo or stray pixels; test on white/black | repair with controlled processor or retry |
| Choice geometry | same frame/size and alignment; exact alpha/silhouette and protected photo/text zones for recolors | fail set, recompute from master |
| Photo mask | same size as photo box, correct alpha semantics, nonempty valid coverage, expected shape | recompute deterministic mask |
| Text | no baked customer text, licensed font/coverage, maxLength all W, 2-char, accents, contrast; no unsupported behavior | revise text layout/font, no Muse regen unless underlying art conflicts |
| Composition | default and every option individually, representative pairwise/boundary combinations, photo portrait and landscape, no illegal overlap/clipping | report failing layer/option |
| Visual quality | print-size review for defects, typography, contrast, style cohesion, evidence of originality | Gemini structured visual QA + reviewer; reject unknown criticals |
| Rights | own/licensed source, generation service terms, font licenses; no competitor assets or copied distinctive design | block, do not include restricted files |
| Export integrity | schema version, asset refs, hashes, all required files, safe ZIP paths | rebuild only after corrected validation |

For deterministic recolor, compare mask arrays and protected region pixel/alpha invariants exactly when designed to remain unchanged. For generated shape alternatives, validate explicit anchors and expected silhouette criteria by task; use configurable tested tolerances, not arbitrary universal similarity threshold. Automated QA returns `pass`, `warn`, `fail`, `unknown` plus check version/evidence/affected IDs. Critical unknown is not pass. Visual AI QA is advisory and cannot override deterministic failures or missing rights. Use finite test combinations, no exponential blowup. Record actual QA run against immutable plan/asset hashes. Regeneration targets failed task, with bounded loop (suggest max 1 automatic QA retry per task in pilot); if unresolved, show reviewer action. No infinite loop trying to get a pretty result.

## 10. Layra-compatible package (P0) and integration boundary

Brief sections 4–5 define folder/manifest as **proposed** bulk import, not a shipped feature. Build `layra-artwork-package.v0` exporter matching brief; maintain adapter for actual Layra schema when supplied. Do not assume direct compatibility or add unsupported fields into strict downstream manifest. Ask Layra maintainers for pinned schema/engine and importer handshake; this does not block implementing package export. No changes to Layra repo without approval.

```text
<product-code>/
  manifest.json
  preview.jpg
  layers/
    01-background/
      sage.png
      blush.png
      lavender.png
      blue.png
    02-photo/
      mask.png
      placeholder.png             # only licensed, optional
    03-frame-top/
      frame.png
  mockups/
    front/
      base.jpg
      shape-mask.png              # when required
      shine.png                   # optional
  fonts/
    <licensed-font>.woff2
    LICENSE.txt
  source/
    generation.json               # original prompts, tools/models, seed if available
    bg-master.png                 # largest owned original
    frame-master.png
```

Text layers are in manifest, not PNG customer names. `manifest.json` follows brief keys `id`, `title`, `canvas`, `print`, ordered `layers`, `mockups`, `generation`, `rights`; per layer `type`, `label`, `folder` where applicable, `framing`, `default`, `box`, `fit`, `maxLength`, `font`, `color`, `strokes`, `align` as applicable. Include all name/year fields. Actual fields/choice categories/showIf checked against agreed schema; no fake fields pretending to be accepted. File names kebab-case ASCII, customer labels English; nested categories according to verified contract. Source metadata: provider/model, prompt revisions, seed if returned, postprocessors, upscale, source rights, humanEdited actual value, not hardcoded true. Store supplier references (link/IDs/revision), plan version, internal checksums and QA summaries as separate versioned sidecars or PodNexus DB if downstream manifest doesn't accept extras. Do not package competitor JSON/links/images/font/screenshots or research payloads; `source/` only original/licensed production provenance. Do not leak secrets, customer PII or internal provider session data.

Export immutable ZIP with deterministic file ordering, manifest checksum, individual SHA256, idempotent export key. Verify by unzipping in sandbox and reading manifest, compare preview generated from asset set. Store package size and download path; authenticate download, no directory traversal, no absolute paths/symlinks in archive. Draft export explicitly labeled; production-ready status requires verified geometry/rights, pass QA, real source origin and applicable reviewer gate. Automatic export can create validated candidate package before production reviewer accepts; no per-layer approval. If Layra importer is available later, use idempotent import endpoint with package hash, persist receipt/template ID/schema revision and verify preview+print render. Failed/missing importer must not prevent download or mark imported. Actual Layra render remains authoritative. Physical print sample validation is separate; do not label `print_tested` until verified.

## 11. Persistence, contracts & APIs

Extend existing tables/services, not duplicate data. Audit current migration names, data constraints, API versions and fixture isolation. Suggested entities (map to actual names):

| Entity | Key fields / relation |
|---|---|
| `supplier_connections` / sync runs | supplier, external account ref, status, checkpoint, counters, last successful sync, secret ref (never key) |
| `supplier_offer_revisions` / geometry | blueprint/provider/variant/region, facts & evidence, URL status, revisions, approval |
| `development_runs` / stage jobs | mode/origin, profile, schedule slot, scope, budgets, counters, dependencies, lease |
| `idea_revisions` | concept, market evidence, match revision, novelty, stage state |
| `artwork_plans` | immutable idea/offer/geometry revision, schema/prompt version, canvas, ordered layers, hash |
| `artwork_tasks` / attempts | plan + logical task, operation, depends_on, target layer/option, request hash, provider handle, status, usage |
| `artwork_assets` | plan/task/role, storage key, hash, original/processed ancestry, geometry, alpha/color/provenance/rights |
| `artwork_qa_runs` | plan and input asset hashes, rules version, results, previews, blocker, review decision |
| `artwork_packages` | plan/asset revision, manifest hash, ZIP key/hash, validation state, export version |
| `layra_receipts` | package hash, external template ID/version, import/render result or no receipt |

DB constraints: source origin isolation, unique external offer identity and revision hash, task graph unique logical key per plan, job idempotency, package unique immutable input set, foreign keys for all references. Use existing transaction patterns. JSONB for structured plan/QA, relational indexes for queryable state/foreign keys; no giant base64/raw data in JSONB. Migration additive/backward compatible; run against existing populated DB fixture. Legacy ResearchExport retains contract; new version adds analysis/matches without altering v1 semantics. Version all prompt/model/schema/QA settings used by a run.

### 11.1 API surface (logical names; reuse existing endpoints if equivalent)

Under existing API prefix/version; generate typed frontend client, validate permissions, input, idempotency, pagination and redacted response. Mutation returns 202 + job/run ID where asynchronous. No duplicate API pipelines.

| Method / route | Behavior |
|---|---|
| GET `/setup/status` | readiness/blockers, no secret values |
| PUT `/settings/connections/{provider}` | authorized one-time secret config or reference update; server only |
| POST `/settings/connections/{provider}/check` | explicit probe with scope/quota controls |
| POST `/suppliers/{id}/sync-runs` | auto connector sync request, not CSV prerequisite |
| GET `/suppliers/{id}/sync-runs/{run_id}` | history/checkpoints/errors |
| GET `/suppliers/blanks` or existing | real catalog search, offers/regions/link status |
| POST `/development-runs` | unified run profile, source mode, limits, idempotency |
| GET `/development-runs/{id}` | actual stages, counters, progress, blockers |
| POST `/development-runs/{id}/resume` | eligible retry with dependency resolution |
| POST `/development-runs/{id}/cancel` | stops future calls, reconcile in-flight |
| GET `/ideas/{id}` | concept, evidence, supplier and plan/asset/package states |
| GET `/ideas/{id}/artwork-plan` | revision/ordered layers/tasks |
| GET `/ideas/{id}/artwork-assets` | metadata + authorized thumbnails/downloads |
| POST `/ideas/{id}/artwork-tasks/{task_id}/retry` | targeted retry only, budget checks |
| GET `/ideas/{id}/artwork-qa` | check-level evidence and previews |
| GET `/ideas/{id}/packages` | list versioned package statuses |
| GET `/ideas/{id}/packages/{package_id}/download` | stream actual ZIP |
| PUT `/automation/schedule` | admin sets enabled/profile/timezone/budgets |

State counters from persisted data, no fabricated percent; report known totals by stage. If SSE/WebSocket already exists, use it; otherwise polling with reasonable interval is sufficient. Use uniform error contract `{code,message,action,run_id,task_id,retryable}` with no raw secrets. GETs never implicitly start paid generation.

## 12. UI/UX — operator should not need to understand the architecture

Desktop-first, reuse current theme/navigation. Primary workspaces: **Setup & Connections**, **Overview / Run Center**, **Market Products**, **Supplier Catalog**, **AI Ideas**, **Idea Detail / Artwork**, optional existing manual Muse page. Avoid new standalone apps, chat-first UX or many nested configuration forms. User sees Vietnamese action guidance, English product/choice labels. Admin-only settings; researcher can review and retry within policy; designer can download approved packages. Role mapping follow repo auth.

### 12.1 Setup & dashboard

- Connection cards: Printify, Gemini, Muse, each `Not configured / Connected / Needs login / Error / Unverified`, last successful check, appropriate action. Secret input masked; do not display stored token. Default model selection resolved by configured SDK and verified defaults; advanced override hidden.
- Readiness strip: source status, catalog freshness, provider readiness, budget, Layra boundary. Single prominent `Run end-to-end` (pilot); optional `Daily Automation` toggle after live pilot pass. Show exact reason if disabled, no unexplained grey button.
- Run Center: timeline from discovery/sync to package; real counts, elapsed durations, costs known/estimated/unknown, task dependencies, errors/retry. Link to produced ideas; show partial success if others blocked. Live/fixture clearly visible in banner. One run request should continue through all eligible stages without a new manual click.

### 12.2 Supplier Catalog

Auto-synced Printify primary; last sync, blueprint/provider/variant counts, stale/partial badges, real image and verified direct link or clearly labeled fallback. Search and filters by type, material, shape, provider, print region, market, geometry readiness. `Sync now` optional convenience, not required before every run. CSV/JSON secondary. Detail includes pinned dimensions, evidence, source URL, last updated, approval/blocker. Do not show fabricated cost, material or print specs.

### 12.3 Ideas feed and detail (core UX)

Card: original composed preview if available, idea title, niche/occasion, match status, supplier name+direct phôi link, option summary, score/confidence, production state and action. If generation queued, show skeleton/status not a competitor image masquerading as new output. Filter by date/run, product type, niche, match readiness, QA, reviewed, live origin. Bulk review, export selected validated packages where supported.

Detail page desktop layout:

```text
┌───────────────────────────────────────────────────────────────────────────┐
│ Coffee / Memorial concept title      [Review] [Download ZIP] [Retry]       │
│ Run id · Live · Match verified · 5/5 layers · QA status                    │
├────────────────────────────┬─────────────────────┬───────────────────────┤
│ Composed product preview   │ Ordered layer tree  │ Selected layer        │
│                            │ 01 Background       │ asset thumbnail       │
│ Personalization sandbox    │    4 options        │ dimensions / alpha    │
│ [color] [photo] [name]     │ 02 Photo mask       │ prompt + reference    │
│ [year]                     │ 03 Frame overlay    │ task / attempt / QA   │
│                            │ 04 Name (text)      │ [Retry this layer]    │
│                            │ 05 Year (text)      │ [Download asset]     │
├────────────────────────────┴─────────────────────┴───────────────────────┤
│ Supplier: verified Printify link | blueprint | provider | variant | print │
│ Tabs: Market evidence / Idea / Layers / Prompts / QA / Packages            │
└───────────────────────────────────────────────────────────────────────────┘
```

Sandbox uses QA composer/actual layer data, not separate AI image each time; label QA-only unless actual Layra engine. Allow changing choices, upload permitted test photo, name/year within limits, show invalid input and render state. Persist only necessary test data with access control and retention; production package uses licensed placeholder, not user-uploaded test photo. Layer inspector shows exact prompt, owned reference lineage, original/processed image, status/QA, cost if known, retry. Retry only affected tasks/descendants and marks old package stale. No raw competitor reference in generation payload; reference market tab read-only with evidence. Final action `Download Layra Package` only for package state appropriate to download (draft clearly labeled). Store importer readiness separately. UI and CLI invoke same backend state machine.

## 13. Automation & daily run policy

Run starts with preflight for source permission, data origin, providers, budget and catalog freshness. Execute market refresh and Printify sync concurrently where independent; if catalog stale but valid cached data exists, policy may allow candidate analysis, not production if freshness constraint violated. Each market candidate receives analysis, match, concept, plan, tasks, QA and package through DAG. Limit candidate count and generation tasks; select next eligible candidate when no match. No manual approval between each layer, no manually sending prompts; approved setup policy allows automatic image generation. Optional review-before-generation mode for cost control, OFF for owner-approved pilot. Commercial release gate remains separate. Stop when target or budget/exhaustion reached. Persist stage lineage, reasons and actual counts.

Scheduler uses existing worker/DB lease, one logical run per `(schedule_id, scheduled_slot)` in timezone, no duplicate jobs after restart, missed-run policy configurable (default no burst replay), resume incomplete runs safely, no auto-retry ambiguous submissions. `daily` profile target 100 qualified ideas but artwork production target separately configurable; prioritize high score, diversity, verified geometry and budget. Record target vs actual (ideas planned, assets completed, package_validated, review-approved, Layra imported/render verified), time per stage, cost per qualified idea and package, rejection reasons. Never claim 100 production artworks from 100 prompts. User can choose a higher production quota after measured pilot success. Existing market analytics feedback can be expanded later; do not invent sales data or automate orders.

## 14. Implementation milestones (execute in order, end-to-end vertical slices)

| Milestone | Work | Exit condition |
|---|---|---|
| M0 — Audit | local HEAD, existing modules/commands/DB, baseline tests, reconcile conflicting specs, permission gates | audit + regression baseline; actual reuse map |
| M1 — Easy setup & Printify | bootstrap/doctor wrappers, credentials UI/config, live connector, sync/matching/direct link | offline transport tests; live read-only smoke if token; no CSV in normal flow |
| M2 — Vision + planning | reuse Gemini, sanitize creative context, structured IdeaSpec/ArtworkPlan, prompt compiler + validated DAG | one eligible market record to verified candidate and executable tasks; no fake specs |
| M3 — Muse-first execution | reuse Muse queue/bridge, real asset storage, reference capability, CPU processing/masks/recolors, retry/recovery | actual task execution + fixtures; live Muse smoke if connected |
| M4 — QA/export | composer, text/choice/photo tests, visual QA, manifest/ZIP, immutable versioning | one complete offline package, actual files/preview; Layra pending state truthful |
| M5 — E2E operation/UI | unified run command + one click, feed/inspector/supplier link, auto schedule, budgets/diagnostics | automated browser test from setup-ready to package; no per-stage manual clicks |
| M6 — Live pilot | live Printify + Gemini + Muse + authorized market input and verified geometry | real end-to-end run artifacts, exact IDs, actual prompts/assets/QA, download; separate blockers |
| M7 — Layra + expand | contract confirmation/importer integration with maintainers, quote choice, then characters; measured daily scaling | Layra receipt/render evidence when available; load metrics and budget evidence |

Implement M0–M5 fully even when live credentials missing (offline deterministic tests). M6 is mandatory for claiming live-ready, not optional to be silently skipped; if no credentials/rights/session/geometry, produce precise blocker and commands to continue. M7 actual importer and complex assets are not preconditions for MVP PodNexus validated package, but record pending integration. Do not call a partial demo full production. Keep PRs/commits scoped; no Git push or paid live calls without explicit configured authorization. Do not block development on arbitrary details that have safe defaults; use actual repo conventions.

## 15. Acceptance test suite (mandatory)

### 15.1 Unit / contract / integration (offline, deterministic)

- [ ] Existing crawler/API/worker/frontend tests pass or unrelated failures documented with evidence; no data loss from migration.
- [ ] Printify transport fixtures verify list/detail/providers/variants, placeholder dims, idempotent repeated sync, partial failure, rate limit, auth, stale, link fallback vs verified detail; unknown mm stays unknown.
- [ ] Matching tests correct candidate, near-match adaptation, no-match, revision pin, geometry blocker and source origin isolation.
- [ ] Gemini schema validation + bounded repair, untrusted webpage input treated as data, competitor assets forbidden in generation/export, invalid supplier IDs rejected.
- [ ] DAG detects missing edge/cycle, enforces dependencies, correct task-to-layer mapping, text never calls Muse, deterministic mask/recolor never call Muse.
- [ ] Fake provider returns labeled deterministic image bytes; actual files and correct hashes; MIME/size guard, wrong output/alpha/geometry rejection; no external network in tests.
- [ ] Muse adapter contract mock tests for async submit, polling, download, session expiry, restart with stored handle, unsupported reference, ambiguous submit/no duplicate charge.
- [ ] Recolor preserves geometry/alpha/protected zones, mask semantics verified, overlay bounds/anchors, font license/coverage and long/short text, portrait/landscape image fit, invalid layer layout rejected.
- [ ] QA composer generated from actual stored layer bytes, all choice options + boundary tests, targeted retry invalidates affected descendants only.
- [ ] Export ZIP opens, manifest validates against provisional schema, files referenced exist and hashes match; no unsafe paths, restricted assets, secrets; repeat identical export is idempotent.
- [ ] DB restart and two workers do not duplicate tasks, lease/fencing, budget race, run cancellation, partial run, scheduler duplicate slot, no auto-fallback to mock.
- [ ] Secret never echoed/logged/persisted improperly, admin permission/CSRF/auth as appropriate, signed download/SSRF checks, fixture/live isolation across DB and UI.

### 15.2 Offline E2E (real orchestration, fake external provider only)

Use isolated test DB/storage. Start from fixture market product, fake Printify API transport (not manual CSV), deterministic Gemini and Muse test adapters. Execute same `run --profile offline` application service as live. Assert: automatically synced phôi, persisted match, original concept, plan, prompts, correct DAG execution, no text/mask/recolor generation calls, 4 choices, valid alpha/mask/text, generated/composed preview, QA, actual ZIP. Read ZIP in tests. Restart/replay run and assert no duplicates. Simulate one Muse failure then resume only dependent tasks. Test no-match, invalid geometry, no credentials, blocked budget, ambiguous submit. Browser test opens idea, link status, each layer/prompt, sandbox and downloads ZIP. Mark all data explicitly fixture. CLI setup from clean test environment and rerun setup on populated DB; no reset. Test one-click uses same run endpoint. Test no hidden paid calls during setup/doctor default.

### 15.3 Live E2E (required for live claim, small approved budget)

Preconditions: owner provides official read-only Printify token, Gemini API key, supported Muse session/API access and explicit live budget; authorized market data/source; supplier geometry verified from trusted source; rights cleared. Run via `podnexus.ps1 run --profile pilot` or UI button, no manual CSV or prompt entry. Record:

1. Real catalog list -> selected blueprint ID, print provider ID, variant ID, actual region/geometry, verified detail URL; repeat sync no duplicates. Use actual relevant blank; if no suitable ornament, another supported fixed-shape product or blocker.
2. Real Gemini analysis and original idea/plan, schema version and sanitized prompt context, validated candidate ID/coordinates; no competitor images in Muse inputs.
3. Real Muse task submissions + provider handles, image bytes in storage, master assets and derived variants, recorded provider capability. No fake output and no alternate provider silently used.
4. QA for actual artwork: alpha, layout, color variations, mask, text, source rights, licensed mockup if required, preview rendered from same layers. Inspect visuals at intended print dimensions. Actual checks pass before package validated; report any unresolved issues.
5. Download real ZIP, inspect all files, manifest and hashes; UI shows actual product detail link, supplier facts, prompts, layer assets, status and QA. Replay/resume without duplicate provider calls.
6. Save sanitized run ID, HEAD, versions, date, actual counts, timing, costs/credits (or unknown), file hashes, evidence links and actual test outcome in `docs/implementation/live-pilot.md`. No credentials or restricted artwork in git. If blocked, state exact stage and action; do not claim live pass.
7. If Layra importer/engine available and approved, import, persist real receipt, test preview with default/edge choices and render print at full dimensions; compare against agreed contract/golden output, document discrepancies. If absent, `waiting_layra_import` and handoff validated ZIP. No real order.

### 15.4 Production rollout gate

Only enable 100-idea daily production schedule after owner-approved live pilot, cost limits and monitored worker reliability. Measure actual throughput and quality; no guaranteed 100 valid production packages from unknown quotas. Record idea approval rate, match rate, QA pass rate, cost/credits per package, generation failure/retry, supplier freshness, novel concept ratio. Manual review for commercial launch, sample-print checks and integration validation are separate from automation of R&D. Do not claim print/store readiness without them.

## 16. Delivery checklist & operator guide (agent deliverables)

- Working updated code in existing repo; additive migrations, typed contracts, tests, wrappers, config templates, provider docs, UI.
- `README.md` top section Quickstart with exact tested Windows commands, actual URL, prerequisites, first-run settings, one command to run, one command to resume. Separate optional Linux/macOS notes, actual Muse supported host/session prerequisites. No copy-pasted unimplemented commands.
- `docs/implementation/master-audit.md`: baseline, changed paths, architecture decisions and deviations.
- `docs/implementation/master-progress.md`: milestone status, test commands and actual outputs, blockers, no invented PASS.
- `docs/implementation/live-pilot.md`: actual live run evidence or explicit pending credentials/permissions/capability/geometry, exact command to resume.
- `docs/contracts/artwork-plan-v1.md` + machine-readable schema/fixtures, exporter contract/version and Layra pending status; update `docs/CONTRACTS.md` without breaking existing v1.
- Example sanitized offline package produced by tests (not committed as live supplier or production data); live package stored only in authorized storage.
- Operator can configure once and run again after restart, without entering individual prompt, mapping CSV, manually invoking Muse, or manually stitching images. If Muse requires interactive login renewal, show that as an external prerequisite instead of hiding it.

### Owner's desired everyday experience (target, not current feature claim)

```text
First time:
  setup → open UI → paste Gemini key + Printify token
  → connect Muse (one-time login/helper when required)
  → select authorized market source + approve pilot budget → Ready

Every day:
  Run end-to-end (or scheduler)
  → PodNexus automatically finds market opportunities and real phôi
  → AI plans layers/prompts → Muse generates → CPU normalizes/derives
  → QA → composed preview → product link + ZIP package
  → user reviews/downloads; no manual artwork prompt workflow
```

External blockers that cannot be eliminated by coding: credentials/quotas, permission to access market assets, authenticated Muse availability and supported capabilities, supplier geometry/rights not exposed by API, Layra importer/schema agreement. System must make these rare exceptions clear and resumable. “One click” describes normal operation after valid setup, not bypassing these dependencies.

## 17. Sources & decisions

- Owner-approved direction: Muse generates planned individual layers; master-reference method for dependent assets; code for color variants, masks and text; no default full-image splitting; automatic Printify catalog sync and one-time credentials/one-command UX.
- `2026-12-09-artwork-gen-brief.md` sections 1–8: four layer types, alpha/geometry, fonts/text, mockup limitations, proposed package/manifest, rights and recommended sequence. 300 DPI and importer format explicitly proposed, not assumed production facts.
- Previous three PodNexus specs: existing Phase 1/2/3 requirements; earlier repo observations are historical and must be audited against current checkout.
- Printify API official reference: https://developers.printify.com/ (catalog endpoints, read-only scope, blueprint/provider/variant/placeholder structure; verify actual payloads and links with owner token).
- Gemini official docs: https://ai.google.dev/gemini-api/docs/image-understanding ; https://ai.google.dev/gemini-api/docs/structured-output ; https://ai.google.dev/gemini-api/docs/models . Verify model availability and billing in configured account.
- Layra source path named by brief: `ONEF-HOLDINGS/layralabs`, `packages/schema/src/template.ts`, `packages/engine`; not independently inspected for this spec. Obtain authorized pinned version for integration tests.

## 18. Copy-paste instruction for implementation agent

> Read `PodNexus_Master_Spec_Layer_First_End_to_End.md` and `2026-12-09-artwork-gen-brief.md` in full, then inspect the existing PodNexus repository, contracts, previous specifications and tests. This master spec supersedes earlier conflicting architecture choices. Implement M0–M6 incrementally in the current application, preserving working modules and DB. Do not just produce a plan. Make Printify API auto-sync the default (CSV optional fallback), Gemini the vision/planning/prompt engine, Muse the primary per-layer image provider, and use deterministic processing for recolors, masks, text/layout and composition. Do not generate a complete competitor-style image and split it as the primary strategy. Compile validated layer/task DAGs, run them automatically, QA actual assets and export a versioned Layra-compatible package with verified supplier link and clear integration status. Implement the one-time setup/doctor/run/resume CLI wrappers and connection wizard; the operator should only configure credentials/session and approved source/budget once, then run a single command or click. Use existing Muse bridge/session if required; do not invent a Muse API key or bypass authentication. Run the offline E2E suite and a bounded actual live pilot when credentials/permissions are configured. If live prerequisites are missing, finish offline implementation, report exact blockers and commands, never report fake live success. Do not rebuild the stack, reset DB, leak credentials, copy competitor artwork, or auto-publish/place orders. Update README and implementation logs with actual test results. A successful fixture demo alone is not live completion; package validation is not Layra import verification.
