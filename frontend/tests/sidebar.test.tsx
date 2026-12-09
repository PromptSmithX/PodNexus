import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Sidebar } from "@/components/sidebar";

vi.mock("next/navigation", () => ({ usePathname: () => "/products" }));

describe("foundation navigation", () => {
  it("shows the phase-one destinations and image generation and identifies the current page", () => {
    render(<Sidebar />);
    expect(screen.getAllByRole("link")).toHaveLength(13);
    expect(screen.getByRole("link", { name: "Tạo ảnh" })).toHaveAttribute(
      "href",
      "/images",
    );
    expect(
      screen.getByRole("link", { name: "Sản phẩm thị trường" }),
    ).toHaveAttribute("aria-current", "page");
    expect(
      screen.getByRole("link", { name: "Cài đặt quản trị" }),
    ).toHaveAttribute("href", "/settings");
    expect(screen.getByRole("link", { name: "Ý tưởng AI" })).toHaveAttribute(
      "href",
      "/ideas",
    );
  });
});
