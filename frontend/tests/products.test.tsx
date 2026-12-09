import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Products, ProductCard } from "@/components/products";
import { mockApi, mount, respond } from "./helpers";
import { page, product } from "./fixtures";
import { back, location, navigate } from "./navigation";
import { fetchMock } from "./setup";

describe("market products", () => {
  it("keeps null distinct from zero and labels raw purchase claims", () => {
    mount(<ProductCard product={product} />);
    expect(screen.getByText("0 USD")).toBeInTheDocument();
    expect(
      screen.getByText("Đánh giá: Chưa thu thập · Lượt nhận xét: 0"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Claim từ nguồn (chưa xác minh):"),
    ).toBeInTheDocument();
    expect(screen.getByText("5K+ bought in past month")).toBeInTheDocument();
    expect(screen.getByText("Demo / fixture")).toBeInTheDocument();
    expect(document.querySelector("img")).toBeNull();
  });
  it("reads filters from URL, updates the URL and restores filters on back", async () => {
    navigate(
      "/products?material=acrylic&has_personalization=unknown&data_origin=fixture&q=Family&sort=title_asc",
    );
    mockApi();
    mount(<Products />);
    expect(await screen.findByText(product.title!)).toBeInTheDocument();
    expect(screen.getByLabelText("Chất liệu")).toHaveValue("acrylic");
    expect(screen.getByLabelText("Tìm tiêu đề / mô tả")).toHaveValue("Family");
    const request = fetchMock.mock.calls
      .map(([r]) => new URL((r as Request).url))
      .find((url) => url.pathname.endsWith("/products"))!;
    expect(request.searchParams.get("has_personalization")).toBe("unknown");
    fireEvent.change(screen.getByLabelText("Chất liệu"), {
      target: { value: "ceramic" },
    });
    expect(location().searchParams.get("material")).toBe("ceramic");
    await waitFor(() =>
      expect(screen.getByLabelText("Chất liệu")).toHaveValue("ceramic"),
    );
    act(() => back());
    expect(screen.getByLabelText("Chất liệu")).toHaveValue("acrylic");
    fireEvent.change(screen.getByLabelText("Tìm tiêu đề / mô tả"), {
      target: { value: "Friend" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Tìm kiếm" }));
    expect(location().searchParams.get("q")).toBe("Friend");
  });
  it("persists grid/table choice in URL without clearing filters", async () => {
    navigate("/products?data_origin=fixture");
    mockApi();
    mount(<Products />);
    await screen.findByText(product.title!);
    fireEvent.click(screen.getByRole("button", { name: "Bảng" }));
    expect(await screen.findByRole("table")).toBeInTheDocument();
    expect(location().searchParams.get("data_origin")).toBe("fixture");
    expect(location().searchParams.get("view")).toBe("table");
    fireEvent.click(screen.getByRole("button", { name: "Lưới" }));
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
  it("keeps a cursor stack for Previous/Next and clears it on filter changes", async () => {
    navigate("/products");
    mockApi({
      "/api/v1/products": (_r, url) =>
        respond(
          page(
            [
              {
                ...product,
                title: url.searchParams.get("cursor")
                  ? "Second page"
                  : "First page",
              },
            ],
            url.searchParams.get("cursor") ? null : "cursor-2",
          ),
        ),
    });
    mount(<Products />);
    await screen.findByText("First page");
    fireEvent.click(screen.getByRole("button", { name: "Tiếp" }));
    await screen.findByText("Second page");
    expect(location().searchParams.get("cursor")).toBe("cursor-2");
    fireEvent.click(screen.getByRole("button", { name: "Trước" }));
    await screen.findByText("First page");
    fireEvent.click(screen.getByRole("button", { name: "Tiếp" }));
    await screen.findByText("Second page");
    fireEvent.change(screen.getByLabelText("Trạng thái"), {
      target: { value: "partial" },
    });
    expect(location().searchParams.has("cursor")).toBe(false);
    expect(location().searchParams.has("prev")).toBe(false);
  });
  it("shows a real error and retries the request", async () => {
    navigate("/products");
    let attempt = 0;
    mockApi({
      "/api/v1/products": () =>
        ++attempt === 1
          ? respond(
              {
                code: "offline",
                message: "API đang bảo trì",
                details: null,
                request_id: "request-1",
              },
              503,
            )
          : respond(page([product])),
    });
    mount(<Products />);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("API đang bảo trì")).toBeInTheDocument();
    fireEvent.click(within(alert).getByRole("button", { name: "Thử lại" }));
    expect(await screen.findByText(product.title!)).toBeInTheDocument();
  });
  it("shows loading then empty guidance without sample products", async () => {
    navigate("/products");
    let resolve!: (response: Response) => void;
    mockApi({
      "/api/v1/products": () =>
        new Promise<Response>((done) => {
          resolve = done;
        }),
    });
    mount(<Products />);
    expect(screen.getByRole("status")).toHaveAccessibleName("Đang tải dữ liệu");
    await waitFor(() => expect(resolve).toBeTypeOf("function"));
    await act(async () => resolve(respond(page([]))));
    expect(
      await screen.findByRole("link", { name: "Lượt thu thập" }),
    ).toHaveAttribute("href", "/crawl-runs");
    expect(screen.queryByText(product.title!)).not.toBeInTheDocument();
  });
});
