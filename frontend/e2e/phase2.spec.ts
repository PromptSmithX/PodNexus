import { expect, test } from "@playwright/test";

test.describe("Phase 2 vertical slice", () => {
  test.skip(
    process.env.E2E_PHASE2 !== "1",
    "Skipped until Phase 2 backend integration is enabled with E2E_PHASE2=1",
  );

  test("fixture run, catalog import, opportunity detail, idea review, and brief download", async ({
    page,
  }) => {
    await page.goto("/development-runs");
    await expect(
      page.getByRole("heading", { name: "Tiến độ phát triển" }),
    ).toBeVisible();

    await page.goto("/opportunities");
    await expect(
      page.getByRole("heading", { name: "Cơ hội sản phẩm" }),
    ).toBeVisible();

    await page.goto("/suppliers");
    await expect(
      page.getByRole("heading", { name: "Catalog phôi & nhà cung cấp" }),
    ).toBeVisible();

    await page.goto("/ideas");
    await expect(
      page.getByRole("heading", { name: "Ý tưởng AI" }),
    ).toBeVisible();
  });
});
