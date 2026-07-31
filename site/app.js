"use strict";

// One precomputed minutes field, per-mode thresholds.
// Switching modes only swaps numbers in the paint expression — no data reload.
const MODES = {
  fine: {
    green: 5,
    yellow: 10,
    tagline: "How long until relief? Walking minutes to the nearest public toilet.",
  },
  coffee: {
    green: 2,
    yellow: 5,
    tagline: "That second espresso was a mistake. Choose your streets wisely.",
  },
};

const COLORS = {
  green: "#5aa02c",
  yellow: "#f0a12c",
  red: "#e2504a",
};

let currentMode = (location.hash.match(/mode=(\w+)/) || [])[1];
if (!MODES[currentMode]) currentMode = "fine";

const map = new maplibregl.Map({
  container: "map",
  style: "https://tiles.openfreemap.org/styles/positron",
  center: [2.3488, 48.8534],
  zoom: 10.7,
  minZoom: 9.5,
  maxZoom: 17,
  attributionControl: false,
  // North is always up: rotation adds nothing here and only disorients
  dragRotate: false,
  pitchWithRotate: false,
  touchPitch: false,
});
map.touchZoomRotate.disableRotation();
if (map.keyboard.disableRotation) map.keyboard.disableRotation();

map.addControl(new maplibregl.NavigationControl({ showCompass: false }));

// OSM attribution is legally required (ODbL). On phones it may be collapsed
// behind the (i) toggle per OSMF guidelines — top-right, clear of the panel.
const smallScreen = matchMedia("(max-width: 640px)").matches;
map.addControl(
  new maplibregl.AttributionControl({ compact: smallScreen }),
  smallScreen ? "top-right" : "bottom-right"
);
collapseAttribution();

function collapseAttribution() {
  document
    .querySelectorAll("details.maplibregl-ctrl-attrib")
    .forEach((el) => el.removeAttribute("open"));
}

// Debugging hook: lets you poke the map from the browser console
window._map = map;

map.on("load", () => {
  collapseAttribution();

  const DATA_V = "6"; // bump when the geojson artifacts change

  map.addSource("field", {
    type: "geojson",
    data: "data/travel_times.geojson?v=" + DATA_V,
    attribution: "© OpenStreetMap contributors",
    // Overzoom past z14 instead of re-cutting tiles. Do NOT touch buffer or
    // tolerance: non-default values open hairline gaps between adjacent
    // hexes and tile seams — visible as a moire "ripple" over the field.
    maxzoom: 14,
  });

  // Insert below the first label layer so street names stay readable
  const labelLayer = map.getStyle().layers.find((l) => l.type === "symbol");

  map.addLayer(
    {
      id: "field",
      type: "fill",
      source: "field",
      paint: {
        "fill-color": fieldColor(currentMode),
        "fill-opacity": 0.45,
        "fill-outline-color": "rgba(0,0,0,0)",
      },
    },
    labelLayer && labelLayer.id
  );

  map.addSource("toilets", {
    type: "geojson",
    data: "data/toilets.geojson?v=" + DATA_V,
  });

  // Points appear on zoom-in; the city-wide joke view stays clean
  map.addLayer({
    id: "toilets",
    type: "circle",
    source: "toilets",
    minzoom: 12,
    paint: {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 12, 3, 16, 7],
      "circle-color": "#2b6cb0",
      "circle-stroke-color": "#ffffff",
      "circle-stroke-width": 1.5,
    },
  });

  // One reusable popup. Click shows it, clicking the same spot (or the
  // popup itself) hides it, clicking elsewhere moves it.
  let popup = null;
  let popupAt = null;

  function hidePopup() {
    if (popup) popup.remove();
    popup = null;
    popupAt = null;
  }

  function showPopup(lngLat, html, point) {
    hidePopup();
    popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false })
      .setLngLat(lngLat)
      .setHTML(html)
      .addTo(map);
    popup.getElement().addEventListener("click", hidePopup);
    popupAt = point;
  }

  map.on("click", (e) => {
    const samePlace =
      popupAt && Math.hypot(e.point.x - popupAt.x, e.point.y - popupAt.y) < 15;
    if (samePlace) {
      hidePopup();
      return;
    }

    const toilet = map.queryRenderedFeatures(e.point, { layers: ["toilets"] })[0];
    if (toilet) {
      const fee = toilet.properties.fee;
      const label = fee === "yes" ? "Paid" : fee === "no" ? "Free" : "Fee unknown";
      showPopup(toilet.geometry.coordinates, `<b>🚽 Public toilet</b><br>${label}`, e.point);
      return;
    }
    // Exact minutes come from the lazily loaded invisible hit layer;
    // until it arrives, fall back to the visual band's range.
    const exact =
      map.getLayer("minutes") &&
      map.queryRenderedFeatures(e.point, { layers: ["minutes"] })[0];
    if (exact) {
      const r = exact.properties.m;
      showPopup(
        e.lngLat,
        `<b>${r === 0 ? "Under 1" : r} min</b> walk to the nearest toilet`,
        e.point
      );
      return;
    }
    const band = map.queryRenderedFeatures(e.point, { layers: ["field"] })[0];
    if (band) {
      const label = { 0: "Under 2", 2: "2–4", 5: "5–9", 10: "10+" }[band.properties.m];
      showPopup(e.lngLat, `<b>${label} min</b> walk to the nearest toilet`, e.point);
      return;
    }
    hidePopup();
  });
  for (const layer of ["field", "toilets"]) {
    map.on("mouseenter", layer, () => (map.getCanvas().style.cursor = "pointer"));
    map.on("mouseleave", layer, () => (map.getCanvas().style.cursor = ""));
  }

  map.once("idle", () => {
    const pill = document.getElementById("loading");
    if (pill) pill.remove();

    // Exact-minutes hit layer: heavy, invisible, so it loads AFTER the
    // first paint and never delays what the user sees.
    map.addSource("minutes", {
      type: "geojson",
      data: "data/minutes.geojson?v=" + DATA_V,
      maxzoom: 14,
    });
    map.addLayer({
      id: "minutes",
      type: "fill",
      source: "minutes",
      paint: { "fill-opacity": 0 },
    });
  });
});

function fieldColor(modeId) {
  const mode = MODES[modeId];
  // Popups show Math.round(m), so buckets must follow the ROUNDED value:
  // shifting each threshold by 0.5 makes color and displayed number agree
  // (4.6 shows "5 min" and is yellow; 4.4 shows "4 min" and is green).
  return [
    "step",
    ["get", "m"],
    COLORS.green,
    mode.green - 0.5, COLORS.yellow,
    mode.yellow - 0.5, COLORS.red,
  ];
}

function applyMode(modeId) {
  currentMode = modeId;
  const mode = MODES[modeId];

  if (map.getLayer("field")) {
    map.setPaintProperty("field", "fill-color", fieldColor(modeId));
  }

  document.getElementById("tagline").textContent = mode.tagline;
  document.getElementById("leg-green").textContent = `under ${mode.green} min`;
  document.getElementById("leg-yellow").textContent = `${mode.green}–${mode.yellow} min`;
  document.getElementById("leg-red").textContent = `${mode.yellow}+ min`;

  document.querySelectorAll(".mode").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.mode === modeId);
  });

  // Shared links keep the mode: .../#mode=beer opens in full panic
  history.replaceState(null, "", "#mode=" + modeId);
}

document.querySelectorAll(".mode").forEach((btn) => {
  btn.addEventListener("click", () => applyMode(btn.dataset.mode));
});

applyMode(currentMode);
