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

let root;

window.renderForecastGraph = (element, data) => {
  root ??= createRoot(element);
  root.render(<KedroViz key={data.selected_pipeline} data={data} options={options} />);
};
