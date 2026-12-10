import { api } from "./client";
import type { components, operations } from "./generated";

// Keep the established read-model alias when OpenAPI separates input/output schemas.
type Schemas = components["schemas"] & {
  ProductIdeaSpecV1: components["schemas"]["ProductIdeaSpecV1-Output"];
};
export type Schema<K extends keyof Schemas> = Schemas[K];
export type ProductQuery = NonNullable<
  operations["products_api_v1_products_get"]["parameters"]["query"]
>;
export type RunQuery = NonNullable<
  operations["runs_api_v1_crawl_runs_get"]["parameters"]["query"]
>;
type CursorQuery = { cursor?: string | null; limit?: number };
async function data<T>(
  request: Promise<{ data?: T; response: Response }>,
): Promise<T> {
  const result = await request;
  if (result.data === undefined) throw new Error("API không trả về dữ liệu.");
  return result.data;
}
export const queries = {
  products: (query: ProductQuery, signal?: AbortSignal) =>
    data(api.GET("/api/v1/products", { params: { query }, signal })),
  product: (id: string, signal?: AbortSignal) =>
    data(
      api.GET("/api/v1/products/{id}", { params: { path: { id } }, signal }),
    ),
  sources: (query: CursorQuery = {}, signal?: AbortSignal) =>
    data(api.GET("/api/v1/sources", { params: { query }, signal })),
  source: (id: string, signal?: AbortSignal) =>
    data(api.GET("/api/v1/sources/{id}", { params: { path: { id } }, signal })),
  collections: (
    query: CursorQuery & {
      source_id?: string | null;
      data_origin?: Schema<"DataOrigin"> | null;
    } = {},
    signal?: AbortSignal,
  ) => data(api.GET("/api/v1/collections", { params: { query }, signal })),
  summary: (from_at?: string, to_at?: string, signal?: AbortSignal) =>
    data(
      api.GET("/api/v1/dashboard/summary", {
        params: { query: { from_at, to_at } },
        signal,
      }),
    ),
  runs: (query: RunQuery, signal?: AbortSignal) =>
    data(api.GET("/api/v1/crawl-runs", { params: { query }, signal })),
  run: (id: string, query: CursorQuery, signal?: AbortSignal) =>
    data(
      api.GET("/api/v1/crawl-runs/{id}", {
        params: { path: { id }, query },
        signal,
      }),
    ),
  images: (id: string, query: CursorQuery, signal?: AbortSignal) =>
    data(
      api.GET("/api/v1/products/{id}/images", {
        params: { path: { id }, query },
        signal,
      }),
    ),
  personalization: (id: string, signal?: AbortSignal) =>
    data(
      api.GET("/api/v1/products/{id}/personalization", {
        params: { path: { id } },
        signal,
      }),
    ),
  evidence: (
    id: string,
    query: CursorQuery & { field_path?: string },
    signal?: AbortSignal,
  ) =>
    data(
      api.GET("/api/v1/products/{id}/evidence", {
        params: { path: { id }, query },
        signal,
      }),
    ),
  snapshots: (
    id: string,
    query: CursorQuery & { context_key?: string },
    signal?: AbortSignal,
  ) =>
    data(
      api.GET("/api/v1/products/{id}/snapshots", {
        params: { path: { id }, query },
        signal,
      }),
    ),
  export: (id: string) =>
    data(api.GET("/api/v1/products/{id}/export", { params: { path: { id } } })),
  createRun: (body: Schema<"CrawlRunCreate">) =>
    data(api.POST("/api/v1/crawl-runs", { body })),
  cancelRun: (id: string) =>
    data(
      api.POST("/api/v1/crawl-runs/{id}/cancel", {
        params: { path: { id } },
        body: { reason: "Hủy từ giao diện nghiên cứu" },
      }),
    ),
  retryJob: (id: string) =>
    data(
      api.POST("/api/v1/crawl-jobs/{id}/retry", {
        params: { path: { id } },
        body: { reason: "Thử lại từ giao diện nghiên cứu" },
      }),
    ),
};

// Filter pickers must include every registry page, without silently truncating at 100.
export async function allPages<T>(
  load: (
    cursor?: string,
  ) => Promise<{ items: T[]; has_more: boolean; next_cursor: string | null }>,
) {
  const items: T[] = [];
  const seen = new Set<string>();
  let cursor: string | undefined;
  do {
    const page = await load(cursor);
    items.push(...page.items);
    if (!page.has_more) return items;
    if (!page.next_cursor || seen.has(page.next_cursor))
      throw new Error("Cursor phân trang không hợp lệ. Vui lòng thử lại.");
    seen.add(page.next_cursor);
    cursor = page.next_cursor;
  } while (true);
}
export const activeRun = (status?: string) =>
  status === "queued" || status === "running";
