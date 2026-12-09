import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Overview } from "@/components/overview";
import { Settings } from "@/components/settings";
import { DemoBanner } from "@/components/providers";
import { queries, type Schema } from "@/lib/api/queries";
import { counters, page, source, time } from "./fixtures";
import { mockApi, mount, respond } from "./helpers";
import { navigate } from "./navigation";
import { fetchMock } from "./setup";

describe("overview and connection", () => {
  it.each([
    [null, null, "Khoảng thống kê: Toàn bộ thời gian"],
    [null, time, "Khoảng thống kê: Từ đầu →"],
    [time, null, "→ Hiện tại"],
  ])(
    "describes unbounded time windows without missing-data labels",
    async (from_at, to_at, expected) => {
      navigate("/");
      mockApi({
        "/api/v1/dashboard/summary": () =>
          respond({
            from_at,
            to_at,
            by_origin: [],
            sources: [],
            recent_runs: [],
            errors: [],
          } satisfies Schema<"DashboardSummary">),
      });
      mount(<Overview />);
      const range = await screen.findByText((text) =>
        text.startsWith("Khoảng thống kê:"),
      );
      expect(range).toHaveTextContent(expected!);
      expect(range).not.toHaveTextContent("Chưa thu thập");
    },
  );
  it("keeps fixture/live metrics separate with drill-down links", async () => {
    navigate("/");
    const group: Schema<"OriginSummary"> = {
      data_origin: "fixture",
      unique_products: 2,
      newly_discovered: 1,
      detail_complete: 1,
      detail_partial: 1,
      personalization_observed: 0,
      jobs_failed: 0,
      jobs_blocked: 0,
      counters,
      missing_fields: {},
      last_updated_at: time,
    };
    const summary: Schema<"DashboardSummary"> = {
      from_at: time,
      to_at: time,
      by_origin: [
        group,
        { ...group, data_origin: "authorized_live", unique_products: 9 },
      ],
      sources: [source],
      recent_runs: [],
      errors: [],
    };
    mockApi({ "/api/v1/dashboard/summary": () => respond(summary) });
    mount(<Overview />);
    expect(await screen.findByText("Demo / fixture")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /Sản phẩm duy nhất 2 Xem dữ liệu/ }),
    ).toHaveAttribute("href", "/products?data_origin=fixture");
    expect(
      screen.getByRole("link", { name: /Sản phẩm duy nhất 9 Xem dữ liệu/ }),
    ).toHaveAttribute("href", "/products?data_origin=authorized_live");
    expect(screen.queryByText("11")).not.toBeInTheDocument();
  });
  it("stores optional API key and sends it through the typed client", async () => {
    mockApi();
    mount(<Settings />);
    await screen.findByText(/Đã kết nối API/);
    fireEvent.change(screen.getByLabelText("API key tùy chọn"), {
      target: { value: "test-key" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Lưu kết nối" }));
    expect(
      await screen.findByText("Đã lưu API key trên trình duyệt này."),
    ).toBeInTheDocument();
    expect(localStorage.getItem("pod-api-key")).toBe("test-key");
    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(
          ([r]) => (r as Request).headers.get("X-API-Key") === "test-key",
        ),
      ).toBe(true),
    );
  });
  it("uses X-Demo-Mode response header to show the demo banner", async () => {
    mockApi({
      "/api/v1/sources": () =>
        respond(page([]), 200, { "X-Demo-Mode": "true" }),
    });
    mount(<DemoBanner />);
    await act(async () => {
      await queries.sources();
    });
    expect(screen.getByRole("status")).toHaveTextContent("Demo mode");
    mockApi({
      "/api/v1/sources": () =>
        respond(page([]), 200, { "X-Demo-Mode": "false" }),
    });
    await act(async () => {
      await queries.sources();
    });
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});
