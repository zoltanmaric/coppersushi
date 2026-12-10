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
  createRoot(element).render(<KedroViz data={data} options={options} />);
};
