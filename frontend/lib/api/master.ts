import createClient from "openapi-fetch";
import { baseUrl, getApiKey } from "./client";
import type { paths } from "./generated";
import type { Schema } from "./queries";

const client = createClient<paths>({ baseUrl });
client.use({
  onRequest({ request }) {
    const key = getApiKey();
    if (key) request.headers.set("X-API-Key", key);
    return request;
  },
  async onResponse({ response }) {
    if (response.ok) return response;
    const body: unknown = await response
      .clone()
      .json()
      .catch(() => null);
    const error = body && typeof body === "object" ? body : {};
    const message =
      "message" in error && typeof error.message === "string"
        ? error.message
        : "Không thể thực hiện yêu cầu.";
    const action =
      "action" in error && typeof error.action === "string" ? error.action : "";
    throw new Error([message, action].filter(Boolean).join(" "));
  },
});
async function data<T>(request: Promise<{ data?: T }>): Promise<T> {
  const result = await request;
  if (result.data === undefined) throw new Error("API không trả về dữ liệu.");
  return result.data;
}
export const master = {
  schedule: (signal?: AbortSignal) =>
    data(client.GET("/api/v1/automation/schedule", { signal })),
  setSchedule: (body: Schema<"AutomationScheduleV1">) =>
    data(client.PUT("/api/v1/automation/schedule", { body })),
  status: (signal?: AbortSignal) =>
    data(client.GET("/api/v1/setup/status", { signal })),
  connection: (
    provider: Schema<"ConnectionStatusV1">["provider"],
    body: Schema<"ConnectionUpdateV1">,
  ) =>
    data(
      client.PUT("/api/v1/settings/connections/{provider}", {
        params: { path: { provider } },
        body,
      }),
    ),
  check: (provider: Schema<"ConnectionStatusV1">["provider"], live: boolean) =>
    data(
      client.POST("/api/v1/settings/connections/{provider}/check", {
        params: { path: { provider }, query: { live } },
      }),
    ),
  budgets: (body: Schema<"BudgetSettingsV1-Input">) =>
    data(client.PUT("/api/v1/settings/budgets", { body })),
  run: (body: Schema<"DevelopmentRunCreate-Input">, key: string) =>
    data(
      client.POST("/api/v1/development-runs", {
        body,
        headers: { "Idempotency-Key": key },
      }),
    ),
  resume: (id: string) =>
    data(
      client.POST("/api/v1/development-runs/{id}/resume", {
        params: { path: { id } },
      }),
    ),
  plan: (id: string, signal?: AbortSignal) =>
    data(
      client.GET("/api/v1/ideas/{id}/artwork-plan", {
        params: { path: { id } },
        signal,
      }),
    ),
  assets: (id: string, signal?: AbortSignal) =>
    data(
      client.GET("/api/v1/ideas/{id}/artwork-assets", {
        params: { path: { id } },
        signal,
      }),
    ),
  qa: (id: string, signal?: AbortSignal) =>
    data(
      client.GET("/api/v1/ideas/{id}/artwork-qa", {
        params: { path: { id } },
        signal,
      }),
    ),
  packages: (id: string, signal?: AbortSignal) =>
    data(
      client.GET("/api/v1/ideas/{id}/packages", {
        params: { path: { id } },
        signal,
      }),
    ),
  retry: (id: string, task_key: string, confirm_ambiguous: boolean) =>
    data(
      client.POST("/api/v1/ideas/{id}/artwork-tasks/{task_key}/retry", {
        params: { path: { id, task_key } },
        body: { confirm_ambiguous },
      }),
    ),
  preview: (
    id: string,
    body: Schema<"ArtworkPreviewV1">,
    signal?: AbortSignal,
  ) =>
    data(
      client.POST("/api/v1/ideas/{id}/artwork-preview", {
        params: { path: { id } },
        body,
        parseAs: "blob",
        signal,
      }),
    ),
  mockup: (
    id: string,
    body: Schema<"ArtworkPreviewV1">,
    signal?: AbortSignal,
  ) =>
    data(
      client.POST("/api/v1/ideas/{id}/artwork-mockup", {
        params: { path: { id } },
        body,
        parseAs: "blob",
        signal,
      }),
    ),
  stack: (id: string, signal?: AbortSignal) =>
    data(
      client.GET("/api/v1/ideas/{id}/artwork-stack", {
        params: { path: { id } },
        signal,
      }),
    ),
  font: (font_id: string, signal?: AbortSignal) =>
    data(
      client.GET("/api/v1/artwork-fonts/{font_id}", {
        params: { path: { font_id } },
        parseAs: "arrayBuffer",
        signal,
      }),
    ),
  asset: (asset_id: string, signal?: AbortSignal) =>
    data(
      client.GET("/api/v1/artwork-assets/{asset_id}/content", {
        params: { path: { asset_id } },
        parseAs: "blob",
        signal,
      }),
    ),
  download: (id: string, package_id: string) =>
    data(
      client.GET("/api/v1/ideas/{id}/packages/{package_id}/download", {
        params: { path: { id, package_id } },
        parseAs: "blob",
      }),
    ),
  syncs: (id: string, signal?: AbortSignal) =>
    data(
      client.GET("/api/v1/suppliers/{id}/sync-runs", {
        params: { path: { id } },
        signal,
      }),
    ),
  sync: (id: string) =>
    data(
      client.POST("/api/v1/suppliers/{id}/sync-runs", {
        params: { path: { id } },
      }),
    ),
};

export function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
