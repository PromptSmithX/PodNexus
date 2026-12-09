import { fireEvent, screen, waitFor } from "@testing-library/react";
import { File as NodeFile } from "node:buffer";
import { describe, expect, it, vi } from "vitest";
import { BulkApprove, IdeaReviewActions } from "@/components/idea-review";
import { ZoneOverlay } from "@/components/idea-layout";
import { SupplierImport } from "@/components/supplier-import";
import { StageRetry } from "@/components/development-runs";
import { ProviderStatus } from "@/components/ai-settings";
import { FixtureBanner } from "@/components/phase2-common";
import type { Schema } from "@/lib/api/queries";
import { mockApi, mount, respond } from "./helpers";
import { time } from "./fixtures";
import { fetchMock } from "./setup";

describe("Phase 2 review and operational actions (SYNTHETIC fixtures)", () => {
  it("reports each bulk review result including stale revisions", async () => {
    mockApi({
      "POST /api/v1/ideas/a/reviews": () => respond({ id: "review-a" }),
      "POST /api/v1/ideas/b/reviews": () =>
        respond(
          {
            code: "stale_revision",
            message: "Phiên bản đã thay đổi",
            request_id: "test",
            details: null,
          },
          409,
        ),
    });
    mount(
      <BulkApprove
        items={[
          { id: "a", current_revision_id: "r-a" },
          { id: "b", current_revision_id: "r-b" },
        ]}
        onReviewed={vi.fn()}
      />,
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Phê duyệt đã chọn (2)" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Xác nhận phê duyệt" }));
    expect(await screen.findByText("a: Đã phê duyệt")).toBeInTheDocument();
    expect(
      await screen.findByText("b: Lỗi: Phiên bản đã thay đổi"),
    ).toBeInTheDocument();
  });
  it("requires a rejection code and nonblank explanation", async () => {
    mockApi({
      "POST /api/v1/ideas/a/reviews": async (request) => {
        expect(await request.json()).toMatchObject({
          decision: "rejected",
          reason_code: "layout",
          reason_text: "SYNTHETIC needs larger names",
        });
        return respond({ id: "review" });
      },
    });
    mount(
      <IdeaReviewActions
        id="a"
        revisionId="r"
        canApprove
        onReviewed={vi.fn()}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Từ chối" }));
    expect(screen.getByLabelText("Mã lý do")).toBeRequired();
    expect(screen.getByLabelText("Giải thích")).toBeRequired();
    fireEvent.change(screen.getByLabelText("Mã lý do"), {
      target: { value: "layout" },
    });
    fireEvent.change(screen.getByLabelText("Giải thích"), {
      target: { value: "   " },
    });
    fireEvent.submit(
      screen.getByRole("button", { name: "Xác nhận" }).closest("form")!,
    );
    expect(fetchMock).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Giải thích"), {
      target: { value: "SYNTHETIC needs larger names" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Xác nhận" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());
  });
  it("shows stale revision recovery text", async () => {
    mockApi({
      "POST /api/v1/ideas/a/reviews": () =>
        respond(
          {
            code: "stale_revision",
            message: "stale revision",
            request_id: "test",
            details: null,
          },
          409,
        ),
    });
    mount(
      <IdeaReviewActions
        id="a"
        revisionId="r"
        canApprove
        onReviewed={vi.fn()}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Lưu" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Tải lại trước khi duyệt",
    );
  });
  it("draws persisted normalized zone rectangles and blocks unknown mm canvas", () => {
    const layout: Schema<"IdeaLayoutV1"> = {
      coordinate_system: "normalized_0_1",
      print_region: "front",
      template_revision_id: null,
      zones: [
        { id: "SYNTHETIC names", rect: [0.1, 0.6, 0.8, 0.2], asset_keys: [] },
      ],
      layout_variants: [],
    };
    const view = mount(<ZoneOverlay layout={layout} />);
    expect(screen.getByTestId("layout-zone")).toHaveAttribute("x", "0.1");
    expect(screen.getByTestId("layout-zone")).toHaveAttribute("height", "0.2");
    view.rerender(
      <ZoneOverlay layout={{ ...layout, coordinate_system: "mm" }} />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Chưa có kích thước canvas",
    );
  });
  it("requires preview and explicit confirmation before committing a CSV", async () => {
    const preview: Schema<"ImportPreview"> = {
      id: "import",
      supplier_id: "supplier",
      status: "previewed",
      row_count: 1,
      report: { issues: [], duplicates: [] },
      data_origin: "fixture",
      created_at: time,
    };
    mockApi({
      "POST /api/v1/suppliers/supplier/imports/preview": async (request) => {
        expect((await request.formData()).get("file")).toBeTruthy();
        return respond(preview);
      },
      "POST /api/v1/suppliers/supplier/imports/import/commit": async (
        request,
      ) => {
        expect(await request.json()).toEqual({ confirm: true });
        return respond({ ...preview, status: "committed" });
      },
    });
    mount(<SupplierImport supplierId="supplier" onCommitted={vi.fn()} />);
    expect(
      screen.queryByRole("button", { name: "Ghi catalog" }),
    ).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("File CSV / JSON"), {
      target: {
        files: [
          new NodeFile(["SYNTHETIC"], "catalog.csv", { type: "text/csv" }),
        ],
      },
    });
    const commit = await screen.findByRole("button", { name: "Ghi catalog" });
    expect(commit).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(commit);
    expect(await screen.findByText(/Đã ghi catalog/)).toBeInTheDocument();
  });
  it("confirms an ambiguous retry before sending and sets the explicit flag", async () => {
    mockApi({
      "POST /api/v1/development-jobs/job/retry": async (request) => {
        expect(await request.json()).toEqual({ confirm_ambiguous: true });
        return respond({ id: "job", run_id: "run", state: "queued" });
      },
    });
    mount(<StageRetry id="job" ambiguous onRetried={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Thử lại bước" }));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.getByText(/phát sinh chi phí/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Tôi hiểu, gửi lại" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());
  });
  it("renders only declared status fields and translates reasons without leaking unexpected secrets", async () => {
    const provider: Schema<"AIProviderStatus"> = {
      operation: "vision",
      provider: "mock",
      model: null,
      ready: false,
      reason_codes: ["ai_live_disabled"],
    };
    mockApi({
      "/api/v1/ai/providers/status": () =>
        respond([{ ...provider, api_key: "DO-NOT-RENDER-SECRET" }]),
    });
    mount(<ProviderStatus />);
    expect(await screen.findByText("AI live đang tắt")).toBeInTheDocument();
    expect(screen.queryByText(/DO-NOT-RENDER/)).not.toBeInTheDocument();
  });
  it("labels fixture records explicitly", () => {
    mount(<FixtureBanner origin="fixture" />);
    expect(screen.getByRole("status")).toHaveTextContent("FIXTURE · SYNTHETIC");
  });
});
