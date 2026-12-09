import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { money, rating, value } from "@/components/common";
import { Collections } from "@/components/collections";
import { mount, mockApi, respond } from "./helpers";
import { collection, page } from "./fixtures";
import { navigate } from "./navigation";

describe("research display formatting", () => {
  it.each([
    ["22.990000", "USD", "USD 22.99"],
    ["18.990000", "USD", "USD 18.99"],
    ["2299.000000", "JPY", "JPY 2,299"],
    ["22.990000", "KWD", "KWD 22.990"],
    ["0", "USD", "USD 0.00"],
  ])(
    "formats %s %s using currency fraction digits",
    (amount, currency, expected) => {
      expect(money(amount, currency).replace(/\s/g, " ")).toBe(expected);
    },
  );
  it("formats ratings to at most two decimals without modifying raw values", () => {
    expect(rating("4.9700")).toBe("4.97");
    expect(rating("4.9000")).toBe("4.9");
    expect(rating("4.9750")).toBe("4.98");
    expect(rating("0")).toBe("0");
    expect(rating(null)).toBe("Chưa thu thập");
    expect(money(null, "USD")).toBe("Chưa thu thập");
    expect(money("22.990000", null)).toBe("22.99 (chưa biết tiền tệ)");
    expect(value("22.990000")).toBe("22.990000");
    expect(value("4.9700")).toBe("4.9700");
  });
  it("uses the canonical path and a missing-title hint for collections", async () => {
    navigate("/collections");
    mockApi({ "/api/v1/collections": () => respond(page([collection])) });
    mount(<Collections />);
    const link = await screen.findByRole("link", {
      name: "/collections/friendship-gifts chưa có tiêu đề",
    });
    expect(link).toHaveAttribute(
      "href",
      `/products?collection_id=${collection.id}&data_origin=fixture`,
    );
    expect(
      screen.queryByRole("link", { name: "Chưa thu thập" }),
    ).not.toBeInTheDocument();
  });
});
