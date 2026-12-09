import createClient from "openapi-fetch";
import type { components, paths } from "./generated";

export type ErrorEnvelope = components["schemas"]["ErrorEnvelope"];

export class ApiError extends Error {
  constructor(public readonly status: number, public readonly envelope: ErrorEnvelope) {
    super(envelope.message);
    this.name = "ApiError";
  }
}

// Generated paths include /api/v1. Accept either the API root or full prefix in the environment.
const baseUrl = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1")
  .replace(/\/$/, "").replace(/\/api\/v1$/, "");

export const api = createClient<paths>({ baseUrl });
api.use({
  async onResponse({ response }) {
    if (response.ok) return response;
    const fallback: ErrorEnvelope = {
      code: "request_failed", message: "Không thể tải dữ liệu.", details: null,
      request_id: response.headers.get("X-Request-ID") ?? "unknown",
    };
    const body: unknown = await response.clone().json().catch(() => null);
    const envelope = body && typeof body === "object" && "code" in body && "message" in body
      && "request_id" in body ? body as ErrorEnvelope : fallback;
    throw new ApiError(response.status, envelope);
  },
});
