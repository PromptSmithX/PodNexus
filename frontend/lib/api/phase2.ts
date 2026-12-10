import { api } from "./client";
import type { Schema } from "./queries";
import type { operations } from "./generated";

export type IdeaQuery = NonNullable<
  operations["get_ideas_api_v1_ideas_get"]["parameters"]["query"]
>;
export type OpportunityQuery = NonNullable<
  operations["get_opportunities_api_v1_opportunities_get"]["parameters"]["query"]
>;
export type BlankQuery = NonNullable<
  operations["get_suppliers_id_blanks_api_v1_suppliers__id__blanks_get"]["parameters"]["query"]
>;

async function data<T>(
  request: Promise<{ data?: T; response: Response }>,
): Promise<T> {
  const result = await request;
  if (result.data === undefined) throw new Error("API không trả về dữ liệu.");
  return result.data;
}
type RunCreateInput = Schema<"DevelopmentRunCreate-Input">;
type RunDefaultKey =
  | "profile"
  | "pipeline"
  | "market_mode"
  | "max_muse_submissions"
  | "max_artwork_ideas";
type RunCreateBody = Omit<RunCreateInput, RunDefaultKey> &
  Partial<Pick<RunCreateInput, RunDefaultKey>>;
type PageQuery = { cursor?: string | null; limit?: number };
export const phase2 = {
  ideas: (query: IdeaQuery = {}, signal?: AbortSignal) =>
    data(api.GET("/api/v1/ideas", { params: { query }, signal })),
  opportunities: (query: OpportunityQuery = {}, signal?: AbortSignal) =>
    data(api.GET("/api/v1/opportunities", { params: { query }, signal })),
  opportunity: (id: string, signal?: AbortSignal) =>
    data(
      api.GET("/api/v1/opportunities/{id}", {
        params: { path: { id } },
        signal,
      }),
    ),
  analyze: (id: string) =>
    data(
      api.POST("/api/v1/products/{id}/analyses", {
        params: { path: { id } },
        body: { provider_profile: "mock", policy_version: "manifest.v1" },
      }),
    ),
  match: (id: string, analysis_id: string | null) =>
    data(
      api.POST("/api/v1/opportunities/{id}/matches", {
        params: { path: { id } },
        body: { analysis_id },
      }),
    ),
  blanks: (id: string, query: BlankQuery = {}, signal?: AbortSignal) =>
    data(
      api.GET("/api/v1/suppliers/{id}/blanks", {
        params: { path: { id }, query },
        signal,
      }),
    ),
  blank: (id: string, signal?: AbortSignal) =>
    data(api.GET("/api/v1/blanks/{id}", { params: { path: { id } }, signal })),
  generation: (id: string, signal?: AbortSignal) =>
    data(
      api.GET("/api/v1/image-generations/{generation_id}", {
        params: { path: { generation_id: id } },
        signal,
      }),
    ),
  retryGeneration: (id: string, confirm_ambiguous: boolean) =>
    data(
      api.POST("/api/v1/image-generations/{generation_id}/retry", {
        params: { path: { generation_id: id } },
        body: { confirm_ambiguous },
      }),
    ),
  runs: (query: PageQuery = {}, signal?: AbortSignal) =>
    data(api.GET("/api/v1/development-runs", { params: { query }, signal })),
  run: (id: string, signal?: AbortSignal) =>
    data(
      api.GET("/api/v1/development-runs/{id}", {
        params: { path: { id } },
        signal,
      }),
    ),
  events: (id: string, query: PageQuery = {}, signal?: AbortSignal) =>
    data(
      api.GET("/api/v1/development-runs/{id}/events", {
        params: { path: { id }, query },
        signal,
      }),
    ),
  createRun: (body: RunCreateBody) =>
    data(
      api.POST("/api/v1/development-runs", {
        body: {
          profile: "legacy",
          pipeline: "legacy",
          market_mode: "existing",
          max_muse_submissions: 0,
          max_artwork_ideas: 0,
          ...body,
        },
        headers: { "Idempotency-Key": crypto.randomUUID() },
      }),
    ),
  cancelRun: (id: string) =>
    data(
      api.POST("/api/v1/development-runs/{id}/cancel", {
        params: { path: { id } },
        body: { reason: "Hủy từ trung tâm phát triển" },
      }),
    ),
  retryStage: (id: string, confirm_ambiguous: boolean) =>
    data(
      api.POST("/api/v1/development-jobs/{id}/retry", {
        params: { path: { id } },
        body: { confirm_ambiguous },
      }),
    ),
  providers: (signal?: AbortSignal) =>
    data(api.GET("/api/v1/ai/providers/status", { signal })),
  usage: (query: PageQuery = {}, signal?: AbortSignal) =>
    data(api.GET("/api/v1/ai/usage", { params: { query }, signal })),
  suppliers: (query: PageQuery = {}, signal?: AbortSignal) =>
    data(api.GET("/api/v1/suppliers", { params: { query }, signal })),
  createSupplier: (body: Schema<"SupplierCreate">) =>
    data(api.POST("/api/v1/suppliers", { body })),
  importPreview: (id: string, file: File) =>
    data(
      api.POST("/api/v1/suppliers/{id}/imports/preview", {
        params: { path: { id } },
        body: { file: file as unknown as string },
        bodySerializer: (body) => {
          const form = new FormData();
          form.append("file", body.file as unknown as File);
          return form;
        },
      }),
    ),
  importCommit: (id: string, import_id: string) =>
    data(
      api.POST("/api/v1/suppliers/{id}/imports/{import_id}/commit", {
        params: { path: { id, import_id } },
        body: { confirm: true },
      }),
    ),
  sourcing: (query: PageQuery = {}, signal?: AbortSignal) =>
    data(api.GET("/api/v1/sourcing-requests", { params: { query }, signal })),
  reviewMatch: (id: string, body: Schema<"MatchReview">) =>
    data(
      api.POST("/api/v1/matches/{id}/review", {
        params: { path: { id } },
        body,
      }),
    ),
  idea: (id: string, signal?: AbortSignal) =>
    data(api.GET("/api/v1/ideas/{id}", { params: { path: { id } }, signal })),
  reviewIdea: (id: string, body: Schema<"IdeaReviewCreate">) =>
    data(
      api.POST("/api/v1/ideas/{id}/reviews", {
        params: { path: { id } },
        body,
        headers: { "Idempotency-Key": crypto.randomUUID() },
      }),
    ),
  brief: (id: string, signal?: AbortSignal) =>
    data(
      api.GET("/api/v1/ideas/{id}/brief", { params: { path: { id } }, signal }),
    ),
  briefMarkdown: (id: string) =>
    data(
      api.GET("/api/v1/ideas/{id}/brief.md", {
        params: { path: { id } },
        parseAs: "text",
      }),
    ),
  requestVisuals: (id: string, body: Schema<"IdeaVisualCreate">) =>
    data(
      api.POST("/api/v1/ideas/{id}/visuals", {
        params: { path: { id } },
        body,
      }),
    ),
};
