import React from "react";
import {createRoot} from "react-dom/client";
import {dependencies} from "./package.json";
import KedroViz from "@quantumblack/kedro-viz";
import "@quantumblack/kedro-viz/lib/styles/styles.min.css";

const options = {
  theme: "light",
  display: {globalNavigation: false, metadataPanel: false, exportBtn: false},
};

window.forecastVizVersion = dependencies["@quantumblack/kedro-viz"];

window.renderForecastGraph = (element, data) => {
  const root = createRoot(element);
  const render = pipeline => root.render(
    pipeline && <KedroViz data={pipeline} options={options} />
  );
  render(data);
  return render;
};
