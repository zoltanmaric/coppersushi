(() => {
  const base = document.currentScript.src;
  const container = document.querySelector("#current-graph");
  const observer = new IntersectionObserver(entries => {
    if (!entries.some(entry => entry.isIntersecting)) return;
    observer.disconnect();
    initialize();
  });
  observer.observe(container);

  const selector = document.querySelector("#current-pipeline");
  const status = document.querySelector("#graph-status");
  async function load(url) {
    const response = await fetch(url, {cache: "no-cache"});
    if (!response.ok) throw new Error(`Graph request returned HTTP ${response.status}.`);
    const graph = await response.json();
    if (!/^[a-f0-9]{40}$/.test(graph?.code_revision)) throw new Error("Missing Git revision.");
    if (graph.viz_version !== window.forecastVizVersion) throw new Error("The graph needs a different Kedro-Viz version.");
    const entries = Object.entries(graph.pipelines ?? {});
    if (!entries.length || Array.isArray(graph.pipelines)) throw new Error("Invalid pipeline registry.");
    for (const [name, pipeline] of entries) {
      if (pipeline?.selected_pipeline !== name ||
          !["nodes", "edges", "layers", "tags", "pipelines"].every(key => Array.isArray(pipeline[key])) ||
          !pipeline.modular_pipelines || typeof pipeline.modular_pipelines !== "object" ||
          Array.isArray(pipeline.modular_pipelines) ||
          !pipeline.nodes.every(node => typeof node?.id === "string" && typeof node.name === "string") ||
          !pipeline.edges.every(edge => typeof edge?.source === "string" && typeof edge.target === "string")) {
        throw new Error(`Invalid topology for ${name}.`);
      }
    }
    return graph;
  }

  async function initialize() {
    try {
      const css = document.createElement("link");
      css.rel = "stylesheet";
      css.href = new URL("viewer.css", base);
      const script = document.createElement("script");
      script.src = new URL("viewer.js", base);
      await Promise.all([css, script].map(asset => new Promise((resolve, reject) => {
        asset.onload = resolve;
        asset.onerror = () => reject(Error("Unable to load the graph viewer."));
        document.head.append(asset);
      })));
      let graph;
      let remoteFailure;
      const hosted = location.hostname === "coppersushi.121gigawatts.org";
      if (hosted) {
        try {
          graph = await load("https://raw.githubusercontent.com/zoltanmaric/coppersushi/forecast-observatory-graphs/current.json");
        } catch (error) {
          remoteFailure = error.message;
        }
      }
      if (!graph) {
        try {
          graph = await load(new URL("current.json", base));
        } catch (error) {
          if (remoteFailure) throw new Error(`Main graph: ${remoteFailure} Bundled graph: ${error.message}`);
          throw error;
        }
      }
      const {code_revision, pipelines} = graph;
      const names = Object.keys(pipelines);
      const revision = document.querySelector("#graph-revision");
      revision.textContent = `Published graph · Git ${code_revision.slice(0, 8)} ↗`;
      revision.href = `https://github.com/zoltanmaric/coppersushi/commit/${code_revision}`;
      for (const name of names) selector.add(new Option(name.replaceAll("_", " "), name));
      // Viz cannot measure a graph under display:none. Keep the selection across views.
      const trace = container.closest(".view");
      const selectedGraph = () => trace.hidden ? null : pipelines[selector.value];
      const render = window.renderForecastGraph(container, selectedGraph());
      const update = () => render(selectedGraph());
      selector.addEventListener("change", update);
      new MutationObserver(update).observe(trace, {attributeFilter: ["hidden"]});
      selector.disabled = false;
      status.hidden = !remoteFailure;
      if (remoteFailure) status.textContent = `Showing the site build. Main graph: ${remoteFailure}`;
      if (hosted && !remoteFailure) {
        // Compare with main so a missed or delayed publication is visible to the reader.
        try {
          const response = await fetch("https://api.github.com/repos/zoltanmaric/coppersushi/commits/main",
            {headers: {Accept: "application/vnd.github.sha"}, cache: "no-cache"});
          if (!response.ok) throw new Error("Revision check unavailable");
          const head = (await response.text()).trim();
          if (!/^[a-f0-9]{40}$/.test(head)) throw new Error("Unknown revision");
          if (head !== code_revision) {
            status.hidden = false;
            status.textContent = `Main is at ${head.slice(0, 8)}. The published graph is from an earlier revision.`;
          }
        } catch {
          status.hidden = false;
          status.textContent = "The latest main revision could not be checked.";
        }
      }
    } catch (error) {
      status.textContent = `Unable to load the forecast pipelines. ${error.message}`;
    }
  }
})();
