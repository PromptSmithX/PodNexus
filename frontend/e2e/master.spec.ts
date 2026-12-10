import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

const SCREENSHOT_DIR = path.resolve(
  process.cwd(),
  "../docs/architecture/screenshots",
);

test.describe("Layer-first operator flow", () => {
  test.skip(
    process.env.E2E_MASTER !== "1",
    "Wave C enables the integrated offline stack with E2E_MASTER=1",
  );

  test("setup, offline run, artwork workspace, sandbox and Layra ZIP", async ({
    page,
  }) => {
    test.setTimeout(240000);
    fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });

    // 1. /setup shows offline-ready state and never prefills secrets.
    await page.goto("/setup");
    await expect(
      page.getByRole("heading", { name: "Thiết lập & Kết nối" }),
    ).toBeVisible();
    await expect(page.locator('input[type="password"]').first()).toHaveValue(
      "",
    );
    await page.screenshot({
      path: path.join(SCREENSHOT_DIR, "master-setup.png"),
      fullPage: true,
    });

    // 2. Run Center / Overview -> Chạy offline -> Run detail reaches terminal.
    await page.goto("/development-runs");
    await page
      .getByRole("button", { name: "Chạy offline (dữ liệu mẫu)" })
      .click();
    await expect(page).toHaveURL(/\/development-runs\/.+/);
    await expect(page.getByText(/Gói|packages/i).first()).toBeVisible({
      timeout: 30000,
    });
    await expect(
      page
        .locator("li")
        .filter({ hasText: "publish_to_review_feed" })
        .getByText(/Xong:\s*1/)
        .first(),
    ).toBeVisible({ timeout: 180000 });
    await page.screenshot({
      path: path.join(SCREENSHOT_DIR, "master-run-detail.png"),
      fullPage: true,
    });

    // 3. Navigate from run -> ideas -> idea detail artwork tab.
    await page.locator('a[href*="/ideas?workflow_run_id="]').first().click();
    await expect(page).toHaveURL(/\/ideas\?workflow_run_id=/);
    const ideaLink = page.locator('a[href^="/ideas/"]').first();
    if (!(await ideaLink.isVisible({ timeout: 5000 }).catch(() => false))) {
      await page.goto("/ideas?pipeline_status=&review_status=");
    }
    await ideaLink.click();
    await expect(page).toHaveURL(/\/ideas\/.+/);

    // Supplier link badge, layer tree, and prompt/inspector.
    await expect(
      page.getByText(/Link chi tiết đã xác minh|Link catalog chung/),
    ).toBeVisible({ timeout: 30000 });
    const layerButtons = page.locator("button").filter({ hasText: /^0\d\s/ });
    const layerCount = await layerButtons.count();
    expect(layerCount).toBeGreaterThan(0);
    await layerButtons.first().click();
    await page.screenshot({
      path: path.join(SCREENSHOT_DIR, "master-idea-artwork.png"),
      fullPage: true,
    });

    // 4. Sandbox: change color option and name text, verify preview renders.
    const select = page.locator("select").first();
    if ((await select.locator("option").count()) > 1) {
      const secondVal = await select
        .locator("option")
        .nth(1)
        .getAttribute("value");
      if (secondVal) {
        await select.selectOption(secondVal);
      }
    }
    const textInput = page.locator('input[type="text"]').first();
    if (await textInput.isVisible()) {
      await textInput.fill("Minh Anh");
    }
    await expect(page.getByText(/Xem trước QA/)).toBeVisible();

    // 5. Packages tab -> Download Layra ZIP and verify ZIP + manifest.json.
    await page.getByRole("tab", { name: "Prompts" }).click();
    await page.getByRole("tab", { name: "Packages" }).click();
    const downloadPromise = page.waitForEvent("download");
    await page.getByRole("button", { name: /Tải gói Layra/ }).first().click();
    const download = await downloadPromise;
    const downloadPath = await download.path();
    expect(downloadPath).toBeTruthy();
    const buf = fs.readFileSync(downloadPath!);
    expect(buf.subarray(0, 2).toString("utf8")).toBe("PK");
    expect(buf.includes(Buffer.from("manifest.json"))).toBe(true);
  });
});
