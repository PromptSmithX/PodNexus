import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Images, connectionLabel } from "@/components/images";
import type { MuseStatus } from "@/lib/api/images";

afterEach(() => vi.unstubAllGlobals());

function mount(
  connection: MuseStatus["connection"] = "ready",
  ambiguous = false,
) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      const body = url.endsWith("/muse/status")
        ? { muse4ai: "running", connection, message: null }
        : {
            items: ambiguous
              ? [
                  {
                    id: "generation-1",
                    prompt: "Test prompt",
                    mode: "text",
                    repeat: 1,
                    status: "ambiguous",
                    outputs: [],
                    error: {
                      code: "submit_ambiguous",
                      message: "Kiểm tra trong Muse.",
                    },
                    created_at: "2026-12-09T00:00:00Z",
                    finished_at: null,
                  },
                ]
              : [],
            limit: 12,
            has_more: false,
            next_cursor: null,
          };
      return new Response(JSON.stringify(body), { status: 200 });
    }),
  );
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <Images />
    </QueryClientProvider>,
  );
  return calls;
}

describe("Muse image generation", () => {
  it("shows the connection states", () => {
    expect(
      connectionLabel({ muse4ai: "outdated", connection: "error" }),
    ).toContain("khác đang chạy");
    expect(
      connectionLabel({ muse4ai: "starting", connection: "error" }),
    ).toContain("khởi động");
    expect(
      connectionLabel({ muse4ai: "running", connection: "quota_limited" }),
    ).toBe("Hết lượt");
  });
  it("disables submission until Muse is ready", async () => {
    mount("needs_login");
    await screen.findByText("Cần đăng nhập");
    fireEvent.change(screen.getByLabelText("Mô tả ảnh"), {
      target: { value: "Example image" },
    });
    expect(screen.getByRole("button", { name: "Tạo ảnh" })).toBeDisabled();
  });
  it("submits prompt and repeat as multipart", async () => {
    const calls = mount();
    await screen.findByText("Sẵn sàng");
    fireEvent.change(screen.getByLabelText("Mô tả ảnh"), {
      target: { value: "Example image" },
    });
    fireEvent.change(screen.getByLabelText("Số ảnh"), {
      target: { value: "3" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Tạo ảnh" }));
    await waitFor(() =>
      expect(calls.some((c) => c.init?.method === "POST")).toBe(true),
    );
    const data = calls.find((c) => c.init?.method === "POST")?.init
      ?.body as FormData;
    expect(data.get("prompt")).toBe("Example image");
    expect(data.get("repeat")).toBe("3");
  });
  it("requires an explicit second action before retrying ambiguous submission", async () => {
    const calls = mount("ready", true);
    fireEvent.click(
      await screen.findByRole("button", { name: "Tôi muốn gửi lại" }),
    );
    expect(calls.some((c) => c.init?.method === "POST")).toBe(false);
    fireEvent.click(
      screen.getByRole("button", {
        name: "Tôi đã kiểm tra, chấp nhận tạo trùng",
      }),
    );
    await waitFor(() =>
      expect(calls.some((c) => c.init?.method === "POST")).toBe(true),
    );
    expect(
      JSON.parse(
        calls.find((c) => c.init?.method === "POST")?.init?.body as string,
      ),
    ).toEqual({ confirm_ambiguous: true });
  });
});
