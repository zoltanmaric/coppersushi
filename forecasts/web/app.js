"use strict";
(() => {
  const D = window.FORECAST;
  const $ = (id) => document.getElementById(id);
  const fmt = (n) => (n == null ? "unavailable" : Number(n).toFixed(2));
  const pct = (n) => (n == null ? "unavailable" : `${(n * 100).toFixed(1)}%`);
  const names = {
    system: "Automatic selection (with fallbacks)",
    reference: "Yesterday / last-week reference",
    prices: "Prices/calendar baseline",
    weather: "Price-history + weather model",
    demand: "Price-history + weather + demand model",
  };
  const methodDescriptions = {
    prices: "CatBoost learns from previous same-clock prices, recent daily price summaries and the German calendar.",
    reference: "Averages yesterday’s and last week’s same-clock prices. Uses the available price if one is absent, or an earlier same-quarter median if both are absent. Its bands come from training-period errors.",
    system: "The older workflow could select a simpler method if inputs or prediction failed. The method used is shown below the chart.",
    weather: "Adds temperature, wind and solar radiation forecasts to the price and calendar inputs.",
    demand: "Adds German demand forecasts to the weather model.",
  };
  const ns = "http://www.w3.org/2000/svg";
  function svg(tag, attrs, parent, text) {
    const e = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    if (text != null) e.textContent = text;
    parent.append(e);
    return e;
  }
  function el(tag, text, cls) {
    const e = document.createElement(tag);
    if (text != null) e.textContent = text;
    if (cls) e.className = cls;
    return e;
  }
  function definition(parent, key, value) {
    parent.append(el("dt", key), el("dd", String(value)));
  }
  function option(parent, value, text) {
    const o = el("option", text);
    o.value = value;
    parent.append(o);
  }
  try {
    if (!D || D.schema_version !== 1)
      throw Error(
        "No supported export loaded. Generate this website with python -m forecasts.explain.",
      );
    const historical = D.model_method == null;
    const model = D.model_method ?? "system";
    const evidenceStatus = {
      accepted_baseline: "Accepted baseline",
      invalid: "Invalid experiment",
      superseded: "Superseded experiment",
    }[D.evidence_status] ?? "Evidence status unknown";
    const methods = [model, ...Object.keys(D.report.metrics).filter((name) => name !== model)];
    for (const method of methods) {
      option($("method"), method, names[method]);
      definition($("method-descriptions"), names[method], methodDescriptions[method]);
    }
    if (historical) {
      $("status").textContent = "HISTORICAL DIAGNOSTIC";
      $("historical-notice").hidden = false;
      $("historical-notice").textContent =
        `${evidenceStatus}. These forecasts use the earlier workflow with weather, demand and fallback options. The model and pipeline views describe the prices/calendar baseline.`;
    } else if (D.evidence_status === "superseded" || D.evidence_status === "invalid") {
      $("status").textContent = evidenceStatus.toUpperCase();
    } else if (D.run.exploratory) {
      $("status").textContent = "EXPLORATORY RUN";
    } else if (D.evidence_status === "accepted_baseline") {
      $("status").textContent = "ACCEPTED BASELINE";
    }
    const review = D.review;
    if (review?.result) {
      const summary = $("review-summary");
      summary.hidden = false;
      const details = $("review-details");
      definition(details, "Result", review.result);
      definition(details, "Limitations", Array.isArray(review.limitations) ? review.limitations.join(" ") : review.limitations);
      definition(details, "Decision", review.decision);
    }
    const historicalStatus = $("status").textContent;
    const ops = D.operations;
    const berlinTime = (value) => new Intl.DateTimeFormat("en-GB", {
      timeZone: "Europe/Berlin", dateStyle: "medium", timeStyle: "long",
    }).format(new Date(value));
    function renderIssued() {
      const day = ops.days.find((item) => item.date === $("issued-day").value);
      $("issue-prices").hidden = !day?.quarters;
      $("issue-summary").textContent = day?.error ?? (day
        ? `Verified live issue · ${day.quarters.length} quarters · Monthly fit ${day.fit}`
        : "No delivery dates were due in this export.");
      $("issue-times").textContent = day?.quarters
        ? `Issued ${berlinTime(day.issued)} · First verified read ${berlinTime(day.observed)} · Deadline ${berlinTime(day.deadline)}`
        : day?.deadline ? `Deadline ${berlinTime(day.deadline)}` : "";
      $("issue-digest").textContent = day?.edition_sha256 ?? "";
      $("issue-head").replaceChildren();
      $("issue-rows").replaceChildren();
      if (!day?.quarters) return;
      drawIssuedCurve(day.quarters, $("issue-method").value);
      const head = el("tr");
      for (const label of ["Berlin time", ...day.quantiles.map((q) => `P${q * 100}`)]) head.append(el("th", label));
      $("issue-head").append(head);
      for (const quarter of day.quarters) {
        const row = el("tr");
        row.append(el("th", berlinTime(quarter.delivery_utc)));
        for (const value of quarter[$("issue-method").value]) row.append(el("td", fmt(value)));
        $("issue-rows").append(row);
      }
    }
    function drawIssuedCurve(quarters, method) {
      const chart = $("issued-chart");
      chart.replaceChildren();
      const values = quarters.map((quarter) => quarter[method]);
      const ranges = quarters.flatMap((q) => [q.prices, q.reference]);
      const low = Math.floor(Math.min(...ranges.map((q) => q[0])));
      const high = Math.max(low + 1, Math.ceil(Math.max(...ranges.map((q) => q[4]))));
      const x = (i) => 64 + 665 * i / (values.length - 1);
      const y = (price) => 190 - 169 * (price - low) / (high - low);
      for (const price of [low, (high + low) / 2, high]) {
        svg("line", {x1: 60, x2: 732, y1: y(price), y2: y(price), stroke: "var(--line)"}, chart);
        svg("text", {x: 54, y: y(price) + 4, "text-anchor": "end"}, chart, price.toFixed(1));
      }
      const points = (k) => values.map((q, i) => `${x(i)},${y(q[k])}`);
      for (const [lo, hi, fill] of [[0, 4, "var(--band-wide)"], [1, 3, "var(--band)"]]) {
        svg("polygon", {points: points(lo).concat(points(hi).reverse()).join(" "), fill}, chart);
      }
      svg("polyline", {points: points(2).join(" "), fill: "none", stroke: "var(--gold)", "stroke-width": 2}, chart);
      const clock = new Intl.DateTimeFormat("en-GB", {timeZone: "Europe/Berlin", timeStyle: "short"});
      for (const i of [0, Math.floor(values.length / 2), values.length - 1]) {
        svg("text", {x: x(i), y: 213, "text-anchor": "middle"}, chart, clock.format(new Date(quarters[i].delivery_utc)));
      }
    }
    if (ops) {
      $("issued-link").hidden = false;
      $("issued-as-of").textContent = `AWS snapshot · ${berlinTime(ops.checked_at)}`;
      $("schedule-snapshot").hidden = false;
      $("aws-as-of").textContent = `${ops.region} · Checked ${berlinTime(ops.checked_at)}`;
      for (const item of ops.schedules) {
        $("schedules").append(el("li", `${item.name} · ${item.state.toLowerCase()} · ${item.expression} ${item.zone} · ${item.workflow} v${item.version}`));
      }
      for (const day of [...ops.days].reverse()) option($("issued-day"), day.date, day.date);
      $("issued-day").addEventListener("change", renderIssued);
      $("issue-method").addEventListener("change", renderIssued);
      renderIssued();
    }
    const views = ["explore", "understand", "trace", ...(ops ? ["issued"] : [])];
    let index = 0,
      quarterIndex = 0,
      node = "features";
    let sortKey = null, sortDirection = 1;
    let minimum = Infinity, maximum = -Infinity;
    for (const day of D.days) {
      for (const point of day.points) {
        const values = Object.values(point.q).flat();
        if (point.actual != null) values.push(point.actual);
        for (const value of values) {
          minimum = Math.min(minimum, value);
          maximum = Math.max(maximum, value);
        }
      }
    }
    const padding = Math.max((maximum - minimum) * 0.08, 1);
    const priceScale = { low: minimum - padding, high: maximum + padding };
    const params = new URLSearchParams(location.hash.split("?")[1] || "");
    if (params.has("day")) {
      const i = D.days.findIndex((d) => d.date === params.get("day"));
      if (i >= 0) index = i;
    }
    if (methods.includes(params.get("method")))
      $("method").value = params.get("method");
    for (const m of Object.keys(D.report.breakdowns.month))
      option($("period"), m, m);
    function visibleIndices() {
      return D.days.flatMap((d, i) =>
        $("period").value === "all" || d.date.startsWith($("period").value)
          ? [i]
          : [],
      );
    }
    function address(view) {
      if (view === "trace" || view === "issued") return "#" + view;
      return `#${view}?day=${D.days[index].date}&method=${$("method").value}&period=${$("period").value}`;
    }
    function route() {
      const view = location.hash.slice(1).split("?")[0] || (ops ? "issued" : "explore");
      const target = views.includes(view)
        ? view
        : "explore";
      const p = new URLSearchParams(location.hash.split("?")[1] || "");
      if (p.has("day")) {
        const i = D.days.findIndex((d) => d.date === p.get("day"));
        if (i >= 0) index = i;
      }
      if (
        p.get("period") === "all" ||
        Object.hasOwn(D.report.breakdowns.month, p.get("period"))
      )
        $("period").value = p.get("period");
      if (!visibleIndices().includes(index)) index = visibleIndices()[0];
      overview();
      if (methods.includes(p.get("method")))
        $("method").value = p.get("method");
      $("status").textContent = target === "issued" ? "AWS ISSUANCE" : historicalStatus;
      $("review-summary").hidden = target === "issued" || !review?.result;
      $("historical-notice").hidden = target === "issued" || !historical;
      for (const section of document.querySelectorAll(".view"))
        section.hidden = section.id !== target;
      for (const a of document.querySelectorAll("nav a")) {
        if (a.dataset.view === target) a.setAttribute("aria-current", "page");
        else a.removeAttribute("aria-current");
      }
      renderDay();
    }
    function links() {
      for (const a of document.querySelectorAll('a[href^="#"]')) {
        const target = a.getAttribute("href").slice(1).split("?")[0];
        if (views.includes(target))
          a.href = address(target);
      }
    }
    function refreshAddress() {
      const view = location.hash.slice(1).split("?")[0] || (ops ? "issued" : "explore");
      history.replaceState(null, "", address(view));
      links();
    }
    function overview() {
      const period = $("period").value;
      const group =
        period === "all" ? D.report : D.report.breakdowns.month[period];
      const m = group.metrics[model],
        r = group.metrics.reference;
      $("population").textContent =
        `${period === "all" ? `${D.days[0].date} – ${D.days.at(-1).date}` : period} · ${m.rows.toLocaleString()} scored quarters${historical ? ` · ${group.missing_truth} missing outcomes` : ""} · dates in Europe/Berlin`;
      $("metrics").replaceChildren();
      for (const [key, label, value, sub] of [
        [
          "wis",
          "Weighted interval score (WIS) ↓",
          fmt(m.wis),
          `Reference ${fmt(r.wis)} · €/MWh`,
        ],
        [
          "coverage",
          "Observed 95% coverage",
          pct(m.coverage_95),
          `Nominal 95% · reference ${pct(r.coverage_95)}`,
        ],
      ]) {
        const card = el("div", null, "metric");
        card.append(
          el("span", label, "metric-label"),
          el("span", value, "metric-value"),
          el("span", sub, "metric-sub"),
        );
        if (key === "wis") {
          card.append(
            el(
              "p",
              "Balances median error, band width and misses outside the bands. Lower is better; this is not a typical price error.",
              "metric-caption",
            ),
          );
          const teaching = $("wis-template").content.cloneNode(true);
          sourceLinks(teaching);
          card.append(teaching);
        }
        $("metrics").append(card);
      }
      $("verdict-title").textContent = m.wis === r.wis
        ? "WIS matches the reference."
        : `${m.wis < r.wis ? "Lower" : "Higher"} WIS than the reference.`;
      const c = D.report.comparison[model];
      const uncertainty = period === "all" && c?.ci_95
        ? `The full-period WIS difference is ${fmt(c.wis_difference)} €/MWh. Using ${D.config.bootstrap.block_days}-day blocks, the paired 95% interval is ${fmt(c.ci_95[0])} to ${fmt(c.ci_95[1])}.`
        : period === "all" ? "" : "This monthly comparison is descriptive.";
      $("verdict-text").textContent =
        `The nominal 95% band contained ${pct(m.coverage_95)} of observed prices in this period. ${uncertainty}`;
      if (!m.rows) {
        $("verdict-title").textContent = "No observed prices in this period.";
        $("verdict-text").textContent =
          "Forecasts remain visible, but scores and observed coverage cannot be calculated without outcomes.";
      }
      renderComparison(group);
    }
    function renderComparison(group) {
      $("comparison").replaceChildren();
      const rows = Object.entries(group.metrics);
      if (sortKey) rows.sort(([a, x], [b, y]) => {
        const left = sortKey === "name" ? names[a] : x[sortKey];
        const right = sortKey === "name" ? names[b] : y[sortKey];
        if (left == null) return right == null ? 0 : 1;
        if (right == null) return -1;
        return sortDirection * (sortKey === "name" ? left.localeCompare(right) : left - right);
      });
      for (const button of document.querySelectorAll("[data-sort]")) {
        const active = button.dataset.sort === sortKey;
        button.closest("th").setAttribute("aria-sort", active ? (sortDirection === 1 ? "ascending" : "descending") : "none");
        button.querySelector(".sort-indicator").textContent = active ? (sortDirection === 1 ? " ▲" : " ▼") : " ↕";
      }
      for (const [n, s] of rows) {
        const tr = el("tr");
        for (const value of [
          names[n],
          fmt(s.wis),
          fmt(s.median_mae),
          fmt(s.median_rmse),
          pct(s.coverage_50),
          pct(s.coverage_95),
          fmt(s.width_50),
          fmt(s.width_95),
        ])
          tr.append(el("td", value));
        $("comparison").append(tr);
      }
    }
    function chart(day, method) {
      const root = $("chart");
      root.replaceChildren();
      svg(
        "title",
        { id: "chart-title" },
        root,
        `${names[method]} and realised prices, ${day.date}`,
      );
      svg(
        "desc",
        { id: "chart-desc" },
        root,
        "Median with central 50% and 95% bands. Hover over the chart or use the daily values table to read exact prices. The price scale is fixed across all saved days and methods.",
      );
      const points = day.points,
        reference = $("reference").checked && method !== "reference",
        W = 1100,
        H = 760,
        L = 64,
        R = 22,
        T = 30,
        B = 42;
      const { low, high } = priceScale;
      root.dataset.priceMin = low;
      root.dataset.priceMax = high;
      const x = (i) => L + ((W - L - R) * i) / Math.max(points.length - 1, 1),
        y = (v) => T + ((H - T - B) * (high - v)) / (high - low);
      for (let j = 0; j <= 5; j++) {
        const v = low + ((high - low) * j) / 5;
        svg(
          "line",
          { x1: L, x2: W - R, y1: y(v), y2: y(v), stroke: "var(--line)" },
          root,
        );
        svg(
          "text",
          {
            x: L - 12,
            y: y(v) + 4,
            "text-anchor": "end",
            fill: "var(--muted)",
            "font-size": 12,
          },
          root,
          v.toFixed(0),
        );
      }
      svg(
        "text",
        { x: L, y: 15, fill: "var(--muted)", "font-size": 12 },
        root,
        "€/MWh",
      );
      if (low < 0 && high > 0)
        svg(
          "line",
          {
            x1: L,
            x2: W - R,
            y1: y(0),
            y2: y(0),
            stroke: "var(--muted)",
            "stroke-dasharray": "4 4",
          },
          root,
        );
      const pathFor = (values) =>
        values.map((v, i) => `${i ? "L" : "M"}${x(i)},${y(v)}`).join(" ");
      function band(name, a, b, fill, opacity = 1) {
        const upper = points.map((p) => p.q[name][b]),
          lower = points.map((p) => p.q[name][a]);
        const path =
          pathFor(upper) +
          " " +
          lower
            .map(
              (v, i) =>
                `L${x(points.length - 1 - i)},${y(lower[points.length - 1 - i])}`,
            )
            .join(" ") +
          " Z";
        svg("path", { d: path, fill, opacity }, root);
      }
      if (reference)
        band("reference", 0, 4, "var(--gold)", 0.22);
      band(method, 0, 4, "var(--band-wide)");
      band(method, 1, 3, "var(--band)");
      svg(
        "path",
        {
          d: pathFor(points.map((p) => p.q[method][2])),
          fill: "none",
          stroke: "var(--teal)",
          "stroke-width": 2.5,
        },
        root,
      );
      if (reference)
        svg(
          "path",
          {
            d: pathFor(points.map((p) => p.q.reference[2])),
            fill: "none",
            stroke: "var(--gold)",
            "stroke-width": 2,
            "stroke-dasharray": "7 5",
          },
          root,
        );
      let actual = "",
        connected = false;
      points.forEach((p, i) => {
        if (p.actual == null) {
          connected = false;
          return;
        }
        actual += `${connected ? "L" : "M"}${x(i)},${y(p.actual)} `;
        connected = true;
      });
      svg(
        "path",
        { d: actual, fill: "none", stroke: "var(--ink)", "stroke-width": 2.2 },
        root,
      );
      for (
        let i = 0;
        i < points.length;
        i += Math.max(1, Math.floor(points.length / 6))
      )
        svg(
          "text",
          {
            x: x(i),
            y: H - 14,
            "text-anchor": "middle",
            fill: "var(--muted)",
            "font-size": 12,
          },
          root,
          points[i].clock.slice(0, 5),
        );
      const selected = quarterIndex;
      svg(
        "line",
        {
          id: "cursor",
          x1: x(selected),
          x2: x(selected),
          y1: T,
          y2: H - B,
          stroke: "var(--accent)",
          "stroke-dasharray": "3 4",
        },
        root,
      );
      root.onpointermove = (e) => {
        const p = root.createSVGPoint();
        p.x = e.clientX;
        p.y = e.clientY;
        const local = p.matrixTransform(root.getScreenCTM().inverse());
        const i = Math.max(
          0,
          Math.min(
            points.length - 1,
            Math.round(((local.x - L) / (W - L - R)) * (points.length - 1)),
          ),
        );
        quarterIndex = i;
        pointDetail();
      };
      $("reference-legend").hidden = !reference;
      $("reference-control").hidden = method === "reference";
    }
    function pointDetail() {
      const day = D.days[index],
        i = quarterIndex,
        p = day.points[i],
        q = p.q[$("method").value];
      $("point-detail").textContent =
        `${p.clock} · Actual ${fmt(p.actual)} · Median ${fmt(q[2])} · 50% [${fmt(q[1])}, ${fmt(q[3])}] · 95% [${fmt(q[0])}, ${fmt(q[4])}] €/MWh`;
      const cursor = $("cursor");
      if (cursor) {
        const x =
          64 + ((1100 - 64 - 22) * i) / Math.max(day.points.length - 1, 1);
        cursor.setAttribute("x1", x);
        cursor.setAttribute("x2", x);
      }
    }
    function renderDay() {
      const d = D.days[index],
        method = $("method").value,
        m = d.metrics[method];
      const visible = visibleIndices();
      $("day").min = D.days[visible[0]].date;
      $("day").max = D.days[visible.at(-1)].date;
      $("day").value = d.date;
      $("previous").disabled = index === visible[0];
      $("next").disabled = index === visible.at(-1);
      quarterIndex = Math.min(quarterIndex, d.points.length - 1);
      $("day-title").textContent = new Intl.DateTimeFormat("en-GB", {
        dateStyle: "long",
        timeZone: "UTC",
      }).format(new Date(d.date + "T12:00:00Z"));
      chart(d, method);
      pointDetail();
      $("day-metrics").replaceChildren();
      for (const [label, value] of [
        ["Daily WIS", fmt(m.wis)],
        ["Median MAE", fmt(m.median_mae)],
        ["95% coverage", pct(m.coverage_95)],
        ["Scored quarters", m.rows],
      ]) {
        const item = el("span", `${label} `);
        item.append(el("strong", value));
        $("day-metrics").append(item);
      }
      const timing = `${d.points.length} delivery quarters · Issue deadline ${d.issue}.`;
      $("day-context").textContent = historical ? historicalDayContext(d, timing) : timing;
      $("quarters").replaceChildren();
      for (const p of d.points) {
        const tr = el("tr");
        for (const v of [p.clock, fmt(p.actual), ...p.q[method].map(fmt)])
          tr.append(el("td", v));
        $("quarters").append(tr);
      }
      links();
    }
    function historicalDayContext(d, timing) {
      const chosen = [...new Set(d.points.map((p) => p.selected))]
          .map((n) => names[n])
          .join(", "),
        reasons = [...new Set(d.points.map((p) => p.reason).filter(Boolean))];
      return `${timing} ${d.missing_truth} missing outcomes. The historical workflow used ${chosen}. ${
          reasons.length
            ? `Fallback: ${reasons
                .map((reason) =>
                  reason
                    .split(";")
                    .map((part) => {
                      const [model, cause] = part.split(":");
                      return `${names[model] || model}: ${{ demand_source_unavailable: "no eligible demand forecast", weather_source_unavailable: "weather source unavailable", price_lags_unavailable: "price history unavailable", prediction_failure: "model execution failed" }[cause] || cause}`;
                    })
                    .join("; "),
                )
                .join("; ")}.`
            : "No source fallback."
        }`;
    }
    function renderWorkedExample() {
      const example = D.worked_example;
      if (!example) return;
      $("worked-example").hidden = false;
      $("example-intro").textContent = `Follow the 00:00 and 00:15 Berlin quarters for delivery on ${example.day}. See yesterday’s auction prices become model inputs, inspect the ${example.training_day} rows used for monthly training, then compare the predictions with the realised price in the official backtest.`;
      $("example-id").textContent = `Registered backtest ${example.run} · snapshot ${example.snapshot} · monthly fit ${example.fit}. Daily features match the saved feature table. Raw model, ordered model and reference quantiles match every saved quarter within the registered numerical tolerance.`;
      // Lanes separate branches. Only dependencies determine depth.
      const topology = [
        ["source", 2, []], ["series", 2, ["source"]], ["versions", 2, ["series"]],
        ["eligible", 1, ["versions"]], ["labels", 2, ["versions"]],
        ["training", 3, ["versions"]], ["truth", 4, ["versions"]],
        ["history", 1, ["eligible"]], ["pairs", 3, ["training", "labels"]],
        ["lags", 1, ["history"]], ["errors", 2, ["pairs"]], ["train-x", 3, ["pairs"]],
        ["features", 1, ["lags"]], ["reference", 2, ["errors", "labels"]],
        ["model", 3, ["train-x", "pairs"]], ["daily-x", 1, ["features"]],
        ["reference-q", 2, ["features", "reference"]],
        ["raw", 1, ["daily-x", "model"]], ["ordered", 1, ["raw"]],
        ["predictions", 1, ["reference-q", "ordered", "raw", "features"]],
        ["scored", 1, ["predictions", "truth"]],
      ];
      const layout = $("graph-layout"), port = $("graph-port"), world = $("graph-world");
      const edges = $("graph-edges"), cards = new Map();
      const products = new Map(example.stages.map(stage => [stage.key, stage]));
      const ranks = new Map();
      for (const [id, lane, parents] of topology) {
        const rank = 1 + Math.max(0, ...parents.map(parent => ranks.get(parent)));
        ranks.set(id, rank);
        const stage = products.get(id);
        const group = el("div", null, "graph-group");
        group.dataset.product = id;
        group.style.gridArea = `${lane} / ${rank}`;
        const operation = el("details", null, "graph-operation");
        const source = el("a", stage.owner);
        source.href = `https://github.com/zoltanmaric/coppersushi/blob/34763080f9cf438bf044820085b8f0491206e2ab/forecasts/${stage.owner}`;
        source.target = "_blank";
        source.rel = "noopener";
        operation.append(el("summary", stage.title), el("p", stage.description), source);
        const data = el("details", null, "graph-data");
        const summary = el("summary");
        summary.append(el("code", stage.name), document.createTextNode(" · " + stage.contract));
        const shape = stage.shape;
        let dimensions;
        if (id === "pairs") dimensions = `rows: ${shape[0].toLocaleString()} × ${shape[1] - 1} · targets: ${shape[0].toLocaleString()}`;
        else if (["series", "labels", "truth"].includes(id)) dimensions = `${shape[0].toLocaleString()} entries`;
        else if (id === "errors") dimensions = `${shape[0].toLocaleString()} errors`;
        else if (id === "reference") dimensions = `${Object.keys(stage.json).length} fields`;
        else if (stage.artifact) dimensions = stage.artifact;
        else dimensions = `${shape[0].toLocaleString()} × ${shape[1]}`;
        summary.append(el("small", dimensions));
        data.append(summary);
        if (shape) data.append(el("small", "Two sample records"));
        if (stage.json) {
          data.append(el("pre", JSON.stringify(stage.json, null, 2)));
        } else if (stage.artifact) {
          data.append(el("code", stage.checksum));
        } else if (["series", "labels", "truth"].includes(id)) {
          data.append(el("pre", stage.rows.map(row => Object.values(row).join(" → ")).join("\n")));
        } else if (["train-x", "daily-x", "raw", "ordered", "reference-q"].includes(id)) {
          data.append(el("pre", "[\n" + stage.rows.map(row => "  [" + Object.values(row).join(", ") + "]").join(",\n") + "\n]"));
          const fields = el("details");
          fields.append(el("summary", "Column order"), el("pre", Object.keys(stage.columns).join("\n")));
          data.append(fields);
        } else {
          const table = el("table");
          const header = table.createTHead().insertRow();
          for (const label of ["Field", "Type", "Quarter 1", "Quarter 2"]) header.append(el("th", label));
          const body = table.createTBody();
          for (const [name, type] of Object.entries(stage.columns)) {
            const row = body.insertRow();
            const field = el("th", name);
            const notes = {
              valid_utc: "Start of the 15-minute delivery interval, in UTC.",
              timing_evidence: "For these rows, replay assumes the archived price for an earlier delivery date was available by the 11:00 Berlin cutoff. Its publication and retrieval times are unknown.",
              version_id: "Identifies one quarter in one particular ZIP. Derived from the ZIP’s SHA-256 and the UTC start of delivery.",
              raw_key: "Storage path of the original ZIP. Both quarters came from the same file. Its SHA-256 identifies the exact bytes.",
            };
            const priceVersion = id === "versions" || id === "eligible";
            if (priceVersion && notes[name]) field.append(el("small", notes[name], "field-note"));
            row.append(field, el("td", type));
            for (const sample of stage.rows) {
              const cell = row.insertCell();
              if (priceVersion && (name === "raw_key" || name === "version_id")) {
                const exact = el("details", null, "identifier");
                const hash = sample.raw_key.split("/").at(-2);
                const caption = name === "raw_key" ? `SMARD price ZIP · ${hash.slice(0, 8)}`
                  : `SMARD DE–LU · ${sample.valid_utc} · ZIP ${hash.slice(0, 8)}`;
                exact.append(el("summary", caption), el("code", sample[name]));
                cell.append(exact);
              } else cell.textContent = sample[name] ?? "null";
            }
          }
          data.append(table);
        }
        group.append(operation, data);
        layout.append(group);
        cards.set(id, {group, operation, data});
      }

      function highlightConnections() {
        const active = layout.querySelector(".graph-group:hover") || layout.querySelector(".graph-group:focus-within");
        const key = active?.dataset.product;
        for (const path of edges.querySelectorAll(".flow-edge")) {
          const touches = key && (path.dataset.from === key || path.dataset.to === key);
          path.classList.toggle("edge-muted", Boolean(key && !touches));
          path.classList.toggle("edge-active", Boolean(touches));
          if (touches) edges.append(path);
        }
      }
      for (const event of ["pointerover", "pointerleave", "focusin", "focusout"])
        layout.addEventListener(event, highlightConnections);

      let scale = 1;
      function sizeWorld() {
        world.style.width = (layout.offsetWidth * scale) + "px";
        world.style.height = (layout.offsetHeight * scale) + "px";
        layout.style.transform = `scale(${scale})`;
      }
      let centered = false;
      function drawEdges() {
        if (!layout.offsetWidth) return;
        edges.querySelectorAll("path.flow-edge").forEach(path => path.remove());
        function connect(from, to, x, y, tx, ty, detour) {
          const mid = tx - Math.min(24, (tx - x) / 2);
          const d = detour == null
            ? `M${x} ${y} H${mid} V${ty} H${tx}`
            : `M${x} ${y} h12 V${detour} H${mid} V${ty} H${tx}`;
          svg("path", {d, "data-from": from, "data-to": to, class: "flow-edge", "marker-end": "url(#edge-tip)"}, edges);
        }
        for (const [id, , parents] of topology) {
          const {group, operation, data} = cards.get(id);
          const left = group.offsetLeft;
          const y = group.offsetTop + 22;
          connect(id, id, left + operation.offsetWidth, y, left + data.offsetLeft, y);
          for (const [index, parent] of parents.entries()) {
            const from = cards.get(parent).group;
            const inlet = y + (index - (parents.length - 1) / 2) * 7;
            connect(parent, id, from.offsetLeft + from.offsetWidth, from.offsetTop + 22,
              left, inlet, ranks.get(id) - ranks.get(parent) > 1 ? from.offsetTop - 16 : null);
          }
        }
        sizeWorld();
        if (!centered && port.clientWidth) {
          const root = cards.get("source").group;
          port.scrollTop = root.offsetTop - port.clientHeight / 3;
          centered = true;
        }
      }
      function zoom(next, x = port.clientWidth / 2, y = port.clientHeight / 2) {
        if (!(next > 0) || !Number.isFinite(next)) return;
        const factor = next / scale;
        const left = (port.scrollLeft + x) * factor - x;
        const top = (port.scrollTop + y) * factor - y;
        scale = next;
        sizeWorld();
        port.scrollLeft = left;
        port.scrollTop = top;
        $("graph-reset").textContent = Math.round(100 * scale) + "%";
      }
      function setDataOpen(open) {
        for (const {data} of cards.values()) data.open = open;
      }
      $("graph-expand").onclick = () => setDataOpen(true);
      $("graph-collapse").onclick = () => setDataOpen(false);
      $("graph-plus").onclick = () => zoom(scale * 1.25);
      $("graph-minus").onclick = () => zoom(scale / 1.25);
      $("graph-reset").onclick = () => zoom(1);
      $("graph-fit").onclick = () => zoom(Math.min(port.clientWidth / layout.offsetWidth, port.clientHeight / layout.offsetHeight), 0, 0);
      port.addEventListener("wheel", event => {
        if (!event.ctrlKey && !event.metaKey) return;
        event.preventDefault();
        const rect = port.getBoundingClientRect();
        zoom(scale * Math.exp(-event.deltaY * 0.008), event.clientX - rect.left, event.clientY - rect.top);
      }, {passive: false});
      if (typeof ResizeObserver !== "undefined") {
        const observer = new ResizeObserver(drawEdges);
        for (const {group} of cards.values()) observer.observe(group);
        observer.observe(layout);
      }
      drawEdges();
    }
    function renderPipeline() {
      const root = $("pipeline");
      root.replaceChildren();
      for (const phase of D.pipeline.diagram) {
        const section = el("section", null, "pipeline-phase");
        section.append(el("h3", phase.title));
        for (const row of phase.rows) {
          if (row.connection)
            section.append(el("p", row.connection, "pipeline-connection"));
          const nodes = el("div", null, "pipeline-row");
          for (const stage of row.nodes) {
            const button = el("button", null, `pipeline-node ${stage.kind}`);
            button.type = "button";
            button.setAttribute("role", "button");
            button.setAttribute("aria-pressed", String(stage.id === node));
            button.setAttribute("aria-controls", "node-detail");
            button.append(el("span", stage.kind === "data" ? "DATA" : "OPERATION", "eyebrow"),
              el("strong", stage.label), el("span", stage.sub));
            const activate = () => {
              node = stage.id;
              for (const sibling of root.querySelectorAll("button"))
                sibling.setAttribute("aria-pressed", String(sibling === button));
              nodeDetail();
            };
            button.onclick = activate;
            nodes.append(button);
          }
          section.append(nodes);
        }
        root.append(section);
      }
      nodeDetail();
    }
    function nodeDetail() {
      const stage = D.pipeline[node],
        panel = $("node-detail");
      panel.replaceChildren(
        el("p", "HOW THIS STAGE WORKS", "eyebrow"),
        el("h3", stage.title),
      );
      const explanation = el("dl");
      for (const [label, key] of [
        ["What comes in", "input"],
        ["What happens, and why", "operation"],
        ["What goes out", "output"],
      ])
        definition(explanation, label, stage[key]);
      panel.append(explanation);
      if (stage.technical) {
        const technical = el("details");
        technical.append(el("summary", "Technical details"), el("p", stage.technical));
        panel.append(technical);
      }
      const evidence = el("details");
      evidence.append(el("summary", "Evidence from this saved run"));
      const facts = el("dl");
      evidence.append(facts);
      definition(facts, "Run", D.run.run_id);
      if (["prices", "snapshot"].includes(node))
        definition(facts, "Input snapshot", D.snapshot);
      if (node === "features")
        for (const [name, count] of Object.entries(D.features))
          definition(facts, names[name], `${count} input columns`);
      if (["fit", "labels"].includes(node)) {
        definition(facts, "Training begins", D.config.train_start);
        definition(facts, "Monthly fitted folds", Object.keys(D.folds).length);
        if (node === "fit")
          definition(
            facts,
            "Saved settings",
            JSON.stringify(D.config.catboost),
          );
      }
      if (node === "predict")
        for (const [name, fraction] of Object.entries(
          D.report.raw_crossing_fraction,
        ))
          definition(
            facts,
            `${names[name]}: raw crossing fraction`,
            pct(fraction),
          );
      if (["truth", "score"].includes(node)) {
        definition(facts, "Scored quarters", D.report.scored_rows);
        definition(facts, "Missing outcomes", D.report.missing_truth);
      }
      if (!historical) panel.append(evidence);
      const link = el("a", "Read the source contract ↗");
      link.href =
        D.sources[
          ["prices", "select", "snapshot"].includes(node)
            ? "inputs"
            : "evaluation"
        ].url;
      panel.append(link);
    }
    function sourceLinks(root) {
      for (const a of root.querySelectorAll("[data-source]"))
        a.href =
          D.sources[a.dataset.source].url +
          (a.dataset.anchor ? "#" + a.dataset.anchor : "");
    }
    sourceLinks(document);
    if (!historical) {
      const { [model]: scored, reference } = D.report.metrics;
      $("coverage-explanation").textContent =
        `Across the full evaluation, the nominal 95% baseline band covered ${pct(scored.coverage_95)} of observed quarters with a mean width of ${fmt(scored.width_95)} €/MWh. The reference covered ${pct(reference.coverage_95)} with a mean width of ${fmt(reference.width_95)} €/MWh.`;
    }
    for (const [k, v] of Object.entries(D.report.timing_limits))
      definition($("timing"), k, v);
    $("identity").textContent =
      `Run ${D.run.run_id} · ${evidenceStatus} · ${D.days.length} delivery days`;
    for (const [k, v] of Object.entries({
      ...D.run,
      snapshot: D.snapshot,
      manifest_sha256: D.manifest_sha256,
    }))
      definition($("provenance"), k.replaceAll("_", " "), v);
    for (const [name, hash] of Object.entries(D.presentation_sha256))
      definition($("provenance"), `Presentation: ${name}`, hash);
    for (const source of Object.values(D.sources)) {
      const li = el("li"),
        a = el("a", source.path);
      a.href = source.url;
      li.append(
        a,
        el(
          "span",
          ` · ${source.revision.slice(0, 12)} · SHA256 ${source.sha256}`,
        ),
      );
      $("sources").append(li);
    }
    for (const button of document.querySelectorAll("[data-sort]")) {
      button.onclick = () => {
        sortDirection = sortKey === button.dataset.sort ? -sortDirection : 1;
        sortKey = button.dataset.sort;
        const period = $("period").value;
        renderComparison(period === "all" ? D.report : D.report.breakdowns.month[period]);
      };
    }
    $("period").onchange = () => {
      if (!visibleIndices().includes(index)) index = visibleIndices()[0];
      overview();
      renderDay();
      refreshAddress();
    };
    $("day").onchange = () => {
      const selected = D.days.findIndex((d) => d.date === $("day").value);
      if (visibleIndices().includes(selected)) index = selected;
      renderDay();
      refreshAddress();
    };
    $("previous").onclick = () => {
      const visible = visibleIndices();
      index = visible[Math.max(0, visible.indexOf(index) - 1)];
      renderDay();
      refreshAddress();
    };
    $("next").onclick = () => {
      const visible = visibleIndices();
      index = visible[Math.min(visible.length - 1, visible.indexOf(index) + 1)];
      renderDay();
      refreshAddress();
    };
    $("method").onchange = () => {
      renderDay();
      refreshAddress();
    };
    $("reference").onchange = () => renderDay();
    window.addEventListener("hashchange", route);
    renderWorkedExample();
    renderPipeline();
    overview();
    route();
  } catch (e) {
    $("error").hidden = false;
    $("error").textContent = `Unable to display this export: ${e.message}`;
    console.error(e);
  }
})();
