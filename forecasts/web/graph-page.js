(() => {
  const page = window.FORECAST_GRAPH;
  const name = new URLSearchParams(location.search).get("pipeline") ?? "backtest";
  const link = [...document.querySelectorAll("nav a")].find(a => a.search === "?pipeline=" + name);
  const status = document.getElementById("graph-status");
  const title = link ? link.textContent + " pipeline" : "Unknown pipeline";
  document.title = title + " · Forecast Observatory";
  document.getElementById("heading").textContent = title;
  if (!page) {
    status.textContent = "The graph data is missing. Copy the complete saved-run export and reopen this page.";
    return;
  }
  document.getElementById("identity").textContent = "Run " + page.run_id + " · Revision " + page.code_revision;
  if (!link) {
    status.textContent = "Unknown pipeline “" + name + "”. Choose Backtest, Training or Inference.";
    return;
  }
  link.setAttribute("aria-current", "page");
  if (page.reason) {
    status.textContent = page.reason;
    return;
  }
  const graph = page.pipelines?.[name];
  if (!graph || graph.selected_pipeline !== name) {
    status.textContent = "The export lacks the named graph. Re-export this run from its verified source.";
    return;
  }
  status.textContent = "Declared calculation · Kedro-Viz " + page.viz_version;
  const script = document.createElement("script");
  script.src = "graph/embed.js";
  const fail = () => { status.textContent = "Unable to load the graph viewer. Copy the complete saved-run export."; };
  script.onerror = fail;
  const container = document.getElementById("graph");
  script.onload = () => KedroEmbed.mount(container, {
    options: {
      theme: getComputedStyle(container).colorScheme === "dark" ? "dark" : "light",
      display: {globalNavigation: false, metadataPanel: false, exportBtn: false},
    },
    load: () => graph,
    onError: fail,
  });
  document.head.append(script);
})();
