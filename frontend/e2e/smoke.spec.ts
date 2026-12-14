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
  const initialSummary = page.locator("section").filter({
    has: page.getByText("Fixture: pawfecthouse", { exact: true }),
  });
  await expect(
    initialSummary.getByText("Hoàn thành", { exact: true }),
  ).toBeVisible({ timeout: 30_000 });

  // Run dynamic personalization-only fixture against the discovered products.
  await page.goto("/crawl-runs");
  await page.getByRole("button", { name: "Chạy fixture crawl" }).click();
  const dynDialog = page.getByRole("dialog");
  await expect(dynDialog).toBeVisible();
  await dynDialog.locator('select[name="source_id"]').selectOption(sourceValue!);
  await dynDialog.locator('input[name="fixture_set"]').fill("pawfecthouse_dynamic");
  await dynDialog.getByRole("checkbox", { name: "Phát hiện" }).uncheck();
  await dynDialog.getByRole("checkbox", { name: "Chi tiết" }).uncheck();
  await dynDialog.getByRole("checkbox", { name: "Cá nhân hóa" }).check();
  await dynDialog.locator('input[type="checkbox"][required]').check();
  await dynDialog.locator('button[type="submit"]').click();
  await page.waitForURL(/\/crawl-runs\/[0-9a-f-]+$/);
  // A completed individual job is not proof that the whole crawl has finished.
  const dynamicSummary = page.locator("section").filter({
    has: page.getByText("Fixture: pawfecthouse_dynamic", { exact: true }),
  });
  await expect(
    dynamicSummary.getByText("Hoàn thành", { exact: true }),
  ).toBeVisible({ timeout: 45_000 });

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
    if (tabName === "Cá nhân hóa") {
      await expect(
        page.getByText("Lặp theo: people_count").first(),
      ).toBeVisible();
    }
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

  // Verify conditional branch rendering on Family With Pets 2026.
  await page.goto("/products");
  const familyLink = page.getByRole("link", {
    name: /Family With Pets 2026 Acrylic Ornament/,
  });
  await expect(familyLink.first()).toBeVisible();
  await familyLink.first().click();
  await page.waitForURL(/\/products\/[0-9a-f-]+$/);
  await page.getByRole("tab", { name: "Cá nhân hóa" }).click();
  await expect(page.getByText("Nhánh điều kiện").first()).toBeVisible();
});
