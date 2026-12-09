import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Sidebar } from "@/components/sidebar";

vi.mock("next/navigation", () => ({ usePathname: () => "/products" }));

describe("foundation navigation", () => {
  it("shows the six phase-one destinations and identifies the current page", () => {
    render(<Sidebar />);
    expect(screen.getAllByRole("link")).toHaveLength(7);
    expect(screen.getByRole("link", { name: "Market Products" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Settings (admin)" })).toHaveAttribute("href", "/settings");
    expect(screen.queryByText("AI Ideas")).not.toBeInTheDocument();
  });
});
