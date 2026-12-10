/* Run against a served Observatory export generated from this checkout. */
const assert = require("node:assert/strict");
const {execFileSync} = require("node:child_process");
const {chromium} = require("playwright");

async function verify(url) {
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
    console.log("Rendered " + names.length + " registered pipelines at both widths for " + revision);
  } finally { await browser.close(); }
}

verify(process.argv[2]).catch(error => { console.error(error); process.exitCode = 1; });
