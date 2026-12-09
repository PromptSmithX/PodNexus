import fs from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";

const SCREENSHOT_DIR = path.resolve(
  process.cwd(),
  "../docs/architecture/screenshots",
);

async function saveDesktopAndMobile(
  page: import("@playwright/test").Page,
  name: string,
) {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.screenshot({
    path: path.join(SCREENSHOT_DIR, `${name}-desktop.png`),
    fullPage: false,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator("main").evaluate((el) => {
    window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY);
  });
  await page.screenshot({
    path: path.join(SCREENSHOT_DIR, `${name}-mobile.png`),
    fullPage: false,
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.evaluate(() => window.scrollTo(0, 0));
}

test.describe("Phase 2 vertical slice", () => {
  test.skip(
    process.env.E2E_PHASE2 !== "1",
    "Skipped until Phase 2 backend integration is enabled with E2E_PHASE2=1",
  );

  test("fixture run, catalog, opportunity detail, idea review, brief download, and screenshots", async ({
    page,
  }) => {
    // Block all external network traffic
    await page.route("**", async (route) => {
      const url = new URL(route.request().url());
      if (
        url.hostname === "localhost" ||
        url.hostname === "127.0.0.1" ||
        url.protocol === "blob:" ||
        url.protocol === "data:"
      ) {
        await route.continue();
      } else {
        await route.abort();
      }
    });

    await page.setViewportSize({ width: 1440, height: 900 });

    // 1. Open /ideas -> fixture banner visible
    await page.goto("/ideas");
    await expect(
      page.getByRole("heading", { name: "Ý tưởng AI" }),
    ).toBeVisible();
    await expect(page.getByText(/FIXTURE.*SYNTHETIC/i).first()).toBeVisible();
    await saveDesktopAndMobile(page, "ideas");

    // 2. Open an idea -> tabs render market ref / blank / generated visual (img loads)
    const firstIdeaLink = page.locator('a[href^="/ideas/"]').first();
    await expect(firstIdeaLink).toBeVisible();
    await firstIdeaLink.click();
    await page.waitForURL(/\/ideas\/[0-9a-f-]+/);

    await expect(page.getByText(/FIXTURE.*SYNTHETIC/i).first()).toBeVisible();

    await page.getByRole("tab", { name: "Thị trường" }).click();
    await expect(page.getByText(/Manifest|Bằng chứng/i).first()).toBeVisible();

    await page.getByRole("tab", { name: "Phôi" }).click();
    await expect(
      page.getByText(/DEMO-CERAMIC-CIRCLE|ceramic/i).first(),
    ).toBeVisible();

    await page.getByRole("tab", { name: "Artwork" }).click();
    const visualImg = page.locator("img").first();
    await expect(visualImg).toBeVisible();
    await expect
      .poll(async () =>
        visualImg.evaluate((el: HTMLImageElement) => el.naturalWidth),
      )
      .toBeGreaterThan(0);
    await saveDesktopAndMobile(page, "idea-detail");

    // 3. Approve -> reload shows approved -> Brief tab download .md works
    await page.getByRole("button", { name: "Phê duyệt" }).click();
    await page.getByRole("button", { name: "Xác nhận" }).click();
    await expect(page.getByText("Đã phê duyệt").first()).toBeVisible();

    await page.reload();
    await expect(page.getByText("Đã phê duyệt").first()).toBeVisible();

    await page.getByRole("tab", { name: "Brief" }).click();
    const downloadPromise = page.waitForEvent("download");
    await page.getByRole("button", { name: "Tải brief .md" }).click();
    const download = await downloadPromise;
    expect(download.suggestedFilename()).toMatch(/^idea-.*\.md$/);
    const downloadedPath = await download.path();
    expect(downloadedPath).not.toBeNull();
    expect(fs.readFileSync(downloadedPath!, "utf8")).toContain("concept only");

    // 4. Open /development-runs/{id} -> stage timeline
    await page.goto("/development-runs");
    await expect(
      page.getByRole("heading", { name: "Tiến độ phát triển" }),
    ).toBeVisible();
    const firstRunLink = page.locator('a[href^="/development-runs/"]').first();
    await expect(firstRunLink).toBeVisible();
    await firstRunLink.click();
    await page.waitForURL(/\/development-runs\/[0-9a-f-]+/);
    await expect(
      page.getByRole("heading", { name: "Tiến trình từng bước" }),
    ).toBeVisible();
    await expect(
      page.getByText("select_candidates", { exact: true }).first(),
    ).toBeVisible();
    await expect(
      page.getByRole("region", { name: "Chi phí lượt chạy" }),
    ).toContainText("USD 0");
    await saveDesktopAndMobile(page, "development-run");

    // 5. /suppliers shows DEMO-CERAMIC-CIRCLE (via DEMO-SUPPLIER)
    await page.goto("/suppliers");
    await expect(
      page.getByRole("heading", { name: "Catalog phôi & nhà cung cấp" }),
    ).toBeVisible();
    const supplierLink = page.locator('a[href^="/suppliers/"]').first();
    await expect(supplierLink).toBeVisible();
    await supplierLink.click();
    await page.waitForURL(/\/suppliers\/[0-9a-f-]+/);
    await expect(page.getByText("DEMO-CERAMIC-CIRCLE")).toBeVisible();

    // 6. /opportunities lists the ceramic ornament with score/coverage
    await page.goto("/opportunities");
    await expect(
      page.getByRole("heading", { name: "Cơ hội sản phẩm" }),
    ).toBeVisible();
    await expect(page.getByText(/Ceramic Ornament/i).first()).toBeVisible();
    await expect(page.getByText(/^Điểm:/).first()).toBeVisible();
    await expect(page.getByText(/^Độ phủ:/).first()).toBeVisible();
    await saveDesktopAndMobile(page, "opportunities");
  });
});
