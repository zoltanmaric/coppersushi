"use strict";
(() => {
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
  const liveEditions = document.querySelector('meta[name="forecast-editions"]');
  const hasIssues = Boolean(liveEditions || window.FORECAST?.operations);
  function latestDueDelivery(now, publicationTime) {
    const parts = new Intl.DateTimeFormat("en-GB", {
      timeZone: "Europe/Berlin", year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    }).formatToParts(now);
    const local = Object.fromEntries(parts.map(({type, value}) => [type, value]));
    const delivery = new Date(Date.UTC(+local.year, +local.month - 1, +local.day));
    if (`${local.hour}:${local.minute}` >= publicationTime) delivery.setUTCDate(delivery.getUTCDate() + 1);
    return delivery.toISOString().slice(0, 10);
  }
  function coversDeliveryDay(quarters, day) {
    if (!Array.isArray(quarters) || ![92, 96, 100].includes(quarters.length)) return false;
    const quarterMs = 15 * 60 * 1000;
    const start = Date.parse(quarters[0]?.utc);
    if (!Number.isFinite(start) || start % quarterMs !== 0) return false;
    if (!quarters.every((q, i) => typeof q?.utc === "string"
        && /(?:Z|[+-]\d{2}:\d{2})$/.test(q.utc)
        && Date.parse(q.utc) === start + i * quarterMs)) return false;
    const dates = new Intl.DateTimeFormat("en", {
      timeZone: "Europe/Berlin", year: "numeric", month: "2-digit", day: "2-digit",
    });
    function localDay(timestamp) {
      const parts = Object.fromEntries(dates.formatToParts(timestamp).map(({type, value}) => [type, value]));
      return `${parts.year}-${parts.month}-${parts.day}`;
    }
    const end = start + quarters.length * quarterMs;
    return localDay(start) === day && localDay(start - quarterMs) !== day
      && localDay(end - quarterMs) === day && localDay(end) !== day;
  }
  function readIssuedDay(day, requestedDate) {
    if (!day?.points && Array.isArray(day?.quarters)) day = {...day, points: day.quarters.map(quarter => ({
      utc: quarter.delivery_utc, actual: null, q: {prices: quarter.prices, reference: quarter.reference},
    }))};
    if (requestedDate) validateIssue(day, requestedDate);
    if (!day?.points) return day;
    const clock = new Intl.DateTimeFormat("en-GB", {
      timeZone: "Europe/Berlin", hour: "2-digit", minute: "2-digit", timeZoneName: "short",
    });
    return {...day, points: day.points.map(point => ({...point, clock: clock.format(new Date(point.utc))}))};
  }
  function validateIssue(edition, day) {
    const quantiles = [0.025, 0.25, 0.5, 0.75, 0.975];
    if (edition?.date !== day || !Array.isArray(edition.quantiles)
        || edition.quantiles.length !== quantiles.length || !quantiles.every((q, i) => q === edition.quantiles[i])
        || !coversDeliveryDay(edition.points, day)
        || ![edition.issued, edition.observed, edition.deadline].every(value => Number.isFinite(Date.parse(value)))
        || typeof edition.fit !== "string" || !/^[a-f0-9]{64}$/.test(edition.edition_sha256)
        || !edition.points.every(p => p.q && Object.keys(p.q).length === 2
          && (p.actual === null || Number.isFinite(p.actual)) && [p.q?.prices, p.q?.reference].every(values => Array.isArray(values) && values.length === quantiles.length
            && values.every((value, i) => Number.isFinite(value) && (i === 0 || value >= values[i - 1]))))) {
      throw Error("The published edition is incomplete or invalid.");
    }
  }
  function scaleFor(days) {
    let minimum = Infinity, maximum = -Infinity;
    for (const day of days) {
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
    return { low: minimum - padding, high: maximum + padding };
  }

  function dailyPrices(container, prefix, note) {
    const content = document.getElementById("daily-prices-template").content.cloneNode(true);
    for (const element of content.querySelectorAll("[id]")) element.id = prefix + element.id;
    container.replaceChildren(content);
    const $ = id => document.getElementById(prefix + id);
    $("scale-note").textContent = note;
    let quarterIndex = 0;
    function render(day, method, priceScale) {
      const root = $("chart");
      root.replaceChildren();
      root.setAttribute("aria-labelledby", prefix + "chart-title " + prefix + "chart-desc");
      quarterIndex = Math.min(quarterIndex, day.points.length - 1);
      svg(
        "title",
        { id: prefix + "chart-title" },
        root,
        `${names[method]} and realised prices, ${day.date}`,
      );
      svg(
        "desc",
        { id: prefix + "chart-desc" },
        root,
        "Median with central 50% and 95% bands. Hover over the chart or use the daily values table to read exact prices.",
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
        if (!connected && points[i + 1]?.actual == null)
          svg("circle", {cx: x(i), cy: y(p.actual), r: 2, fill: "var(--ink)"}, root);
        actual += `${connected ? "L" : "M"}${x(i)},${y(p.actual)} `;
        connected = true;
      });
      if (actual) svg(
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
      const cursor = svg(
        "line",
        {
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
      $("actual-legend").hidden = !actual;
      $("quarters").replaceChildren();
      for (const point of points) {
        const tr = el("tr");
        for (const value of [point.clock, fmt(point.actual), ...point.q[method].map(fmt)])
          tr.append(el("td", value));
        $("quarters").append(tr);
      }
      pointDetail();
      function pointDetail() {
        const i = quarterIndex, p = points[i], q = p.q[method];
        $("point-detail").textContent =
          `${p.clock} · Actual ${fmt(p.actual)} · Median ${fmt(q[2])} · 50% [${fmt(q[1])}, ${fmt(q[3])}] · 95% [${fmt(q[0])}, ${fmt(q[4])}] €/MWh`;
        cursor.setAttribute("x1", x(i));
        cursor.setAttribute("x2", x(i));
      }
    }
    return render;
  }

  function initializeIssues() {
    const ops = window.FORECAST?.operations;
    const berlinTime = (value) => new Intl.DateTimeFormat("en-GB", {
      timeZone: "Europe/Berlin", dateStyle: "medium", timeStyle: "long",
    }).format(new Date(value));
    if (!hasIssues) return;
    const renderPrices = dailyPrices($("issued-prices"), "issue-", "Fixed price scale across this day’s methods.");
    for (const method of ["prices", "reference"]) option($("issue-method"), method, names[method]);
    function renderIssued(day, message) {
      $("issue-prices").hidden = !day?.points;
      $("issue-summary").textContent = message ?? day?.error ?? (day
        ? `${day.date} · ${day.points.length} verified quarter-hour forecasts`
        : "No delivery dates were due in this export.");
      $("issue-times").textContent = day?.points
        ? `Issued ${berlinTime(day.issued)} · First verified read ${berlinTime(day.observed)} · Deadline ${berlinTime(day.deadline)}`
        : day?.deadline ? `Deadline ${berlinTime(day.deadline)}` : "";
      $("issue-digest").textContent = day?.edition_sha256 ?? "";
      $("issue-fit").textContent = day?.fit ?? "";
      $("issue-quarters").replaceChildren();
      if (!day?.points) return;
      const count = day.points.filter(p => p.actual != null).length;
      $("actuals-status").textContent = count
        ? `${count} of ${day.points.length} realised quarter-hour prices`
        : `No realised prices are available here for ${day.date} yet.`;
      renderPrices(day, $("issue-method").value, scaleFor([day]));
    }
    if (liveEditions) {
      $("issued-link").hidden = false;
      $("snapshot-day-label").hidden = true;
      $("live-day-label").hidden = false;
      const picker = $("live-day");
      picker.min = "2026-11-30";
      picker.disabled = true;
      const endpoint = new URL(liveEditions.content, document.baseURI);
      let activeRequest;
      let currentEdition;
      async function loadIssue() {
        activeRequest?.abort();
        activeRequest = new AbortController();
        const signal = activeRequest.signal;
        const day = picker.value;
        currentEdition = undefined;
        if (!day || !picker.validity.valid) {
          renderIssued(null, `Choose a delivery day between ${picker.min} and ${picker.max}.`);
          return;
        }
        renderIssued(null, `Loading the forecast for ${day}…`);
        try {
          const response = await fetch(new URL(`${day}.json`, endpoint), {signal, cache: "no-cache"});
          if (signal.aborted) return;
          if (response.status === 404) {
            renderIssued(null, `No verified forecast is available for ${day} (HTTP 404).`);
            return;
          }
          if (response.status === 403) {
            renderIssued(null, `Could not load the forecast for ${day} (HTTP 403). The edition may be unpublished or access may be denied.`);
            return;
          }
          if (!response.ok) throw Error(`HTTP ${response.status}`);
          const edition = readIssuedDay(await response.json(), day);
          if (signal.aborted) return;
          currentEdition = edition;
          renderIssued(edition);
        } catch (error) {
          if (!signal.aborted) renderIssued(null, `Could not load the forecast for ${day}. ${error.message}`);
          return;
        }
      }
      picker.addEventListener("change", loadIssue);
      for (const control of ["issue-method", "issue-reference"]) {
        $(control).onchange = () => { if (currentEdition) renderIssued(currentEdition); };
      }
      async function loadSchedule() {
        renderIssued(null, "Loading the forecast publication time…");
        try {
          const response = await fetch(new URL("schedule.json", endpoint), {cache: "no-cache"});
          if (!response.ok) throw Error(`HTTP ${response.status}`);
          const publicationTime = (await response.json())?.publication_time;
          if (typeof publicationTime !== "string" || !/^(?:1[1-9]|2[0-3]):[0-5][0-9]$/.test(publicationTime)) {
            throw Error("Invalid Berlin publication time.");
          }
          picker.max = latestDueDelivery(new Date(), publicationTime);
          picker.value = picker.max;
          picker.disabled = false;
          await loadIssue();
        } catch (error) {
          renderIssued(null, `Could not determine which forecast is due. ${error.message}`);
        }
      }
      loadSchedule();
    } else if (ops) {
      $("issued-link").hidden = false;
      $("issued-as-of").textContent = `AWS snapshot · ${berlinTime(ops.checked_at)}`;
      $("schedule-snapshot").hidden = false;
      $("aws-as-of").textContent = `${ops.region} · Checked ${berlinTime(ops.checked_at)}`;
      for (const item of ops.schedules) {
        $("schedules").append(el("li", `${item.name} · ${item.state.toLowerCase()} · ${item.expression} ${item.zone} · ${item.workflow} v${item.version}`));
      }
      for (const day of [...ops.days].reverse()) option($("issued-day"), day.date, day.date);
      const showSelected = () => {
        renderIssued(readIssuedDay(ops.days.find(item => item.date === $("issued-day").value)));
      };
      $("issued-day").addEventListener("change", showSelected);
      $("issue-method").addEventListener("change", showSelected);
      $("issue-reference").addEventListener("change", showSelected);
      showSelected();
    }
  }
  function showView(target) {
    for (const section of document.querySelectorAll(".view")) section.hidden = section.id !== target;
    document.querySelector("footer").hidden = target === "issued";
    for (const link of document.querySelectorAll("nav [data-view]")) {
      if (link.dataset.view === target) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
  }

  function initializeHistory(D) {
    if (D?.schema_version !== 1) throw Error("The historical evaluation data is unavailable.");
    $("status").textContent = "HISTORICAL EVALUATION";
    const historical = D.model_method == null;
    const model = D.model_method ?? "system";
    const evidenceStatus = {
      accepted_baseline: "Accepted baseline",
      invalid: "Invalid experiment",
      superseded: "Superseded experiment",
    }[D.evidence_status] ?? "Evidence status unknown";
    const methods = [model, ...Object.keys(D.report.metrics).filter((name) => name !== model)];
    const renderPrices = dailyPrices($("history-prices"), "", "Fixed price scale across all saved days and methods.");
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
    const views = ["explore", "understand", "trace", ...(hasIssues ? ["issued"] : [])];
    let index = 0,
      node = "features";
    let sortKey = null, sortDirection = 1;
    const priceScale = scaleFor(D.days);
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
      const view = location.hash.slice(1).split("?")[0] || (hasIssues ? "issued" : "explore");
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
      showView(target);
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
      const view = location.hash.slice(1).split("?")[0] || (hasIssues ? "issued" : "explore");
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
      const blockDays = D.config.bootstrap?.block_days;
      const interval = blockDays ? `Using ${blockDays}-day blocks, the` : "The";
      const uncertainty = period === "all" && c?.ci_95
        ? `The full-period WIS difference is ${fmt(c.wis_difference)} €/MWh. ${interval} paired 95% interval is ${fmt(c.ci_95[0])} to ${fmt(c.ci_95[1])}.`
        : period === "all" ? (c?.ci_unavailable_reason ?? "") : "This monthly comparison is descriptive.";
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
      $("day-title").textContent = new Intl.DateTimeFormat("en-GB", {
        dateStyle: "long",
        timeZone: "UTC",
      }).format(new Date(d.date + "T12:00:00Z"));
      renderPrices(d, method, priceScale);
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
            button.disabled = !D.pipeline[stage.id];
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
    renderPipeline();
    overview();
    route();
  }

  function reportError(error) {
    $("error").hidden = false;
    $("error").textContent = error.message;
  }

  function startHosted() {
    // The historical evaluation can be several MB. Daily forecasts have their own dated requests.
    let loadingHistory = false;
    function routeBeforeHistory() {
      const hash = location.hash.slice(1).split("?")[0];
      const target = ["explore", "understand", "trace"].includes(hash) ? hash : "issued";
      showView(target);
      $("status").textContent = target === "issued" ? "AWS ISSUANCE" : "FORECAST OBSERVATORY";
      $("error").hidden = true;
      if (target === "issued") return;
      if (window.FORECAST) {
        try {
          initializeHistory(window.FORECAST);
          window.removeEventListener("hashchange", routeBeforeHistory);
        } catch (error) {
          reportError(error);
        }
        return;
      }
      if (loadingHistory) return;
      loadingHistory = true;
      const script = document.createElement("script");
      script.src = document.getElementById("historical-payload").href;
      script.onload = () => {
        loadingHistory = false;
        if (window.FORECAST) routeBeforeHistory();
        else reportError(Error("The historical evaluation has no data."));
      };
      script.onerror = () => {
        loadingHistory = false;
        if (location.hash.split("?")[0] !== "#issued" && location.hash) {
          reportError(Error("The historical evaluation could not be loaded."));
        }
        script.remove();
      };
      document.head.append(script);
    }
    window.addEventListener("hashchange", routeBeforeHistory);
    routeBeforeHistory();
  }

  try {
    initializeIssues();
    if (liveEditions) startHosted();
    else initializeHistory(window.FORECAST);
  } catch (error) {
    reportError(error);
    console.error(error);
  }
})();
