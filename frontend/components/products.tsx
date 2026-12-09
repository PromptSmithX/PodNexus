"use client";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  allPages,
  queries,
  type ProductQuery,
  type Schema,
} from "@/lib/api/queries";
import { useUrlState } from "@/lib/url-state";
import {
  Badge,
  Empty,
  ErrorState,
  ExternalLink,
  ImagePlaceholder,
  Loading,
  PageTitle,
  Pagination,
  SalesClaims,
  SelectFilter,
  date,
  label,
  money,
  originOptions,
  statusOptions,
  value,
} from "./common";
import { Button } from "./ui/button";

function choice<const T extends string>(
  input: string | null,
  choices: readonly T[],
): T | undefined {
  return choices.find((v) => v === input);
}
export function productQuery(params: URLSearchParams): ProductQuery {
  return {
    source_id: params.get("source_id"),
    collection_id: params.get("collection_id"),
    q: params.get("q"),
    product_type: params.get("product_type"),
    material: params.get("material"),
    shape: params.get("shape"),
    has_personalization: choice(params.get("has_personalization"), [
      "true",
      "false",
      "unknown",
    ]),
    extraction_status: choice(params.get("extraction_status"), [
      "discovered",
      "partial",
      "complete",
      "failed",
    ]),
    data_origin: choice(params.get("data_origin"), [
      "fixture",
      "authorized_live",
      "authorized_import",
    ]),
    sort:
      choice(params.get("sort"), [
        "last_seen_desc",
        "first_seen_desc",
        "review_count_desc",
        "price_asc",
        "title_asc",
      ]) ?? "last_seen_desc",
    currency: params.get("currency"),
    cursor: params.get("cursor"),
    limit: 24,
  };
}
function ProductFacts({ product: p }: { product: Schema<"ProductListItem"> }) {
  const market = p.latest_market_snapshot;
  return (
    <>
      <p className="text-xs text-neutral-500">{p.source_domain}</p>
      <p className="text-xs text-neutral-600">
        {label(p.product_type)} · {label(p.material)} · {label(p.shape)}
      </p>
      <p className="font-medium">{money(market?.price, market?.currency)}</p>
      <p className="text-xs text-neutral-600">
        Đánh giá: {value(market?.rating_value)} · Lượt nhận xét:{" "}
        {value(market?.review_count)}
      </p>
      <SalesClaims market={market} />
      <div className="flex flex-wrap gap-1">
        <Badge status={p.extraction_status} />
        <Badge status={p.personalization_coverage} />
      </div>
      {p.merge_conflict && (
        <p className="text-xs text-red-800">
          Xung đột định danh · cần kiểm tra bằng chứng
        </p>
      )}
      <p className="text-xs text-neutral-500">
        Lần cuối: {date(p.last_seen_at)}
      </p>
    </>
  );
}
export function ProductCard({
  product: p,
}: {
  product: Schema<"ProductListItem">;
}) {
  return (
    <article className="panel flex flex-col gap-3 !p-3">
      <Link
        href={`/products/${p.id}`}
        aria-label={`Xem ${p.title ?? "sản phẩm"}`}
      >
        <ImagePlaceholder image={p.hero_image} title={p.title} />
      </Link>
      <div className="flex items-center justify-between gap-1">
        <Badge status={p.data_origin} />
        <ExternalLink href={p.source_url}>Nguồn</ExternalLink>
      </div>
      <Link
        href={`/products/${p.id}`}
        className="line-clamp-3 text-sm font-semibold hover:underline"
        lang="en"
      >
        {value(p.title)}
      </Link>
      <ProductFacts product={p} />
    </article>
  );
}
export function Products() {
  const url = useUrlState();
  const query = productQuery(new URLSearchParams(url.params.toString()));
  const products = useQuery({
    queryKey: ["products", query],
    queryFn: ({ signal }) => queries.products(query, signal),
  });
  const sources = useQuery({
    queryKey: ["source-options"],
    queryFn: ({ signal }) =>
      allPages((cursor) => queries.sources({ cursor, limit: 100 }, signal)),
  });
  const collections = useQuery({
    queryKey: ["collection-options", query.source_id, query.data_origin],
    queryFn: ({ signal }) =>
      allPages((cursor) =>
        queries.collections(
          {
            source_id: query.source_id,
            data_origin: query.data_origin,
            cursor,
            limit: 100,
          },
          signal,
        ),
      ),
  });
  const view = url.params.get("view") === "table" ? "table" : "grid";
  const filter = (
    key: string,
    title: string,
    options: readonly (readonly [string, string])[],
  ) => (
    <SelectFilter
      key={key}
      label={title}
      value={url.params.get(key) ?? ""}
      options={options}
      onChange={(v) =>
        url.set({
          [key]: v,
          ...(key === "source_id" || key === "data_origin"
            ? { collection_id: null }
            : {}),
        })
      }
    />
  );
  return (
    <>
      <PageTitle
        title="Sản phẩm thị trường"
        description="Nghiên cứu dữ liệu đã thu thập, kiểm tra thông số và truy xuất bằng chứng."
      />
      <section aria-label="Bộ lọc sản phẩm" className="panel mb-6 space-y-4">
        <form
          className="flex flex-wrap items-end gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            url.set({
              q: String(data.get("q") ?? ""),
              currency: String(data.get("currency") ?? "").toUpperCase(),
            });
          }}
        >
          <label className="field min-w-48 flex-1">
            <span>Tìm tiêu đề / mô tả</span>
            <input
              key={query.q}
              name="q"
              type="search"
              defaultValue={query.q ?? ""}
              placeholder="Tìm sản phẩm…"
            />
          </label>
          <label className="field w-36">
            <span>Tiền tệ (ISO)</span>
            <input
              key={query.currency}
              name="currency"
              defaultValue={query.currency ?? ""}
              maxLength={3}
              pattern="[a-zA-Z]{3}"
              placeholder="Ví dụ: USD"
            />
          </label>
          <Button type="submit">Tìm kiếm</Button>
        </form>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {filter(
            "source_id",
            "Nguồn",
            sources.data?.map((s) => [s.id, s.domain] as const) ?? [],
          )}
          {filter(
            "collection_id",
            "Bộ sưu tập",
            collections.data?.map(
              (c) =>
                [c.id, `${value(c.title)} · ${label(c.data_origin)}`] as const,
            ) ?? [],
          )}
          {filter(
            "product_type",
            "Loại sản phẩm",
            ["ornament", "mug", "plaque", "blanket", "t_shirt", "unknown"].map(
              (v) => [v, label(v)] as const,
            ),
          )}
          {filter(
            "material",
            "Chất liệu",
            ["ceramic", "acrylic", "wood", "fabric", "unknown"].map(
              (v) => [v, label(v)] as const,
            ),
          )}
          {filter(
            "shape",
            "Hình dạng",
            ["circle", "rectangle", "heart", "custom", "unknown"].map(
              (v) => [v, label(v)] as const,
            ),
          )}
          {filter("has_personalization", "Cá nhân hóa", [
            ["true", "Có"],
            ["false", "Không"],
            ["unknown", "Chưa quan sát"],
          ])}
          {filter("extraction_status", "Trạng thái", statusOptions)}
          {filter("data_origin", "Xuất xứ dữ liệu", originOptions)}
        </div>
        {sources.isError && (
          <ErrorState
            error={sources.error}
            retry={() => {
              void sources.refetch();
            }}
          />
        )}
        {collections.isError && (
          <ErrorState
            error={collections.error}
            retry={() => {
              void collections.refetch();
            }}
          />
        )}
        <div className="flex flex-wrap items-end justify-between gap-3">
          {filter("sort", "Sắp xếp", [
            ["last_seen_desc", "Mới ghi nhận nhất"],
            ["first_seen_desc", "Mới phát hiện nhất"],
            ["review_count_desc", "Nhiều nhận xét nhất"],
            ["price_asc", "Giá tăng dần (cùng tiền tệ)"],
            ["title_asc", "Tiêu đề A–Z"],
          ])}
          <div role="group" aria-label="Cách hiển thị" className="flex gap-2">
            <Button
              variant={view === "grid" ? "default" : "outline"}
              aria-pressed={view === "grid"}
              onClick={() => url.set({ view: "grid" }, false)}
            >
              Lưới
            </Button>
            <Button
              variant={view === "table" ? "default" : "outline"}
              aria-pressed={view === "table"}
              onClick={() => url.set({ view: "table" }, false)}
            >
              Bảng
            </Button>
          </div>
          <Button
            variant="ghost"
            onClick={() =>
              url.set(
                Object.fromEntries(
                  [...url.params.keys()]
                    .filter((key) => key !== "view")
                    .map((key) => [key, null]),
                ),
              )
            }
          >
            Xóa bộ lọc
          </Button>
        </div>
        {query.sort === "price_asc" && !query.currency && (
          <p className="notice">
            Chọn tiền tệ để so sánh giá trong cùng bối cảnh. API sẽ từ chối tập
            dữ liệu có tiền tệ không tương thích.
          </p>
        )}
      </section>
      {products.isPending ? (
        <Loading />
      ) : products.isError ? (
        <ErrorState
          error={products.error}
          retry={() => {
            void products.refetch();
          }}
        />
      ) : (
        <>
          <p className="mb-4 text-sm text-neutral-500">
            {products.data.items.length} sản phẩm trên trang này
          </p>
          {products.data.items.length === 0 ? (
            <Empty />
          ) : view === "grid" ? (
            <div className="products-grid">
              {products.data.items.map((p) => (
                <ProductCard key={p.id} product={p} />
              ))}
            </div>
          ) : (
            <div className="table-wrap">
              <table>
                <caption className="sr-only">Sản phẩm thị trường</caption>
                <thead>
                  <tr>
                    <th>Sản phẩm</th>
                    <th>Thông tin & tín hiệu</th>
                    <th>Xuất xứ</th>
                    <th>Nguồn</th>
                  </tr>
                </thead>
                <tbody>
                  {products.data.items.map((p) => (
                    <tr key={p.id}>
                      <td>
                        <Link
                          className="text-link font-medium"
                          href={`/products/${p.id}`}
                          lang="en"
                        >
                          {value(p.title)}
                        </Link>
                      </td>
                      <td>
                        <div className="space-y-2">
                          <ProductFacts product={p} />
                        </div>
                      </td>
                      <td>
                        <Badge status={p.data_origin} />
                      </td>
                      <td>
                        <ExternalLink href={p.source_url}>
                          Xem nguồn
                        </ExternalLink>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <Pagination
            hasMore={products.data.has_more}
            nextCursor={products.data.next_cursor}
            canPrevious={url.canPrevious}
            previous={url.previous}
            next={url.next}
          />
        </>
      )}
    </>
  );
}
