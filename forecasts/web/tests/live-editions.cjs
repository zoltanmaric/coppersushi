// Run with the same jsdom installation as viewer.cjs.
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const assert = require("node:assert/strict");
const { JSDOM } = require("jsdom");
const web = path.resolve(__dirname, "..");
const html = fs.readFileSync(path.join(web, "index.html"), "utf8")
  .replace('<script src="data.js" defer></script>', '<link id="historical-payload" href="data.js"><meta name="forecast-editions" content="/data/forecasts/editions/">');
const app = fs.readFileSync(path.join(web, "app.js"), "utf8");
const nextTurn = () => new Promise(resolve => setImmediate(resolve));

async function open(now, schedule = {ok: true, json: async () => ({publication_time: "11:15"})}) {
  const {window} = new JSDOM(html, {url: "https://example.test/forecasts/", runScripts: "outside-only"});
  const ActualDate = window.Date;
  window.Date = class extends ActualDate {
    constructor(...args) { super(...(args.length ? args : [now])); }
  };
  const requests = [];
  window.fetch = (url, options) => {
    if (String(url) === "https://example.test/data/forecasts/editions/schedule.json") return Promise.resolve(schedule);
    return new Promise(resolve => requests.push({url: String(url), options, resolve}));
  };
  window.eval(app);
  await nextTurn();
  return {window, requests, get: id => window.document.getElementById(id)};
}

test("the public page opens the latest due issue without loading historical evaluation", async () => {
  const {window, requests, get} = await open("2026-12-08T10:15:00Z");
  try {
    assert.equal(get("issued").hidden, false);
    assert.equal(get("live-day").value, "2026-12-09");
    assert.equal(requests[0].url, "https://example.test/data/forecasts/editions/2026-12-09.json");
    assert.equal(window.document.querySelector('script[src="data.js"]'), null);
    assert.match(get("issue-summary").textContent, /Loading.*2026-12-09/);
    requests[0].resolve({status: 404, ok: false});
    await nextTurn();
    assert.match(get("issue-summary").textContent, /No verified forecast.*2026-12-09/);
    assert(get("issue-prices").hidden);
    assert(get("error").hidden);
  } finally { window.close(); }
});

test("a forbidden edition cannot establish that the due forecast is missing", async () => {
  const {window, requests, get} = await open("2026-12-08T10:15:00Z");
  try {
    requests[0].resolve({status: 403, ok: false});
    await nextTurn();
    assert.match(get("issue-summary").textContent, /Could not load.*2026-12-09.*HTTP 403.*unpublished or access may be denied/);
    assert(get("issue-prices").hidden);
  } finally { window.close(); }
});

test("an older stored edition renders and survives an out-of-order response", async () => {
  const {window, requests, get} = await open("2026-12-08T10:14:59Z");
  try {
    assert.equal(get("live-day").value, "2026-12-08");
    const day = "2026-12-07";
    get("live-day").value = day;
    get("live-day").dispatchEvent(new window.Event("change"));
    assert(requests[0].options.signal.aborted);
    const start = Date.parse("2026-12-06T23:00:00Z");
    const quarters = Array.from({length: 96}, (_, i) => ({
      delivery_utc: new Date(start + i * 900000).toISOString(),
      prices: [10, 20, 30, 40, 50], reference: [0, 10, 20, 30, 40],
    }));
    requests[1].resolve({status: 200, ok: true, json: async () => ({
      date: day, issued: "2026-12-06T10:03:00Z", observed: "2026-12-06T10:04:00Z",
      deadline: "2026-12-06T10:15:00Z", fit: "test-fit", edition_sha256: "f".repeat(64),
      quantiles: [.025, .25, .5, .75, .975], quarters,
    })});
    await nextTurn();
    requests[0].resolve({status: 404, ok: false});
    await nextTurn();
    assert.equal(get("issue-quarters").children.length, 96);
    assert.equal(get("issue-prices").hidden, false);
    assert.equal(get("issue-quarters").firstChild.children[4].textContent, "30.00");
    get("issue-method").value = "reference";
    get("issue-method").dispatchEvent(new window.Event("change"));
    assert.equal(get("issue-quarters").firstChild.children[4].textContent, "20.00");
    assert.match(get("issue-summary").textContent, /2026-12-07.*96/);
    window.location.hash = "#explore";
    window.dispatchEvent(new window.HashChangeEvent("hashchange"));
    const source = get("historical-payload").href;
    assert([...window.document.scripts].some(script => script.src === source));
  } finally { window.close(); }
});

test("summer deadlines use Berlin summer time; malformed editions remain unavailable", async () => {
  const {window, requests, get} = await open("2027-03-28T09:15:00Z");
  try {
    assert.equal(get("live-day").value, "2027-03-29");
    requests[0].resolve({status: 200, ok: true, json: async () => ({date: "2027-03-29"})});
    await nextTurn();
    assert.match(get("issue-summary").textContent, /2027-03-29.*invalid/);
    assert(get("issue-prices").hidden);
  } finally { window.close(); }
});

for (const [label, day, firstUTC, count, duplicate, valid] of [
  ["spring transition", "2027-03-28", "2027-03-27T23:00:00Z", 92, false, true],
  ["autumn transition", "2027-10-31", "2027-10-30T22:00:00Z", 100, false, true],
  ["duplicate quarter", "2027-03-28", "2027-03-27T23:00:00Z", 92, true, false],
  ["wrong day", "2027-12-09", "2027-12-07T23:00:00Z", 96, false, false],
  ["short regular day", "2027-12-09", "2027-12-08T23:00:00Z", 92, false, false],
  ["long regular day", "2027-12-09", "2027-12-08T23:00:00Z", 100, false, false],
  ["off-grid start", "2027-12-09", "2027-12-08T23:01:00Z", 96, false, false],
  ["unexpected curve", "2027-12-09", "2027-12-08T23:00:00Z", 96, false, false],
]) {
  test("published Berlin delivery grid: " + label, async () => {
    const {window, requests, get} = await open(day + "T01:00:00Z");
    try {
      const points = Array.from({length: count}, (_, i) => ({
        utc: new Date(Date.parse(firstUTC) + i * 900000).toISOString(),
        q: {prices: [10, 20, 30, 40, 50], reference: [0, 10, 20, 30, 40]}, clock: "00:00 CET", actual: null,
      }));
      if (duplicate) points[2] = points[1];
      if (label === "unexpected curve") points[0].q.extra = ["bad"];
      requests[0].resolve({ok: true, json: async () => ({
        date: day, issued: firstUTC, observed: firstUTC, deadline: firstUTC,
        fit: "test-fit", edition_sha256: "f".repeat(64), quantiles: [.025, .25, .5, .75, .975], points,
      })});
      await nextTurn();
      assert.equal(get("issue-quarters").children.length, valid ? count : 0);
      assert.equal(get("issue-prices").hidden, !valid);
      if (!valid) assert.match(get("issue-summary").textContent, /incomplete or invalid/);
    } finally { window.close(); }
  });
}


test("the configured 11:30 publication time selects the next day only at its deadline", async () => {
  const schedule = {ok: true, json: async () => ({publication_time: "11:30"})};
  for (const [time, day] of [["10:29:59", "2026-12-08"], ["10:30:00", "2026-12-09"]]) {
    const {window, requests, get} = await open(`2026-12-08T${time}Z`, schedule);
    try {
      assert.equal(get("live-day").value, day);
      assert.equal(requests[0].url, `https://example.test/data/forecasts/editions/${day}.json`);
    } finally { window.close(); }
  }
});

test("a missing or invalid schedule leaves the due day unknown", async () => {
  for (const [schedule, message] of [
    [{ok: false, status: 403}, /HTTP 403/],
    [{ok: true, json: async () => ({})}, /Invalid Berlin publication time/],
    [{ok: true, json: async () => ({publication_time: "10:59"})}, /Invalid Berlin publication time/],
    [{ok: true, json: async () => ({publication_time: "24:00"})}, /Invalid Berlin publication time/],
  ]) {
    const {window, requests, get} = await open("2026-12-08T10:15:00Z", schedule);
    try {
      assert.match(get("issue-summary").textContent, message);
      assert(get("live-day").disabled);
      assert.equal(get("live-day").value, "");
      assert.deepEqual(requests, []);
    } finally { window.close(); }
  }
});

test("realised prices follow UTC quarters, preserve gaps and survive a method switch", async () => {
  const {window, requests, get} = await open("2027-10-31T01:00:00Z");
  try {
    const start = Date.parse("2027-10-30T22:00:00Z");
    const points = Array.from({length: 100}, (_, i) => ({
      utc: new Date(start + i * 900000).toISOString(),
      q: {prices: [10, 20, 30, 40, 50], reference: [0, 10, 20, 30, 40]}, clock: "00:00 CET", actual: null,
    }));
    const issue = {date: "2027-10-31", issued: "2027-10-30T09:00:00Z", observed: "2027-10-30T09:05:00Z",
      deadline: "2027-10-30T09:15:00Z", fit: "test-fit", edition_sha256: "f".repeat(64),
      quantiles: [.025, .25, .5, .75, .975], points};
    points[8].actual = 0;
    points[12].actual = -150;
    requests[0].resolve({ok: true, json: async () => issue});
    await nextTurn();
    const rows = get("issue-quarters").children;
    assert.equal(rows.length, 100);
    assert.equal(rows[8].children[0].textContent, "02:00 CEST");
    assert.equal(rows[12].children[0].textContent, "02:00 CET");
    assert.equal(rows[8].children[1].textContent, "0.00");
    assert.equal(rows[9].children[1].textContent, "unavailable");
    assert.equal(rows[12].children[1].textContent, "-150.00");
    assert.match(get("actuals-status").textContent, /2 of 100/);
    assert.equal(get("issue-chart").querySelectorAll("circle").length, 2);
    assert(Number(get("issue-chart").dataset.priceMin) < -150);
    get("issue-method").value = "reference";
    get("issue-method").dispatchEvent(new window.Event("change"));
    assert.equal(rows[12].children[1].textContent, "-150.00");
    assert.equal(requests.length, 1);
  } finally { window.close(); }
});
