import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { FaceSwapWorkbench } from "@/components/face-swap";
import * as client from "@/lib/api/client";
import * as api from "@/lib/api/face-swap";

describe("face-swap api helpers", () => {
  it("builds expected image URLs", () => {
    expect(api.faceImageUrl("fs-1")).toContain("/api/v1/face-swaps/fs-1/face");
    expect(api.productImageContentUrl("img-1")).toContain(
      "/api/v1/face-swaps/product-images/img-1/content",
    );
    expect(api.generationOutputUrl("gen-1", 0)).toContain(
      "/api/v1/image-generations/gen-1/outputs/0",
    );
  });

  it("loads product photos from the images endpoint", async () => {
    const fetchMock = vi.fn(async (url: string) => {
      const body = url.includes("/images")
        ? {
            items: [
              { id: "img-1", source_url: "https://cdn/a.webp", storage_key: "ref-1" },
              { id: "img-2", source_url: "https://cdn/b.webp", storage_key: null },
            ],
          }
        : { id: "p-1", title: "Product" };
      return new Response(JSON.stringify(body), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);
    const detail = await api.getProductDetail("p-1");
    expect(detail.title).toBe("Product");
    expect(detail.images).toEqual([
      { id: "img-1", url: "https://cdn/a.webp", storage_key: "ref-1" },
      { id: "img-2", url: "https://cdn/b.webp", storage_key: null },
    ]);
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes("/products/p-1/images"))).toBe(
      true,
    );
    vi.unstubAllGlobals();
  });
});

describe("FaceSwapWorkbench", () => {
  it("renders history and fetches images with X-API-Key", async () => {
    vi.spyOn(client, "getApiKey").mockReturnValue("secret-key");
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      blob: async () => new Blob(["img"], { type: "image/png" }),
    });
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal("URL", {
      ...URL,
      createObjectURL: vi.fn(() => "blob:mock-url"),
      revokeObjectURL: vi.fn(),
    });

    vi.spyOn(api, "listFaceSwaps").mockResolvedValueOnce({
      items: [
        {
          id: "fs-1",
          product_id: "p-1",
          product_image_id: "img-1",
          status: "succeeded",
          reference_ready: true,
          gemini_prompt: "Put face 2 on character 1",
          target_note: "main character",
          image_generation_id: "gen-1",
          output_count: 1,
          print_ready: false,
          mockup_ready: false,
          error: null,
          created_at: "2026-12-21T00:00:00Z",
          finished_at: "2026-12-21T00:01:00Z",
        },
      ],
      next_cursor: null,
    });

    render(<FaceSwapWorkbench />);

    await waitFor(() => {
      expect(screen.getAllByText("Hoàn thành").length).toBeGreaterThan(0);
    });
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/api/v1/image-generations/gen-1/outputs/0"),
      expect.objectContaining({ headers: { "X-API-Key": "secret-key" } }),
    );
    vi.unstubAllGlobals();
  });

  it("handles template states (none -> create, drawing, ready) and swatches + text maxLength", async () => {
    vi.spyOn(api, "listFaceSwaps").mockResolvedValue({ items: [], next_cursor: null });
    vi.spyOn(api, "searchProducts").mockResolvedValue({
      items: [{ id: "p-1", title: "Custom Photo Tee" }],
    });
    vi.spyOn(api, "getProductDetail").mockResolvedValue({
      id: "p-1",
      title: "Custom Photo Tee",
      images: [{ id: "img-1", url: "https://example.com/a.jpg", storage_key: null }],
    });
    vi.spyOn(api, "getFaceTemplate")
      .mockResolvedValueOnce(null)
      .mockResolvedValueOnce({
        id: "tpl-1",
        product_id: "p-1",
        status: "ready",
        options: [
          {
            field_key: "bg_color",
            kind: "other",
            label: "Choose Design Color",
            choices: [
              { key: "blue", label: "Xanh", hex: "#0000FF" },
              { key: "red", label: "Đỏ", hex: "#FF0000" },
            ],
          },
          {
            field_key: "skin",
            kind: "other",
            label: "Choose Skin Tone",
            choices: [{ key: "Skin 02", label: "Skin 02", description: "Fair skin tone" }],
          },
        ],
        text_fields: [{ field_key: "name", label: "Tên", placeholder: "Nhập tên", max_length: 12 }],
        mockup_status: "ready",
        created_at: "2026-12-21T00:00:00Z",
      });
    const createTplSpy = vi.spyOn(api, "createOrRedrawFaceTemplate").mockResolvedValue({
      id: "tpl-1",
      product_id: "p-1",
      status: "drawing",
      options: [],
      text_fields: [],
      mockup_status: "none",
      created_at: "2026-12-21T00:00:00Z",
    });

    render(<FaceSwapWorkbench />);

    const select = await screen.findByRole("combobox", { name: "Chọn sản phẩm" });
    await waitFor(() => {
      expect(screen.getByRole("option", { name: "Custom Photo Tee" })).toBeInTheDocument();
    });
    fireEvent.change(select, { target: { value: "p-1" } });

    await waitFor(() => {
      expect(screen.getByText("Tạo thiết kế mẫu")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText("Tạo thiết kế mẫu"));

    await waitFor(() => {
      expect(createTplSpy).toHaveBeenCalledWith("p-1");
      expect(screen.getByText("Đang vẽ thiết kế mẫu...")).toBeInTheDocument();
    });

    // Re-select product to load ready template
    fireEvent.change(select, { target: { value: "" } });
    fireEvent.change(select, { target: { value: "p-1" } });

    await waitFor(() => {
      expect(screen.getByLabelText("Xanh")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Fair" })).toBeInTheDocument();
      expect(screen.getByPlaceholderText("Nhập tên")).toHaveAttribute("maxLength", "12");
    });

    fireEvent.click(screen.getByRole("button", { name: /Quản lý mẫu thiết kế/ }));
    expect(screen.getByText("Vẽ lại thiết kế mẫu")).toBeInTheDocument();
  });

  it("renders mockup preview by default, print tab, and hides advanced details until opened", async () => {
    vi.spyOn(client, "getApiKey").mockReturnValue("secret-key");
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      blob: async () => new Blob(["img"], { type: "image/png" }),
    });
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal("URL", {
      ...URL,
      createObjectURL: vi.fn(() => "blob:mock-url"),
      revokeObjectURL: vi.fn(),
    });

    vi.spyOn(api, "searchProducts").mockResolvedValue({ items: [] });
    vi.spyOn(api, "listFaceSwaps").mockResolvedValue({
      items: [
        {
          id: "fs-print",
          product_id: "p-1",
          product_image_id: "img-1",
          status: "succeeded",
          reference_ready: true,
          options: { bg_color: "blue" },
          name_text: "Leo",
          gemini_prompt: "Swap face to Leo",
          output_count: 1,
          print_ready: true,
          mockup_ready: true,
          print_meta: { w: 1650, h: 1200, dpi: 300, inches: 5.5 },
          error: null,
          created_at: "2026-12-21T00:00:00Z",
        },
      ],
      next_cursor: null,
    });

    render(<FaceSwapWorkbench />);

    await waitFor(() => {
      expect(screen.getByAltText("Mockup sản phẩm")).toBeInTheDocument();
      expect(screen.getByText("Tải file in PNG")).toHaveAttribute("href", "blob:mock-url");
    });

    expect(screen.queryByText(/300 DPI/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Chi tiết nâng cao/ }));
    expect(screen.getByText(/1650 × 1200 px/)).toBeInTheDocument();
    expect(screen.getByText("Swap face to Leo")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText("Tải lớp mực trắng (PNG)")).toHaveAttribute(
        "href",
        "blob:mock-url",
      );
    });

    fireEvent.click(screen.getByRole("button", { name: "File in" }));
    await waitFor(() => {
      expect(screen.getByAltText("File in PNG")).toBeInTheDocument();
    });
    vi.unstubAllGlobals();
  });

  it("renders empty product message when no products exist", async () => {
    const searchSpy = vi.spyOn(api, "searchProducts").mockResolvedValueOnce({ items: [] });
    vi.spyOn(api, "listFaceSwaps").mockResolvedValue({ items: [], next_cursor: null });

    render(<FaceSwapWorkbench />);

    await waitFor(() => {
      expect(searchSpy).toHaveBeenCalledWith("");
      expect(screen.getByText("Chưa có sản phẩm nào có ảnh mẫu.")).toBeInTheDocument();
    });
  });

  it("renders retry button on failed items", async () => {
    const retrySpy = vi.spyOn(api, "retryFaceSwap").mockResolvedValue({
      id: "fs-1",
      product_id: "p-1",
      product_image_id: "img-1",
      status: "prompting",
      reference_ready: true,
      gemini_prompt: null,
      target_note: null,
      image_generation_id: null,
      output_count: 0,
      print_ready: false,
      mockup_ready: false,
      error: null,
      created_at: "2026-12-21T00:00:00Z",
      finished_at: null,
    });
    vi.spyOn(api, "searchProducts").mockResolvedValue({ items: [] });
    vi.spyOn(api, "listFaceSwaps").mockResolvedValue({
      items: [
        {
          id: "fs-1",
          product_id: "p-1",
          product_image_id: "img-1",
          status: "failed",
          reference_ready: false,
          gemini_prompt: null,
          target_note: null,
          image_generation_id: null,
          output_count: 0,
          print_ready: false,
          mockup_ready: false,
          error: { code: "err", message: "Lỗi thử" },
          created_at: "2026-12-21T00:00:00Z",
          finished_at: "2026-12-21T00:01:00Z",
        },
      ],
      next_cursor: null,
    });

    render(<FaceSwapWorkbench />);

    await waitFor(() => {
      expect(screen.getByText("Thử lại")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText("Thử lại"));
    await waitFor(() => {
      expect(retrySpy).toHaveBeenCalledWith("fs-1");
    });
  });
});
