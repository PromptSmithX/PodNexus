"use client";
import { useId } from "react";
import { useQuery } from "@tanstack/react-query";
import { allPages, queries, type ProductQuery } from "@/lib/api/queries";
import { useUrlState } from "@/lib/url-state";
import {
  ErrorState,
  SelectFilter,
  collectionName,
  label,
  originOptions,
  statusOptions,
} from "./common";
import { Button } from "./ui/button";

export function ProductFilters({ query }: { query: ProductQuery }) {
  const url = useUrlState();
  const moreFiltersId = useId();
  const expanded = url.params.get("filters") === "more";
  const advancedKeys = [
    "collection_id",
    "shape",
    "has_personalization",
    "has_photo_upload",
    "is_prompt_eligible",
    "personalization_kind",
    "tag",
    "extraction_status",
    "currency",
  ];
  const activeCount = [
    "q",
    "source_id",
    "product_type",
    "material",
    "data_origin",
    ...advancedKeys,
  ].filter((key) => url.params.get(key)).length;
  const advancedCount = advancedKeys.filter((key) =>
    url.params.get(key),
  ).length;
  const view = url.params.get("view") === "table" ? "table" : "grid";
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
  const filter = (
    key: string,
    title: string,
    options: readonly (readonly [string, string])[],
  ) => (
    <SelectFilter
      key={key}
      label={title}
      value={key === "sort" ? query.sort! : (url.params.get(key) ?? "")}
      all={key === "sort" ? null : "Tất cả"}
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
    <section aria-label="Bộ lọc sản phẩm" className="panel mb-5 !p-4">
      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          url.set({
            q: String(data.get("q") ?? ""),
            tag: String(data.get("tag") ?? "").trim(),
            currency: String(data.get("currency") ?? "").toUpperCase(),
          });
        }}
      >
        <div className="products-search-row">
          <label className="field min-w-0">
            <span>Tìm tiêu đề / mô tả</span>
            <input
              key={query.q}
              name="q"
              type="search"
              defaultValue={query.q ?? ""}
              placeholder="Tìm sản phẩm…"
            />
          </label>
          <Button type="submit">Tìm kiếm</Button>
          {filter("sort", "Sắp xếp", [
            ["last_seen_desc", "Lần thấy gần nhất"],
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
        </div>
        <div className="products-filter-row">
          {filter(
            "source_id",
            "Nguồn",
            sources.data?.map((s) => [s.id, s.domain] as const) ?? [],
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
          {filter("data_origin", "Xuất xứ dữ liệu", originOptions)}
          <div className="grid gap-1">
            <p className="text-xs text-neutral-500" aria-live="polite">
              {activeCount} bộ lọc đang dùng
            </p>
            <div className="flex flex-wrap gap-1">
              <Button
                size="sm"
                variant="outline"
                aria-expanded={expanded}
                aria-controls={moreFiltersId}
                onClick={() =>
                  url.set({ filters: expanded ? null : "more" }, false)
                }
              >
                Bộ lọc khác{advancedCount ? ` (${advancedCount})` : ""}
              </Button>
              <Button
                size="sm"
                variant="ghost"
                onClick={() =>
                  url.set(
                    Object.fromEntries(
                      [...url.params.keys()]
                        .filter((key) => key !== "view" && key !== "filters")
                        .map((key) => [key, null]),
                    ),
                  )
                }
              >
                Xóa bộ lọc
              </Button>
            </div>
          </div>
        </div>
        <div
          id={moreFiltersId}
          hidden={!expanded}
          className={
            expanded
              ? "grid grid-cols-2 gap-3 border-t border-neutral-200 pt-3 lg:grid-cols-5"
              : "hidden"
          }
        >
          {filter(
            "collection_id",
            "Bộ sưu tập",
            collections.data?.map(
              (c) =>
                [
                  c.id,
                  `${collectionName(c)}${c.title?.trim() ? "" : " (chưa có tiêu đề)"} · ${label(c.data_origin)}`,
                ] as const,
            ) ?? [],
          )}
          {filter(
            "shape",
            "Hình dạng",
            ["circle", "rectangle", "heart", "custom", "unknown"].map(
              (v) => [v, label(v)] as const,
            ),
          )}
          {filter("has_photo_upload", "Upload Photo (Loại)", [
            ["true", "Có"],
            ["false", "Không"],
          ])}
          {filter("is_prompt_eligible", "Hợp lệ tạo prompt", [
            ["true", "Có"],
            ["false", "Không"],
          ])}
          {filter("personalization_kind", "Kiểu cá nhân hóa", [
            ["choices_and_text", "Tùy chọn và chữ"],
            ["text_only", "Chữ"],
            ["choices_only", "Tùy chọn"],
            ["photo_upload", "Upload Photo"],
            ["none", "Không"],
          ])}
          <label className="field">
            <span>Tag</span>
            <input
              name="tag"
              key={query.tag}
              defaultValue={query.tag ?? ""}
              placeholder="material, occasion, theme"
            />
          </label>
          {filter("has_personalization", "Cá nhân hóa", [
            ["true", "Có"],
            ["false", "Không"],
            ["unknown", "Chưa quan sát"],
          ])}
          {filter("extraction_status", "Trạng thái", statusOptions)}
          <label className="field">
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
        </div>
        {query.sort === "price_asc" && !query.currency && (
          <p className="notice">
            Chọn tiền tệ trong “Bộ lọc khác” để so sánh giá trong cùng bối cảnh.
            API sẽ từ chối tập dữ liệu có tiền tệ không tương thích.
          </p>
        )}
      </form>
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
    </section>
  );
}
