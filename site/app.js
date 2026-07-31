"use strict";

// Iteration 3: single mode. Mode switcher arrives in iteration 4 —
// it will only swap these two numbers, the data never changes.
const THRESHOLDS = { green: 5, yellow: 10 };

const COLORS = {
  green: "#5aa02c",
  yellow: "#f0a12c",
  red: "#e2504a",
};

const map = new maplibregl.Map({
  container: "map",
  style: "https://tiles.openfreemap.org/styles/positron",
  center: [2.3488, 48.8534],
  zoom: 11.6,
  minZoom: 10,
  maxZoom: 17,
});

map.addControl(new maplibregl.NavigationControl({ showCompass: false }));

map.on("load", () => {
  map.addSource("field", {
    type: "geojson",
    data: "data/travel_times.geojson",
    attribution: "© OpenStreetMap contributors",
  });

  // Insert below the first label layer so street names stay readable
  const labelLayer = map.getStyle().layers.find((l) => l.type === "symbol");

  map.addLayer(
    {
      id: "field",
      type: "fill",
      source: "field",
      paint: {
        "fill-color": fieldColor(),
        "fill-opacity": 0.45,
        "fill-outline-color": "rgba(0,0,0,0)",
      },
    },
    labelLayer && labelLayer.id
  );

  map.on("click", "field", (e) => {
    const m = e.features[0].properties.m;
    new maplibregl.Popup({ closeButton: false })
      .setLngLat(e.lngLat)
      .setHTML(`<b>${m} min</b> walk to the nearest toilet`)
      .addTo(map);
  });
  map.on("mouseenter", "field", () => (map.getCanvas().style.cursor = "pointer"));
  map.on("mouseleave", "field", () => (map.getCanvas().style.cursor = ""));
});

function fieldColor() {
  return [
    "step",
    ["get", "m"],
    COLORS.green,
    THRESHOLDS.green, COLORS.yellow,
    THRESHOLDS.yellow, COLORS.red,
  ];
}
