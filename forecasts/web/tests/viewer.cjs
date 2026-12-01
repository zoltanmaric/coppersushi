// DOM integration checks. These do not assess browser rendering or geometry.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { JSDOM, VirtualConsole } = require("jsdom");
const directory = process.argv[2];
assert(directory, "Pass an exported observatory directory");
const errors = [];
const console = new VirtualConsole();
console.on("jsdomError", (e) => errors.push(e.message));
console.on("error", (e) => errors.push(String(e)));
const dom = new JSDOM(
  fs.readFileSync(path.join(directory, "index.html"), "utf8"),
  {
    url: "https://observatory.invalid/",
    runScripts: "outside-only",
    virtualConsole: console,
  },
);
const { window } = dom;
window.eval(fs.readFileSync(path.join(directory, "data.js"), "utf8"));
window.eval(fs.readFileSync(path.join(directory, "app.js"), "utf8"));
const $ = (id) => window.document.getElementById(id);
const change = (id, value) => {
  $(id).value = value;
  $(id).dispatchEvent(new window.Event("change"));
};
const data = window.FORECAST;
if (data.worked_example) {
  const nodes = $("graph-layout").querySelectorAll(".graph-data");
  assert.equal(nodes.length, data.worked_example.stages.length);
  assert(Array.from(nodes).every(node => !node.open));
  $("graph-expand").click();
  assert(Array.from(nodes).every(node => node.open));
  $("graph-collapse").click();
  assert(Array.from(nodes).every(node => !node.open));
  assert.deepEqual(JSON.parse(nodes[0].querySelector("pre").textContent).series,
    Array.from(data.worked_example.stages[0].json.series, pair => Array.from(pair)));
  assert($("graph-layout").querySelector("tbody"));
  const gridColumn = key => $("graph-layout").querySelector(`[data-product="${key}"]`).style.gridArea.split("/")[1].trim();
  assert.equal(new Set(["eligible", "training", "labels", "truth"].map(gridColumn)).size, 1);
  assert.equal(gridColumn("errors"), gridColumn("train-x"));
  assert(Number(gridColumn("reference")) > Number(gridColumn("errors")));
  $("graph-plus").click();
  assert.equal($("graph-reset").textContent, "125%");
  $("graph-reset").click();
}
if (data.operations) {
  assert(!$("issued").hidden);
  assert.equal($("schedules").children.length, data.operations.schedules.length);
  for (const day of data.operations.days) {
    change("issued-day", day.date);
    if (day.error) {
      assert($("issue-prices").hidden);
      assert($("issue-summary").textContent.includes(day.error));
      continue;
    }
    for (const method of ["prices", "reference"]) {
      change("issue-method", method);
      assert.equal($("issue-rows").children.length, day.quarters.length);
      assert.equal($("issue-rows").firstChild.children[3].textContent, day.quarters[0][method][2].toFixed(2));
      assert.equal($("issued-chart").querySelectorAll("polygon").length, 2);
    }
  }
  window.location.hash = "#explore";
  window.dispatchEvent(new window.HashChangeEvent("hashchange"));
}
const model = data.model_method ?? "system";
assert($("error").hidden, $("error").textContent);
if (data.report.comparison[model]?.ci_95) {
  assert($("verdict-text").textContent.includes(`${data.config.bootstrap.block_days}-day blocks`));
}
if (data.review?.decision) {
  assert(!$("review-summary").hidden);
  assert($("review-details").textContent.includes(data.review.decision));
}
if (data.model_method && ["superseded", "invalid"].includes(data.evidence_status)) {
  assert($("status").textContent.toLowerCase().includes(data.evidence_status));
}
assert.equal($("method").value, model);
assert.equal($("historical-notice").hidden, Boolean(data.model_method));
if (data.model_method) {
  assert.deepEqual([...$("method").options].map((option) => option.value), ["prices", "reference"]);
  assert(!/weather|demand|fallback/i.test($("pipeline").textContent));
} else {
  assert.match($("historical-notice").textContent, /superseded|invalid|status unknown/i);
}
assert(
  $("metrics").textContent.includes(data.report.metrics[model].wis.toFixed(2)),
);
assert.equal(
  $("wis-explanation").closest(".metric").querySelector(".metric-label")
    .textContent,
  "Weighted interval score (WIS) ↓",
);
assert($("wis-explanation").textContent.includes("0.4"));
const initialScale = [$("chart").dataset.priceMin, $("chart").dataset.priceMax];
assert.equal($("quarter"), null);
const sortButtons = [...window.document.querySelectorAll("[data-sort]")];
assert.equal(sortButtons.length, 8);
const numericColumn = (column) => [...$("comparison").children].map((row) => Number(row.children[column].textContent.replace("%", "")));
for (const [column, button] of sortButtons.entries()) {
  button.click();
  assert.equal(button.closest("th").getAttribute("aria-sort"), "ascending");
  const ascending = [...$("comparison").children].map((row) => row.children[column].textContent);
  if (column) {
    const values = numericColumn(column);
    assert.deepEqual(values, [...values].sort((a, b) => a - b));
  } else assert.deepEqual(ascending, [...ascending].sort((a, b) => a.localeCompare(b)));
  button.click();
  assert.equal(button.closest("th").getAttribute("aria-sort"), "descending");
  assert.deepEqual([...$("comparison").children].map((row) => row.children[column].textContent), [...ascending].reverse());
}
const diagramBefore = $("pipeline").innerHTML;
const teachingBefore = $("node-detail").innerHTML;
const month = Object.keys(data.report.breakdowns.month).at(-1);
change("period", month);
assert.equal(sortButtons.at(-1).closest("th").getAttribute("aria-sort"), "descending");
assert.deepEqual(numericColumn(7), [...numericColumn(7)].sort((a, b) => b - a));
const monthDays = data.days.filter((d) => d.date.startsWith(month));
assert.equal($("day").type, "date");
assert.equal($("day").min, monthDays[0].date);
assert.equal($("day").max, monthDays.at(-1).date);
assert($("previous").disabled);
$("next").click();
assert.equal($("day").value, monthDays[1].date);
change("day", "1900-01-01");
assert.equal($("day").value, monthDays[1].date);
change("day", "");
assert.equal($("day").value, monthDays[1].date);
change("day", monthDays.at(-1).date);
assert($("next").disabled);
assert(
  $("metrics").textContent.includes(
    data.report.breakdowns.month[month].metrics[model].wis.toFixed(2),
  ),
);
assert.equal($("pipeline").innerHTML, diagramBefore);
assert.equal($("node-detail").innerHTML, teachingBefore);
change("method", "reference");
assert($("chart-title").textContent.includes("reference"));
assert.deepEqual([$("chart").dataset.priceMin, $("chart").dataset.priceMax], initialScale);
assert($("point-detail").textContent.includes("Actual"));
$("reference").checked = true;
$("reference").dispatchEvent(new window.Event("change"));
assert($("reference-legend").hidden);
change("method", model);
assert(!$("reference-legend").hidden);
change("period", "all");
const dst = data.days.find((d) => d.points.length !== 96);
if (dst) {
  change("day", dst.date);
  assert.equal($("quarters").children.length, dst.points.length);
  assert.deepEqual([$("chart").dataset.priceMin, $("chart").dataset.priceMax], initialScale);
}
for (const node of $("pipeline").querySelectorAll("[role=button]")) {
  assert.equal(node.tagName, "BUTTON"); // Native keyboard activation, no custom SVG key handler.
  node.click();
  assert.equal(node.getAttribute("aria-pressed"), "true");
  assert($("node-detail").textContent.includes("What happens, and why"));
}
window.location.hash = "#understand";
window.dispatchEvent(new window.HashChangeEvent("hashchange"));
assert(!$("understand").hidden);
assert($("explore").hidden);
window.location.hash = "#trace";
window.dispatchEvent(new window.HashChangeEvent("hashchange"));
assert(!$("trace").hidden);
const issuance = $("issuance");
issuance.querySelector("summary").click();
assert(issuance.open);
assert.match(issuance.textContent, /shared market archive/);
assert.match(issuance.textContent, /11:00 Berlin/);
assert.equal(issuance.querySelector("a").href, data.sources.inputs.url + "#prices");
assert(!$("pipeline").contains(issuance));
assert.equal(errors.length, 0, errors.join("\n"));
dom.window.close();
process.stdout.write(
  "DOM checks passed: metrics, WIS placement, period/day navigation, clock change, model comparison, independent pipeline, keyboard stage selection and view navigation.\n",
);
