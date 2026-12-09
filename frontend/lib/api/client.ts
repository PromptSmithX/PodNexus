import createClient from "openapi-fetch";
import type { components, paths } from "./generated";

export type ErrorEnvelope = components["schemas"]["ErrorEnvelope"];

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly envelope: ErrorEnvelope,
  ) {
    super(envelope.message);
    this.name = "ApiError";
  }
}

// Generated paths include /api/v1. Accept either the API root or full prefix in the environment.
export const baseUrl = (
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1"
)
  .replace(/\/$/, "")
  .replace(/\/api\/v1$/, "");

export const api = createClient<paths>({ baseUrl });
let demoMode = false;
const listeners = new Set<() => void>();
export const demoStore = {
  subscribe(listener: () => void) {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  },
  getSnapshot: () => demoMode,
  getServerSnapshot: () => false,
};
export function getApiKey() {
  try {
    return (
      localStorage.getItem("pod-api-key") || process.env.NEXT_PUBLIC_API_KEY
    );
  } catch {
    return process.env.NEXT_PUBLIC_API_KEY;
  }
}
api.use({
  onRequest({ request }) {
    const key = getApiKey();
    if (key) request.headers.set("X-API-Key", key);
    return request;
  },
  async onResponse({ response }) {
    const header = response.headers.get("X-Demo-Mode");
    if (header !== null && demoMode !== (header.toLowerCase() === "true")) {
      demoMode = header.toLowerCase() === "true";
      listeners.forEach((listener) => listener());
    }
    if (response.ok) return response;
    const fallback: ErrorEnvelope = {
      code: "request_failed",
      message: "Không thể tải dữ liệu.",
      details: null,
      request_id: response.headers.get("X-Request-ID") ?? "unknown",
    };
    const body: unknown = await response
      .clone()
      .json()
      .catch(() => null);
    const envelope =
      body &&
      typeof body === "object" &&
      "code" in body &&
      "message" in body &&
      "request_id" in body
        ? (body as ErrorEnvelope)
        : fallback;
    throw new ApiError(response.status, envelope);
  },
});
