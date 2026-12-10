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
    const payload = mode === "malformed"
      ? {...graph, pipelines: {backtest: null}}
      : {...graph, code_revision: revision};
    return route.fulfill({status: mode === "offline" ? 503 : 200, json: payload,
      headers: {"access-control-allow-origin": "*"}});
  });
  let main = revision;
  await page.route("https://api.github.com/**", route => route.fulfill({
    body: main, headers: {"access-control-allow-origin": "*"},
  }));
  const frame = page.frameLocator(".forecast-pipeline-frame");
  const ready = frame.locator("#pipeline:not(:disabled)");
  const status = frame.locator("#status");
  const link = frame.locator("#revision");
  let navigation = 0;
  async function load() {
    await page.goto(host + `/index.html?scenario=${++navigation}#trace`);
    await ready.waitFor();
    await frame.locator(".pipeline-flowchart__nodes .pipeline-node").first().waitFor();
  }
  await load();
  assert((await link.getAttribute("href")).endsWith(revision));
  main = "e".repeat(40);
  await load();
  await status.waitFor();
  assert.match(await status.innerText(), /Main is at eeeeeeee/);
  for (const [fallback, reason] of [["offline", "HTTP 503"], ["malformed", "Invalid topology"]]) {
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
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
    page.on("requestfailed", request => errors.push(request.url()));
    const graph = await (await page.request.get(new URL("current.json", url).href)).json();
    const revision = execFileSync("git", ["rev-parse", "HEAD"], {encoding: "utf8"}).trim();
    assert.equal(graph.code_revision, revision);
    const names = Object.keys(graph.pipelines);
    for (const width of [1200, 390]) {
      await page.setViewportSize({width, height: 800});
      await page.goto(url);
      const selector = page.locator("#pipeline:not(:disabled)");
      await selector.waitFor();
      assert.deepEqual(await selector.locator("option").evaluateAll(options => options.map(o => o.value)), names);
      assert.equal(await page.locator("#revision").getAttribute("href"),
        "https://github.com/zoltanmaric/coppersushi/commit/" + revision);
      for (const name of names) {
        await selector.selectOption(name);
        await page.waitForURL(u => u.searchParams.get("pid") === name);
        await selector.waitFor();
        const nodes = page.locator(".pipeline-flowchart__nodes .pipeline-node");
        await nodes.first().waitFor();
        const expected = new Set(graph.pipelines[name].nodes.map(node => node.id));
        const ids = await nodes.evaluateAll(elements => elements.map(el => el.dataset.id));
        assert(ids.some(id => expected.has(id)), "Missing pipeline nodes for " + name);
        assert.equal(await selector.inputValue(), name);
        assert.equal(await page.locator("#status:visible").count(), 0);
      }
    }
    assert.deepEqual(errors, []);
    if (hosted) await verifyHosted(browser, url, graph);
    console.log("Rendered " + names.length + " registered pipelines at both widths for " + revision);
  } finally { await browser.close(); }
}

verify(process.argv[2], process.argv.includes("--hosted")).catch(error => { console.error(error); process.exitCode = 1; });
