/* Run against a served Observatory export generated from this checkout. */
const assert = require("node:assert/strict");
const {execFileSync} = require("node:child_process");
const {chromium} = require("playwright");

async function verifyHosted(browser, url, graph) {
  const page = await browser.newPage();
  const host = "https://coppersushi.121gigawatts.org";
  const revision = "f".repeat(40);
  let mode = "published";
  await page.route(host + "/**", async route => {
    const path = new URL(route.request().url()).pathname;
    const source = await page.request.get(new URL(path, url).href);
    await route.fulfill({response: source});
  });
  await page.route("https://raw.githubusercontent.com/**", route => {
    const payload = structuredClone(graph);
    payload.code_revision = revision;
    const backtest = payload.pipelines.backtest;
    if (mode === "partial") delete payload.pipelines.prepare_observatory_edition;
    if (mode === "malformed") payload.pipelines.backtest = null;
    if (mode === "bad-tag") backtest.tags = [null];
    if (mode === "bad-child") backtest.modular_pipelines.__root__.children = [null];
    return route.fulfill({status: mode === "offline" ? 503 : 200, json: payload,
      headers: {"access-control-allow-origin": "*"}});
  });
  let main = revision;
  await page.route("https://api.github.com/**", route => route.fulfill({
    body: main, headers: {"access-control-allow-origin": "*"},
  }));
  const ready = page.locator("#pipeline-guide");
  const status = page.locator("#graph-status");
  const link = page.locator("#graph-revision");
  let navigation = 0;
  async function load() {
    const deepLink = host + new URL(url).pathname + `?scenario=${++navigation}#trace`;
    await page.goto(deepLink);
    await page.locator("#current-graph").scrollIntoViewIfNeeded();
    await ready.waitFor();
    await page.locator(".pipeline-flowchart__nodes .pipeline-node").first().waitFor();
    assert.equal(page.url(), deepLink);
  }
  await load();
  assert((await link.getAttribute("href")).endsWith(revision));
  mode = "partial";
  await load();
  assert.equal(await ready.locator('button[value="prepare_observatory_edition"]').count(), 0);
  await ready.locator('button[value="score_issued_forecast"]').click();
  assert.equal(await ready.locator('button[aria-pressed="true"]').innerText(), "score issued forecast");
  mode = "published";
  main = "e".repeat(40);
  await load();
  await status.waitFor();
  assert.match(await status.innerText(), /Main is at eeeeeeee/);
  for (const [fallback, reason] of [["offline", "HTTP 503"], ["malformed", "Invalid topology"],
    ["bad-tag", "Invalid topology"], ["bad-child", "Invalid topology"]]) {
    mode = fallback;
    await load();
    assert((await link.getAttribute("href")).endsWith(graph.code_revision));
    assert((await status.innerText()).includes(reason));
  }
  await page.close();
  console.log("Hosted embed rendered current, stale and bundled fallback graphs");
}

async function verify(url, hosted) {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
    page.on("requestfailed", request => errors.push(request.url()));
    let graph;
    const revision = execFileSync("git", ["rev-parse", "HEAD"], {encoding: "utf8"}).trim();
    let names;
    for (const [width, theme] of [[1200, "dark"], [390, "light"]]) {
      await page.goto("about:blank");
      await page.setViewportSize({width, height: 800});
      const history = new URL(url);
      history.hash = "explore";
      // The host can choose a different scheme from the browser preference.
      await page.emulateMedia({colorScheme: theme === "dark" ? "light" : "dark"});
      if (theme === "light") await page.route("**/theme/article.css", async route => {
        const response = await route.fetch();
        await route.fulfill({response, body: await response.text() + "\n:root { color-scheme: light }"});
      });
      await page.goto(history.href);
      await page.locator("#explore:visible").waitFor();
      assert.equal(await page.locator('script[src$="/viewer.js"]').count(), 0);
      const registry = page.waitForResponse(response => new URL(response.url()).pathname.endsWith("/graph/current.json"));
      await page.locator('[data-view="trace"]').click();
      await page.locator("#current-graph").scrollIntoViewIfNeeded();
      graph = await (await registry).json();
      assert.equal(graph.code_revision, revision);
      names = Object.keys(graph.pipelines);
      assert.equal(page.frames().length, 1);
      const documentRoot = await page.locator("html").elementHandle();
      const selector = page.locator("#pipeline-guide");
      await selector.waitFor();
      assert.deepEqual(await selector.locator("button").evaluateAll(buttons => buttons.map(b => b.value).sort()), [...names].sort());
      assert.equal(await page.locator("#graph-revision").getAttribute("href"),
        "https://github.com/zoltanmaric/coppersushi/commit/" + revision);
      for (const name of [...names, names[0]]) {
        await selector.locator(`button[value="${name}"]`).click();
        const operations = graph.pipelines[name].modular_pipelines.__root__.children
          .filter(node => ["task", "modularPipeline"].includes(node.type)).map(node => node.id);
        assert(operations.length, name);
        await page.waitForFunction(ids => {
          const nodes = [...document.querySelectorAll("#current-graph .pipeline-flowchart__nodes .pipeline-node")];
          return ids.every(id => nodes.some(node => node.dataset.id === id)) &&
            nodes.some(node => node.getBoundingClientRect().width > 0);
        }, operations);
        assert.equal(await page.locator("#current-graph > .kui-theme--" + theme).count(), 1);
        assert(await documentRoot.evaluate(root => root.isConnected));
        assert.equal(page.url(), url);
        assert.equal(await selector.locator('button[aria-pressed="true"]').getAttribute("value"), name);
        assert.equal(await page.locator("#graph-status:visible").count(), 0);
      }
      await page.locator('[data-view="explore"]').click();
      await page.locator("#explore:visible").waitFor();
      await page.goBack();
      await page.locator("#current-graph .pipeline-flowchart__nodes .pipeline-node").first().waitFor();
      assert.equal(page.url(), url);
      await page.goForward();
      await page.locator("#explore:visible").waitFor();
      await page.goBack();
      await page.reload();
      await page.locator("#current-graph").scrollIntoViewIfNeeded();
      await page.locator("#current-graph .pipeline-flowchart__nodes .pipeline-node").first().waitFor();
      assert.equal(page.url(), url);
    }
    assert.deepEqual(errors, []);
    if (hosted) await verifyHosted(browser, url, graph);
    console.log("Rendered " + names.length + " registered pipelines at both widths for " + revision);
  } finally { await browser.close(); }
}

verify(process.argv[2], process.argv.includes("--hosted")).catch(error => { console.error(error); process.exitCode = 1; });
