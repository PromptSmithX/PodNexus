import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.route("**/*", (route) => {
    const { hostname, protocol } = new URL(route.request().url());
    if (
      protocol === "data:" ||
      protocol === "blob:" ||
      hostname === "localhost" ||
      hostname === "127.0.0.1"
    ) {
      return route.continue();
    }
    return route.abort();
  });
});

test("crawl-run dialog, overview KPIs, product list, inspector tabs, and JSON export", async ({
  page,
}) => {
  await page.goto("/crawl-runs");
  await page.getByRole("button", { name: "Chạy fixture crawl" }).click();

  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  const sourceSelect = dialog.locator('select[name="source_id"]');
  await expect(sourceSelect).toBeVisible();
  const pawfectOption = sourceSelect.locator("option", {
    hasText: "pawfecthouse.com",
  });
  const sourceValue = await pawfectOption.getAttribute("value");
  expect(sourceValue).toBeTruthy();
  await sourceSelect.selectOption(sourceValue!);

  await dialog.locator('input[type="checkbox"][required]').check();
  await dialog.locator('button[type="submit"]').click();
  await page.waitForURL(/\/crawl-runs\/[0-9a-f-]+$/);
  await expect(page.getByText("Hoàn thành").first()).toBeVisible({ timeout: 30_000 });

  await page.goto("/");
  await expect(page.getByText("Demo / fixture").first()).toBeVisible();
  await expect(page.getByText("Sản phẩm duy nhất").first()).toBeVisible();
  await expect(
    page.locator('a[href="/products?data_origin=fixture"]').first(),
  ).toContainText("5");

  await page.goto("/products");
  const ceramicLink = page.getByRole("link", {
    name: /Best Friends Round Ceramic Ornament/,
  });
  await expect(ceramicLink.first()).toBeVisible();
  await ceramicLink.first().click();

  await page.waitForURL(/\/products\/[0-9a-f-]+$/);
  for (const tabName of [
    "Thông số vật lý",
    "Hình ảnh",
    "Cá nhân hóa",
    "Lịch sử thị trường",
    "Bằng chứng",
  ]) {
    const tab = page.getByRole("tab", { name: tabName });
    await tab.click();
    await expect(tab).toHaveAttribute("aria-selected", "true");
  }

  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export JSON" }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(/^product-.*\.json$/);
  const path = await download.path();
  expect(path).toBeTruthy();
  const exported = JSON.parse(readFileSync(path!, "utf-8")) as {
    schema_version: string;
    ai_analysis: unknown;
    supplier_matches: unknown[];
  };
  expect(exported.schema_version).toBe("1.0");
  expect(exported.ai_analysis).toBeNull();
  expect(exported.supplier_matches).toEqual([]);
});
