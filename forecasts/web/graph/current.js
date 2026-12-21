(() => {
  const base = document.currentScript.src;
  const container = document.querySelector("#current-graph");
  const guide = document.querySelector("#pipeline-guide");
  const status = document.querySelector("#graph-status");
  async function load(url) {
    const response = await fetch(url, {cache: "no-cache"});
    if (!response.ok) throw new Error(`Graph request returned HTTP ${response.status}.`);
    const graph = await response.json();
    if (!/^[a-f0-9]{40}$/.test(graph?.code_revision)) throw new Error("Missing Git revision.");
    return {code_revision: graph.code_revision, pipelines: KedroEmbed.readPipelines(graph)};
  }

  if (!window.KedroEmbed) {
    status.textContent = "Unable to load the graph viewer.";
    return;
  }
  const viewer = KedroEmbed.mount(container, {
    panel: container.closest(".view"),
    options: {
      display: {globalNavigation: false, metadataPanel: false, exportBtn: false},
    },
    load: initialize,
    onError(error) {
      status.hidden = false;
      status.textContent = `Unable to load the forecast pipelines. ${error.message}`;
    },
  });

  async function initialize() {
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
    // The published registry can change before the page is rebuilt.
    const remaining = new Set(names);
    for (const row of [...guide.children]) {
      const keys = [...row.querySelectorAll("button")].map(button => button.value);
      if (keys.every(key => remaining.has(key))) keys.forEach(key => remaining.delete(key));
      else row.remove();
    }
    for (const name of remaining) {
      const button = document.createElement("button");
      button.value = name;
      button.textContent = name.replaceAll("_", " ");
      guide.append(button);
    }
    const buttons = guide.querySelectorAll("button");
    function highlight(name) {
      for (const button of buttons) button.setAttribute("aria-pressed", String(button.value === name));
    }
    highlight(names[0]);
    for (const button of buttons) {
      button.addEventListener("click", () => {
        highlight(button.value);
        viewer.select(pipelines[button.value]);
      });
    }
    guide.hidden = false;
    status.hidden = !remoteFailure;
    if (remoteFailure) status.textContent = `Showing the site build. Main graph: ${remoteFailure}`;
    if (hosted && !remoteFailure) {
      checkRevision(code_revision);
    }
    return pipelines[names[0]];
  }

  async function checkRevision(code_revision) {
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
})();
