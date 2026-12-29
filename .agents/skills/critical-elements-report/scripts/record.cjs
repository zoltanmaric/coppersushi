const { chromium } = require("playwright");
const fs = require("node:fs");
const { execFileSync } = require("node:child_process");
const path = require("node:path");
const [output, ...links] = process.argv.slice(2);
const { plan, waitForMap } = require("./episodes.cjs");
const episodes = plan(links);
const gif = output + ".gif";
if (fs.existsSync(gif)) throw Error("Output already exists: " + gif);
const dir = fs.mkdtempSync(
  path.join(path.dirname(path.resolve(output)), ".critical-elements-"),
);
(async () => {
  const b = await chromium.launch({
    channel: "chrome",
    headless: true,
    args: ["--enable-unsafe-swiftshader"],
  });
  try {
    const p = await b.newPage({
      viewport: { width: 1080, height: 800 },
      deviceScaleFactor: 1.75,
    });
    await p.goto(episodes[0].overview.href);
    await waitForMap(p, episodes[0].n);
    const installCursor = () => {
      let c = document.createElement("div");
      c.style =
        "position:fixed;top:0;left:0;z-index:2147483647;pointer-events:none;transform:translate(510px,500px)";
      c.innerHTML =
        '<svg width="32" height="38" viewBox="0 0 32 38"><path fill="white" stroke="#151515" stroke-width="2" d="M2 2 L4 29 L11 22 L17 35 L22 32 L16 20 L28 19 Z"/></svg>';
      (document.body ?? document.documentElement).append(c);
      document.addEventListener(
        "pointermove",
        (e) =>
          (c.style.transform =
            "translate(" + e.clientX + "px," + e.clientY + "px)"),
        true,
      );
      document.addEventListener(
        "pointerdown",
        () =>
          c.animate(
            [
              { filter: "drop-shadow(0 0 8px #ffae00)", opacity: 0.55 },
              { opacity: 1 },
            ],
            500,
          ),
        true,
      );
    };
    await p.addInitScript(installCursor);
    await p.evaluate(installCursor);
    const args = [];
    async function shot(delay) {
      const file = path.join(dir, args.length + ".png");
      await waitForMap(p, new URL(p.url()).searchParams.get("interval"));
      await p.screenshot({ path: file });
      args.push("-delay", String(delay), file);
    }
    if (episodes[0].id) await shot(70);
    let last = [510, 500];
    const click = async (x, y) => {
      for (let k = 1; k <= 12; k++) {
        await p.mouse.move(
          last[0] + ((x - last[0]) * k) / 12,
          last[1] + ((y - last[1]) * k) / 12,
        );
        if (k === 6) await shot(14);
      }
      last = [x, y];
      await p.mouse.down();
      await p.waitForTimeout(130);
      await p.mouse.up();
      await p.waitForTimeout(350);
      await shot(19);
    };
    async function clearHover() {
      last = [900, 590];
      await p.mouse.move(...last, { steps: 8 });
      await p.waitForFunction(
        () => !document.querySelector(".hoverlayer")?.textContent.trim(),
        null,
        { timeout: 3000 },
      );
    }
    async function selectConstraint(id) {
      await p.waitForFunction(
        (id) =>
          document
            .querySelector(".js-plotly-plot")
            ?.data?.some((t) =>
              t.customdata?.some((d) => String(d[0]).split(",").includes(id)),
            ),
        id,
        { timeout: 5000 },
      );
      const pos = await p.evaluate((id) => {
        const g = document.querySelector(".js-plotly-plot"),
          m = g._fullLayout.mapbox._subplot.map;
        let t =
          g.data.find(
            (t) =>
              t.name?.includes("binding") &&
              t.customdata?.some((d) => String(d[0]).split(",").includes(id)),
          ) ||
          g.data.find((t) =>
            t.customdata?.some((d) => String(d[0]).split(",").includes(id)),
          );
        let hits = t.customdata
          .map((d, i) => (String(d[0]).split(",").includes(id) ? i : -1))
          .filter((i) => i >= 0 && t.lon[i] != null && t.lat[i] != null);
        let i = hits[Math.floor(hits.length / 2)];
        const pt = m.project([t.lon[i], t.lat[i]]),
          r = m.getCanvas().getBoundingClientRect();
        return [r.x + pt.x, r.y + pt.y];
      }, id);
      if (new URL(p.url()).searchParams.get("constraint") !== id)
        await click(...pos);
      try {
        await p.waitForURL((u) => u.searchParams.get("constraint") === id, {
          timeout: 1500,
        });
      } catch (error) {
        // A shared marker resolves to its first binding asset. Open the published
        // selection explicitly, keeping the country click as the next step.
        const exact = new URL(p.url());
        exact.searchParams.set("constraint", id);
        await p.goto(exact.href);
        await waitForMap(p, new URL(p.url()).searchParams.get("interval"));
      }
      console.log("constraint selected", id);
      await p.waitForTimeout(800);
      return pos;
    }
    for (const { n, id, ref, overview, hold } of episodes) {
      if (!id && new URL(p.url()).searchParams.has("constraint")) {
        // A selected asset can persist across quarters, even after it stops binding.
        overview.searchParams.set(
          "reference",
          new URL(p.url()).searchParams.get("reference") || ref,
        );
        await p.goto(overview.href);
        await waitForMap(p, new URL(p.url()).searchParams.get("interval"));
      }
      if (Number(await p.getByRole("slider").inputValue()) !== n) {
        await clearHover();
        const bar = p.getByRole("slider");
        const step = n - Number(await bar.inputValue());
        if (Math.abs(step) === 1) {
          await bar.focus();
          await p.keyboard.press(step > 0 ? "ArrowRight" : "ArrowLeft");
        } else {
          const r = await bar.boundingBox();
          await click(
            r.x +
              8 +
              ((r.width - 16) * n) / Number(await bar.getAttribute("max")),
            r.y + r.height / 2,
          );
          await bar.focus();
          const correction = n - Number(await bar.inputValue());
          if (Math.abs(correction) === 1)
            await p.keyboard.press(correction > 0 ? "ArrowRight" : "ArrowLeft");
        }
        await bar.blur();
        await p.waitForTimeout(600);
        await p.waitForFunction(
          (n) =>
            document.querySelector('input[type="range"]').value === String(n),
          n,
          { timeout: 3000 },
        );
        if ((await bar.inputValue()) !== String(n))
          throw Error("wrong slider " + (await bar.inputValue()));
      }
      await waitForMap(p, n);
      const pos = id ? await selectConstraint(id) : null;
      await p.waitForFunction(
        (ref) => {
          const map =
            document.querySelector(".js-plotly-plot")?._fullLayout?.mapbox
              ?._subplot?.map;
          const layer = "country-price-labels";
          return (
            map?.getLayer(layer) &&
            map
              .queryRenderedFeatures({ layers: [layer] })
              .some((f) => f.properties.zone === ref)
          );
        },
        ref,
        { timeout: 10000 },
      );
      const point = await p.evaluate((ref) => {
        const m =
          document.querySelector(".js-plotly-plot")._fullLayout.mapbox._subplot
            .map;
        const f = m
          .queryRenderedFeatures({ layers: ["country-price-labels"] })
          .find((f) => f.properties.zone === ref);
        const q = m.project(f.geometry.coordinates),
          r = m.getCanvasContainer().getBoundingClientRect();
        return [r.x + q.x, r.y + q.y - 5];
      }, ref);
      if (new URL(p.url()).searchParams.get("reference") !== ref)
        await click(...point);
      await p.waitForURL((u) => u.searchParams.get("reference") === ref, {
        timeout: 4000,
      });
      console.log("reference selected", ref);
      await p.waitForURL(
        (u) =>
          Number(u.searchParams.get("interval")) === n &&
          u.searchParams.get("reference") === ref &&
          u.searchParams.get("constraint") === id,
        { timeout: 4000 },
      );
      console.log(n, p.url());
      if (id) await p.waitForTimeout(850);
      await clearHover();
      await p.waitForTimeout(350);
      await shot(hold);
      if (!pos) continue;
      for (let k = 1; k <= 15; k++) {
        await p.mouse.move(
          last[0] + ((pos[0] - last[0]) * k) / 15,
          last[1] + ((pos[1] - last[1]) * k) / 15,
        );
      }
      last = pos;
      await p.waitForTimeout(600);
      const tooltipMatches = await p.evaluate((constraint) => {
        const plot = document.querySelector(".js-plotly-plot");
        const visible = plot.querySelector(".hoverlayer")?.textContent.trim();
        if (!visible) return false;
        return (
          plot._hoverdata?.some((point) => {
            const ids = String(point.customdata ?? "").split(",");
            return ids.includes(constraint);
          }) ?? false
        );
      }, id);
      if (!tooltipMatches)
        throw Error("Tooltip does not identify " + id + " at " + p.url());
      console.log(await p.locator(".hoverlayer").textContent());
      await shot(110);
    }
    const staged = path.join(dir, "report.gif");
    execFileSync("magick", [
      ...args,
      "+dither",
      "-colors",
      "256",
      "-layers",
      "Optimize",
      "-loop",
      "0",
      staged,
    ]);
    fs.linkSync(staged, gif);
  } finally {
    await b.close();
    if (fs.existsSync(gif)) fs.rmSync(dir, { recursive: true, force: true });
    else console.log(dir);
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
