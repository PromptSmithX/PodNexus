import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Sidebar } from "@/components/sidebar";

vi.mock("next/navigation", () => ({ usePathname: () => "/products" }));

describe("foundation navigation", () => {
  it("shows primary destinations by default and keeps advanced links collapsible", () => {
    render(<Sidebar />);
    expect(screen.getAllByRole("link")).toHaveLength(6);
    expect(screen.getByRole("link", { name: "Ghép mặt" })).toHaveAttribute(
      "href",
      "/personalize",
    );
    expect(screen.getByRole("link", { name: "Tạo ảnh" })).toHaveAttribute(
      "href",
      "/images",
    );
    expect(screen.getByRole("link", { name: "Sản phẩm" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByRole("link", { name: "Ý tưởng AI" })).toHaveAttribute(
      "href",
      "/ideas",
    );

    const toggle = screen.getByRole("button", { name: /Nâng cao & Cài đặt/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(
      screen.getByRole("link", { name: "Cài đặt quản trị" }),
    ).toHaveAttribute("href", "/settings");
  });
});
