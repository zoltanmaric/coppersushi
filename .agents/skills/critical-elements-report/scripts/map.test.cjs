const test = require("node:test");
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { waitForMap } = require("./episodes.cjs");

test("a stale label cannot satisfy the next quarter", async (t) => {
  const browser = await chromium.launch({ channel: "chrome" });
  t.after(() => browser.close());
  const page = await browser.newPage();
  await page.route("https://map.test/**", (route) =>
    route.fulfill({
      contentType: "text/html",
      body: '<section class="map-frame" data-load-state="ready">€100</section>',
    }),
  );
  await page.goto("https://map.test/?interval=71");
  await waitForMap(page, 71);
  await page.evaluate(() => {
    history.replaceState(null, "", "?interval=72");
    document.querySelector(".map-frame").dataset.loadState = "loading";
  });
  await assert.rejects(waitForMap(page, 72, 100), /Interval 72: .*Timeout/);
  await page.evaluate(() => {
    document.querySelector(".map-frame").dataset.loadState = "error";
    document.body.insertAdjacentHTML(
      "beforeend",
      '<div role="alert">Interval unavailable. Showing 17:45.</div>',
    );
  });
  await assert.rejects(
    waitForMap(page, 72),
    /Interval 72: Interval unavailable. Showing 17:45/,
  );
});
