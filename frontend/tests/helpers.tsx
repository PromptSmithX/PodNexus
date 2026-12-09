import type { ReactNode } from "react";
import { render } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fetchMock } from "./setup";
import { page, product, source } from "./fixtures";

export function mount(children: ReactNode) {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0, staleTime: Infinity },
      mutations: { retry: false },
    },
  });
  return {
    ...render(
      <QueryClientProvider client={client}>{children}</QueryClientProvider>,
    ),
    client,
  };
}
export function respond(
  data: unknown,
  status = 200,
  headers: Record<string, string> = {},
) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}
type Handler = (request: Request, url: URL) => Response | Promise<Response>;
export function mockApi(handlers: Record<string, Handler> = {}) {
  fetchMock.mockImplementation(async (input) => {
    const request = input as Request;
    const url = new URL(request.url);
    const handler =
      handlers[`${request.method} ${url.pathname}`] ?? handlers[url.pathname];
    if (handler) return handler(request, url);
    if (url.pathname === "/api/v1/sources") return respond(page([source]));
    if (url.pathname === "/api/v1/collections") return respond(page([]));
    if (url.pathname === "/api/v1/products") return respond(page([product]));
    throw new Error(
      `Unexpected HTTP request: ${request.method} ${url.pathname}`,
    );
  });
}
