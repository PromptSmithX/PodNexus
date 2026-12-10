import { expect, test } from "@playwright/test";

test.describe("Layer-first operator flow", () => {
  test.skip(
    process.env.E2E_MASTER !== "1",
    "Wave C enables the integrated offline stack with E2E_MASTER=1",
  );
  test("setup, offline run and artwork package", async ({ page }) => {
    await page.goto("/setup");
    await expect(
      page.getByRole("heading", { name: "Thiết lập & Kết nối" }),
    ).toBeVisible();
    await expect(page.locator('input[type="password"]').first()).toHaveValue(
      "",
    );
    await page.goto("/development-runs");
    await page
      .getByRole("button", { name: "Chạy offline (dữ liệu mẫu)" })
      .click();
    await expect(page).toHaveURL(/\/development-runs\/.+/);
    await expect(page.getByText("export_package", { exact: true })).toBeVisible(
      { timeout: 120000 },
    );
    // Wave C finalizes produced-idea navigation, supplier badge, sandbox and ZIP assertions.
  });
});
