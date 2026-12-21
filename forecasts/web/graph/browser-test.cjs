/* Run against a copied, source-matched export and an unavailable-revision export. */
const assert = require("node:assert/strict");
const {resolve} = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");

async function verify() {
  const [matched, unavailable] = process.argv.slice(2);
  assert(matched && unavailable, "Pass a matching export directory and an unavailable export directory");
  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({offline: true});
    const errors = [];
    context.on("request", r => {
      if (/^https?:/.test(r.url()) || r.url().includes("/api/")) errors.push(r.url());
    });
    context.on("requestfailed", r => errors.push(r.url()));
    context.on("page", p => {
      p.on("pageerror", e => errors.push(e.message));
      p.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
    });
    const main = await context.newPage();
    await main.goto(pathToFileURL(resolve(matched, "index.html")).href + "#trace");
    const graphLink = main.getByRole("link", {name: "Explore the executable pipeline graph"});
    await graphLink.click();
    await main.getByRole("button", {name: "Expand all modular pipelines"}).click();
    const nodes = main.locator(".pipeline-flowchart__nodes .pipeline-node");
    for (const name of ["backtest.day_ahead_features", "build_training_examples_by_window", "select_evaluation_features"]) {
      await nodes.filter({hasText: name}).first().waitFor();
    }
    assert.equal(await main.locator("#graph > .kui-theme--dark").count(), 1);
    const zoom = main.locator(".pipeline-zoom-wrapper");
    const transform = await zoom.getAttribute("transform");
    await main.getByRole("button", {name: "Zoom in"}).click();
    await main.waitForFunction(t => document.querySelector(".pipeline-zoom-wrapper").getAttribute("transform") !== t, transform);
    const search = main.getByPlaceholder("Search");
    await search.fill("day_ahead_features");
    await main.getByRole("button", {name: "backtest.day_ahead_features", exact: true}).first().waitFor();
    for (const name of ["Training", "Inference", "Backtest"]) {
      const tab = await context.newPage();
      const url = await main.getByRole("link", {name, exact: true}).evaluate(a => a.href);
      await tab.goto(url);
      // Wait for the lazy viewer so reload cannot abort its first request.
      await tab.locator(".pipeline-flowchart__nodes .pipeline-node").first().waitFor();
      await tab.reload();
      await tab.locator(".pipeline-flowchart__nodes .pipeline-node").first().waitFor();
      assert.equal(await tab.title(), name + " pipeline · Forecast Observatory");
      assert.equal(await tab.locator("nav [aria-current]").textContent(), name);
      assert.equal(new URL(tab.url()).searchParams.get("pipeline"), name.toLowerCase());
      await tab.getByRole("link", {name: "How it works"}).click();
      await tab.locator("#trace:visible").waitFor();
      assert.equal(await tab.locator("#error:visible").count(), 0);
      await tab.close();
    }
    await main.goto(pathToFileURL(resolve(matched, "graph.html")).href + "?pipeline=missing");
    assert.match(await main.locator("#graph-status").textContent(), /Unknown pipeline/);
    await main.goto(pathToFileURL(resolve(unavailable, "index.html")).href + "#trace");
    await main.getByRole("link", {name: "Explore the executable pipeline graph"}).click();
    assert.match(await main.locator("#graph-status").textContent(), /recorded source|exploratory run/);
    await main.getByRole("link", {name: "How it works"}).click();
    await main.locator("#trace:visible").waitFor();
    assert.equal(await main.locator("#error:visible").count(), 0);
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
}

verify().catch(error => { console.error(error); process.exitCode = 1; });
