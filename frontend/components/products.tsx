"use client";
import Link from "next/link";
import Image from "next/image";
import { ProductFilters } from "./product-filters";
import { useQuery } from "@tanstack/react-query";
import { queries, type ProductQuery, type Schema } from "@/lib/api/queries";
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
  date,
  label,
  money,
  rating,
  value,
} from "./common";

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
    tag: params.get("tag"),
    has_photo_upload: params.has("has_photo_upload")
      ? params.get("has_photo_upload") === "true"
      : undefined,
    is_prompt_eligible: params.has("is_prompt_eligible")
      ? params.get("is_prompt_eligible") === "true"
      : undefined,
    personalization_kind: choice(params.get("personalization_kind"), [
      "choices_and_text",
      "text_only",
      "choices_only",
      "photo_upload",
      "none",
    ]),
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
  const specs = [
    ["Loại", p.product_type],
    ["Chất liệu", p.material],
    ["Hình dạng", p.shape],
  ]
    .filter(([, input]) => input != null)
    .map(([name, input]) => `${name}: ${label(input)}`);
  return (
    <>
      <p className="text-xs text-neutral-500">{p.source_domain}</p>
      <p className="text-xs text-neutral-600">
        {specs.length ? specs.join(" · ") : "Thông số: Chưa thu thập"}
      </p>
      <p className="font-medium">{money(market?.price, market?.currency)}</p>
      <p className="text-xs text-neutral-600">
        Đánh giá: {rating(market?.rating_value)} · Lượt nhận xét:{" "}
        {value(market?.review_count)}
      </p>
      <SalesClaims market={market} />
      <div className="flex flex-wrap gap-1">
        <Badge status={p.extraction_status} />
        <Badge status={p.personalization_coverage} />
        {p.has_photo_upload ? (
          <span className="badge badge-warn">Upload Photo (Loại)</span>
        ) : p.is_prompt_eligible ? (
          <span className="badge badge-ok">Hợp lệ tạo prompt</span>
        ) : null}
      </div>
      {!!p.product_tags?.length && (
        <p className="text-xs text-neutral-600">{p.product_tags.join(" · ")}</p>
      )}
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
        {p.thumbnail_url ? (
          <Image
            src={p.thumbnail_url}
            alt={p.title ?? "Ornament"}
            width={400}
            height={400}
            unoptimized
            className="aspect-square w-full object-contain"
          />
        ) : (
          <ImagePlaceholder image={p.hero_image} title={p.title} />
        )}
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
  const view = url.params.get("view") === "table" ? "table" : "grid";
  return (
    <>
      <PageTitle
        title="Sản phẩm thị trường"
        description="Nghiên cứu dữ liệu đã thu thập, kiểm tra thông số và truy xuất bằng chứng."
      />
      <ProductFilters query={query} />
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
