const { chromium } = require("playwright");
const fs = require("node:fs");
const { execFileSync } = require("node:child_process");
const path = require("node:path");
const [output, ...links] = process.argv.slice(2);
if (!links.length)
  throw Error("Usage: node record.cjs OUTPUT_PREFIX MAP_URL [MAP_URL ...]");
const episodes = links.map((link) => new URL(link));
for (const url of episodes) {
  if (
    url.origin !== "https://coppersushi.121gigawatts.org" ||
    !/^\/cnec\/\d{4}-\d{2}-\d{2}$/.test(url.pathname) ||
    url.pathname !== episodes[0].pathname ||
    !/^\d+$/.test(url.searchParams.get("interval") ?? "") ||
    !url.searchParams.get("constraint") ||
    !url.searchParams.get("reference")
  )
    throw Error("Expected selected map links for one delivery day: " + url);
}
for (const ext of ["mp4", "gif"])
  if (fs.existsSync(output + "." + ext))
    throw Error("Output already exists: " + output + "." + ext);
const dir = fs.mkdtempSync(
  path.join(path.dirname(path.resolve(output)), ".critical-elements-"),
);
(async () => {
  const b = await chromium.launch({
    channel: "chrome",
    headless: false,
    args: ["--enable-unsafe-swiftshader"],
  });
  try {
    const p = await b.newPage({
      viewport: { width: 1080, height: 800 },
      deviceScaleFactor: 1.75,
    });
    await p.goto(episodes[0].origin + episodes[0].pathname + "?interval=0");
    await p.waitForLoadState("networkidle");
    await p.waitForTimeout(1200);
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
    const client = await p.context().newCDPSession(p);
    let frames = [];
    client.on("Page.screencastFrame", (f) => {
      let file = dir + "/" + frames.length + ".png";
      fs.writeFileSync(file, Buffer.from(f.data, "base64"));
      frames.push([file, f.metadata.timestamp]);
      client
        .send("Page.screencastFrameAck", { sessionId: f.sessionId })
        .catch(() => {});
    });
    await client.send("Page.startScreencast", {
      format: "png",
      everyNthFrame: 1,
    });
    let last = [510, 500];
    const click = async (x, y) => {
      for (let k = 1; k <= 12; k++) {
        await p.mouse.move(
          last[0] + ((x - last[0]) * k) / 12,
          last[1] + ((y - last[1]) * k) / 12,
        );
        await p.waitForTimeout(42);
      }
      last = [x, y];
      await p.mouse.down();
      await p.waitForTimeout(130);
      await p.mouse.up();
    };
    for (const episode of episodes) {
      const n = Number(episode.searchParams.get("interval")),
        id = episode.searchParams.get("constraint"),
        ref = episode.searchParams.get("reference");
      if (Number(await p.getByRole("slider").inputValue()) !== n) {
        const bar = p.getByRole("slider");
        const r = await bar.boundingBox();
        await click(
          r.x +
            8 +
            ((r.width - 16) * n) / Number(await bar.getAttribute("max")),
          r.y + r.height / 2,
        );
        if ((await bar.inputValue()) !== String(n))
          throw Error("wrong slider " + (await bar.inputValue()));
      }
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
          .filter((i) => i >= 0);
        let i = hits[Math.floor(hits.length / 2)];
        const pt = m.project([t.lon[i], t.lat[i]]),
          r = m.getCanvas().getBoundingClientRect();
        return [r.x + pt.x, r.y + pt.y];
      }, id);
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
        await p.waitForLoadState("networkidle");
      }
      console.log("constraint clicked", id);
      await p.waitForTimeout(800);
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
      await click(...point);
      await p.waitForURL((u) => u.searchParams.get("reference") === ref, {
        timeout: 4000,
      });
      console.log("label clicked", ref);
      await p.waitForURL(
        (u) =>
          Number(u.searchParams.get("interval")) === n &&
          u.searchParams.get("reference") === ref &&
          u.searchParams.get("constraint") === id,
        { timeout: 4000 },
      );
      console.log(n, p.url());
      await p.waitForTimeout(850);
      for (let k = 1; k <= 15; k++) {
        await p.mouse.move(
          last[0] + ((pos[0] - last[0]) * k) / 15,
          last[1] + ((pos[1] - last[1]) * k) / 15,
        );
        await p.waitForTimeout(45);
      }
      last = pos;
      await p.waitForTimeout(600);
      const tooltipMatches = await p.evaluate((constraint) => {
        const plot = document.querySelector(".js-plotly-plot");
        const visible = plot.querySelector(".hoverlayer")?.textContent.trim();
        if (!visible) return false;
        return plot._hoverdata?.some((point) => {
          const ids = String(point.customdata ?? "").split(",");
          return ids.includes(constraint);
        }) ?? false;
      }, id);
      if (!tooltipMatches)
        throw Error("Tooltip does not identify " + id + " at " + p.url());
      await p.waitForTimeout(3200);
    }
    await client.send("Page.stopScreencast");
    await client.detach();
    fs.writeFileSync(
      dir + "/frames.txt",
      frames
        .map(
          ([f, t], i) =>
            "file '" +
            path.basename(f) +
            "'\nduration " +
            (i + 1 < frames.length
              ? Math.max(0.015, frames[i + 1][1] - t)
              : 2.5),
        )
        .join("\n") +
        "\nfile '" +
        path.basename(frames.at(-1)[0]) +
        "'\n",
    );
    execFileSync("ffmpeg", [
      "-v",
      "error",
      "-n",
      "-f",
      "concat",
      "-safe",
      "0",
      "-i",
      dir + "/frames.txt",
      "-vf",
      "fps=10,pad=ceil(iw/2)*2:ceil(ih/2)*2",
      "-c:v",
      "libx264",
      "-crf",
      "13",
      "-pix_fmt",
      "yuv420p",
      "-movflags",
      "+faststart",
      path.join(dir, "report.mp4"),
    ]);
    execFileSync("ffmpeg", [
      "-v",
      "error",
      "-n",
      "-i",
      path.join(dir, "report.mp4"),
      "-filter_complex",
      "fps=5,split[a][b];[a]palettegen[p];[b][p]paletteuse=dither=none:diff_mode=rectangle",
      "-loop",
      "0",
      path.join(dir, "report.gif"),
    ]);
    fs.linkSync(path.join(dir, "report.mp4"), output + ".mp4");
    try {
      fs.linkSync(path.join(dir, "report.gif"), output + ".gif");
    } catch (error) {
      fs.unlinkSync(output + ".mp4");
      throw error;
    }
  } finally {
    await b.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
