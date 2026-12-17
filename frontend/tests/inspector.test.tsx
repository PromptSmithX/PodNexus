import { fireEvent, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Inspector } from "@/components/inspector";
import { MarketHistory } from "@/components/inspector-data";
import { downloadJson } from "@/lib/download";
import {
  evidence,
  collection,
  exported,
  page,
  personalization,
  product,
  productId,
  snapshot,
} from "./fixtures";
import { mockApi, mount, respond } from "./helpers";
import { fetchMock } from "./setup";

vi.mock("@/lib/download", () => ({ downloadJson: vi.fn() }));
const root = `/api/v1/products/${productId}`;
function selectTab(name: string) {
  fireEvent.mouseDown(screen.getByRole("tab", { name }), {
    button: 0,
    ctrlKey: false,
  });
}
function inspectorApi() {
  mockApi({
    [root]: () => respond(product),
    [`${root}/images`]: () => respond(page([])),
    [`${root}/personalization`]: () => respond(personalization),
    [`${root}/snapshots`]: () => respond(page([])),
    [`${root}/evidence`]: () => respond(page([])),
    [`${root}/export`]: () => respond(exported),
  });
}

describe("product inspector", () => {
  it("formats market display, preserves raw evidence and shows collection path fallbacks", async () => {
    mockApi({
      [root]: () =>
        respond({
          ...product,
          collections: [collection],
          latest_market_snapshot: {
            ...product.latest_market_snapshot,
            price: "22.990000",
            rating_value: "4.9700",
          },
        }),
      [`${root}/evidence`]: () =>
        respond(
          page([
            {
              ...evidence,
              field_path: "market_signals.price",
              raw_excerpt: "22.990000 USD; rating 4.9700",
            },
          ]),
        ),
    });
    mount(<Inspector id={productId} />);
    await screen.findByRole("heading", { name: product.title! });
    expect(screen.getByText("USD 22.99")).toBeInTheDocument();
    expect(screen.getByText("4.97")).toBeInTheDocument();
    expect(
      screen.getByRole("link", {
        name: "/collections/friendship-gifts chưa có tiêu đề",
      }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Giá" }));
    expect(
      await screen.findByText("22.990000 USD; rating 4.9700"),
    ).toBeInTheDocument();
  });
  it("renders every tab and its empty state independently", async () => {
    inspectorApi();
    mount(<Inspector id={productId} />);
    expect(
      await screen.findByRole("heading", { name: product.title! }),
    ).toBeInTheDocument();
    expect(screen.getByText("Synthetic test description")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "URL canonical ↗" }),
    ).toHaveAttribute("rel", "noopener noreferrer");
    selectTab("Thông số vật lý");
    expect(
      await screen.findByText("Chưa thu thập thông số vật lý."),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Thông số đối thủ chỉ để tìm phôi, không phải quy cách in.",
      ),
    ).toBeInTheDocument();
    selectTab("Hình ảnh");
    expect(
      await screen.findByText("Chưa thu thập metadata ảnh cho sản phẩm này."),
    ).toBeInTheDocument();
    selectTab("Cá nhân hóa");
    expect(
      await screen.findByText(/Cá nhân hóa chưa quan sát/),
    ).toBeInTheDocument();
    selectTab("Lịch sử thị trường");
    expect(
      await screen.findByText(
        "Chưa có snapshot thị trường trong bối cảnh này.",
      ),
    ).toBeInTheDocument();
    selectTab("Bằng chứng");
    expect(await screen.findByText("Chưa có bằng chứng.")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Bằng chứng" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    selectTab("Tổng quan");
    expect(screen.getByText("Synthetic test description")).toBeInTheDocument();
  });
  it("shows raw/normalized evidence, inference and warnings; clicking a field filters evidence", async () => {
    mockApi({
      [root]: () =>
        respond({
          ...product,
          physical_spec: {
            material: "acrylic",
            shape_mode: "unknown",
            field_evidence: {
              material: {
                raw_value: "Clear acrylic",
                observation: "inferred",
                evidence_ids: [evidence.id],
              },
            },
            warnings: ["Conflicting source units"],
          },
        }),
      [`${root}/evidence`]: () => respond(page([evidence])),
    });
    mount(<Inspector id={productId} />);
    await screen.findByRole("heading", { name: product.title! });
    selectTab("Thông số vật lý");
    expect(screen.getByText("Clear acrylic")).toBeInTheDocument();
    expect(screen.getByText("Suy luận")).toBeInTheDocument();
    expect(screen.getByText("Conflicting source units")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Chất liệu" }));
    expect(await screen.findByText("Acrylic")).toBeInTheDocument();
    const request = fetchMock.mock.calls
      .map(([r]) => new URL((r as Request).url))
      .find((u) => u.pathname.endsWith("/evidence"))!;
    expect(request.searchParams.get("field_path")).toBe(
      "physical_spec.material",
    );
    expect(screen.getByText(".material")).toBeInTheDocument();
    expect(screen.getByText("Parser: test-1")).toBeInTheDocument();
  });
  it("groups personalization and distinguishes unknown options from an observed empty list", async () => {
    mockApi({
      [root]: () => respond(product),
      [`${root}/personalization`]: () =>
        respond({
          ...personalization,
          version: 1,
          personalization: {
            schema_version: 1,
            coverage: "partial",
            fields: [
              {
                key: "person.name",
                label_raw: "Enter Name",
                type: "text",
                parent_group: "Human",
                repeat_by: "people_count",
                options: null,
                options_status: "not_observed",
              },
              {
                key: "quote",
                label_raw: "Choose Quote",
                type: "select",
                options: [],
                options_status: "complete",
              },
            ],
            unexplored_paths: ["Pet"],
          },
        }),
    });
    mount(<Inspector id={productId} />);
    await screen.findByRole("heading", { name: product.title! });
    selectTab("Cá nhân hóa");
    expect(
      await screen.findByText(/Human · Lặp theo: people_count/),
    ).toBeInTheDocument();
    expect(
      screen.getByText("không có lựa chọn (đã quan sát)"),
    ).toBeInTheDocument();
    expect(screen.getAllByText("chưa quan sát").length).toBeGreaterThan(0);
    expect(screen.getByText("Pet — chưa quan sát")).toBeInTheDocument();
  });
  it("downloads the versioned JSON from the exact export endpoint", async () => {
    vi.mocked(downloadJson).mockClear();
    inspectorApi();
    mount(<Inspector id={productId} />);
    await screen.findByRole("heading", { name: product.title! });
    fireEvent.click(screen.getByRole("button", { name: "Export JSON" }));
    await waitFor(() =>
      expect(downloadJson).toHaveBeenCalledWith(
        exported,
        `product-${productId}.json`,
      ),
    );
    expect(
      fetchMock.mock.calls.some(([request]) =>
        (request as Request).url.endsWith(`${root}/export`),
      ),
    ).toBe(true);
  });
  it("recovers an individual tab after an API error", async () => {
    let attempt = 0;
    mockApi({
      [root]: () => respond(product),
      [`${root}/images`]: () =>
        ++attempt === 1
          ? respond(
              {
                code: "unavailable",
                message: "Images unavailable",
                details: null,
                request_id: "img-request",
              },
              503,
            )
          : respond(page([])),
    });
    mount(<Inspector id={productId} />);
    await screen.findByRole("heading", { name: product.title! });
    selectTab("Hình ảnh");
    expect(await screen.findByText("Images unavailable")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Thử lại" }));
    expect(
      await screen.findByText("Chưa thu thập metadata ảnh cho sản phẩm này."),
    ).toBeInTheDocument();
  });
  it("never hotlinks metadata-only images", async () => {
    mockApi({
      [root]: () => respond(product),
      [`${root}/images`]: () =>
        respond(
          page([
            {
              source_url: "https://images.example/image.jpg",
              image_role: "hero",
              download_status: "metadata_only",
              thumbnail_ref: "opaque-key",
              width: 300,
              height: 400,
              position: 0,
              data_origin: "fixture",
            },
          ]),
        ),
    });
    mount(<Inspector id={productId} />);
    await screen.findByRole("heading", { name: product.title! });
    selectTab("Hình ảnh");
    expect(await screen.findByText("300 × 400 px")).toBeInTheDocument();
    expect(screen.getByText("Chỉ metadata")).toBeInTheDocument();
    expect(document.querySelector("img")).toBeNull();
    expect(
      screen.getByRole("link", { name: "Ảnh gốc tại nguồn ↗" }),
    ).toHaveAttribute("href", "https://images.example/image.jpg");
  });
  it("renders CDN thumbnail_url when hero_image is null", async () => {
    mockApi({
      [root]: () =>
        respond({
          ...product,
          thumbnail_url: "https://cdn.example/ornament-thumb.jpg",
        }),
    });
    mount(<Inspector id={productId} />);
    await screen.findByRole("heading", { name: product.title! });
    const imgs = document.querySelectorAll("img");
    expect(imgs.length).toBeGreaterThanOrEqual(2);
    expect(imgs[0]).toHaveAttribute(
      "src",
      "https://cdn.example/ornament-thumb.jpg",
    );
    expect(
      screen.getByRole("link", { name: "Xem ảnh tại nguồn ↗" }),
    ).toHaveAttribute("href", "https://cdn.example/ornament-thumb.jpg");
  });
  it("charts only compatible history contexts with multiple timestamps", async () => {
    let compatible = false;
    mockApi({
      [`${root}/snapshots`]: () =>
        respond(
          page([
            snapshot,
            {
              ...snapshot,
              id: "s2",
              context_key: compatible
                ? snapshot.context_key
                : "different-context",
              captured_at: "2026-12-10T04:00:00Z",
              price: "10.00",
            },
          ]),
        ),
    });
    const view = mount(<MarketHistory id={productId} />);
    await screen.findByRole("table");
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
    compatible = true;
    await view.client.invalidateQueries({ queryKey: ["snapshots"] });
    expect(
      await screen.findByRole("img", { name: /Giá từ USD\s0\.00 đến USD\s10\.00/ }),
    ).toBeInTheDocument();
  });
});
