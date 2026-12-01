const settings = document.currentScript.dataset;
const links = document.createElement("span");
links.className = "forecast-settings";
const filename = document.createElement("span");
filename.textContent = settings.relative;
filename.title = settings.path;
links.append(filename);

for (const [label, url] of [["PyCharm", settings.ide], ["GitHub", settings.github]]) {
  const link = document.createElement("a");
  link.textContent = label;
  link.href = url;
  if (label === "GitHub") {
    link.target = "_blank";
    link.rel = "noopener";
  }
  links.append(link);
}
const copy = document.createElement("button");
copy.textContent = "Copy path";
copy.title = settings.path;
copy.onclick = async () => {
  try {
    await navigator.clipboard.writeText(settings.path);
    copy.textContent = "Copied";
    setTimeout(() => { copy.textContent = "Copy path"; }, 1500);
  } catch {
    window.prompt("Copy the absolute path", settings.path);
  }
};
links.append(copy);

let portTypes = {};
fetch("/forecast-port-types").then(response => response.json()).then(contracts => {
  portTypes = contracts;
  updatePanel();
});

function updatePanel() {
  const properties = document.querySelector(".pipeline-metadata--visible .pipeline-metadata__properties");
  const row = properties?.querySelector('[data-label="File Path:"]');
  const raw = row?.querySelector(".pipeline-metadata__value");
  // Viz strips the leading slash and leaves parent-directory segments in its title.
  const path = raw?.title && new URL("/" + raw.title, location.origin).pathname;
  if (path === encodeURI(settings.path)) {
    if (links.parentElement !== row) row.append(links);
  } else {
    links.remove();
  }
  if (properties) {
    const selected = new URLSearchParams(location.search).get("sid");
    for (const label of ["Inputs:", "Outputs:"]) {
      const types = portTypes[selected]?.[label] ?? [];
      const values = properties.querySelectorAll(`[data-label="${label}"] .pipeline-metadata__value`);
      for (const [index, value] of values.entries()) {
        if (types[index]) value.dataset.portType = types[index];
        else delete value.dataset.portType;
      }
    }
    const rows = properties.querySelector('[data-test="metadata-stats-value-rows"]');
    properties.toggleAttribute("data-no-table-stats", !rows || rows.textContent === "N/A");
  }
}
new MutationObserver(updatePanel).observe(document.getElementById("root"), {
  childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["title", "class"],
});
updatePanel();
