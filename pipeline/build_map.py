"""Build the walking-time field: OSM -> multi-source Dijkstra -> hex grid GeoJSON.

Run from anywhere:  uv run python pipeline/build_map.py
Output:             site/data/travel_times.geojson  (hex field, property `m`)
                    site/data/toilets.geojson       (toilet points, property `fee`)

Every hexagon gets `m` — walking minutes to the nearest public toilet,
computed over the pedestrian street network. Mode thresholds are applied
client-side, so this file is mode-agnostic.
"""

import json
from pathlib import Path

import h3
import networkx as nx
import osmnx as ox
from pyproj import Transformer

# Greater Paris = petite couronne: Paris + the three surrounding departments
PLACES = [
    "Paris, France",
    "Hauts-de-Seine, France",
    "Seine-Saint-Denis, France",
    "Val-de-Marne, France",
]
WALK_SPEED_KMH = 4.8
METERS_PER_MIN = WALK_SPEED_KMH * 1000 / 60
H3_RES = 10  # ~130 m across a cell
COORD_DECIMALS = 5  # ~1 m precision; more is noise that bloats the file
EXCLUDED_ACCESS = {"private", "no", "customers"}  # v1: public toilets only

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_PATH = REPO_ROOT / "site" / "data" / "travel_times.geojson"
TOILETS_PATH = REPO_ROOT / "site" / "data" / "toilets.geojson"

ox.settings.use_cache = True
ox.settings.cache_folder = Path(__file__).resolve().parent / "cache"


def download_toilets():
    """Public toilet points (ways collapsed to centroids), EPSG:2154 meters."""
    raw = ox.features_from_place(PLACES, tags={"amenity": "toilets"})
    if "access" in raw.columns:
        raw = raw[~raw["access"].isin(EXCLUDED_ACCESS)]
    toilets = raw.to_crs(2154)
    toilets["geometry"] = toilets.geometry.centroid
    print(f"Toilets after access filter: {len(toilets)}")
    return toilets


def toilet_features(toilets):
    """Toilet points for the map layer, WGS84."""
    pts = toilets.to_crs(4326)
    fees = pts["fee"] if "fee" in pts.columns else None
    features = []
    for i, geom in enumerate(pts.geometry):
        fee = fees.iloc[i] if fees is not None else None
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [round(geom.x, COORD_DECIMALS), round(geom.y, COORD_DECIMALS)],
                },
                "properties": {"fee": fee if fee in ("yes", "no") else None},
            }
        )
    return features


def build_graph():
    """Pedestrian graph projected to meters, with per-edge walking minutes."""
    G = ox.graph_from_place(PLACES, network_type="walk", simplify=True)
    G = ox.project_graph(G, to_crs="EPSG:2154")
    for _, _, data in G.edges(data=True):
        data["minutes"] = data["length"] / METERS_PER_MIN
    print(f"Graph: {len(G.nodes):,} nodes, {len(G.edges):,} edges")
    return G


def compute_field(G, toilets):
    """Minutes from every graph node to its nearest toilet — one Dijkstra pass."""
    toilet_nodes = set(
        ox.distance.nearest_nodes(G, toilets.geometry.x, toilets.geometry.y)
    )
    print(f"Toilets snapped to {len(toilet_nodes)} unique graph nodes")
    minutes = nx.multi_source_dijkstra_path_length(G, toilet_nodes, weight="minutes")
    reached = len(minutes)
    print(f"Nodes reached: {reached:,} / {len(G.nodes):,}")
    return minutes


def round_coords(obj):
    if isinstance(obj, (int, float)):
        return round(obj, COORD_DECIMALS)
    return [round_coords(x) for x in obj]


def band_features(G, node_minutes, boundary_geom):
    """One MultiPolygon per rounded minute instead of 56k separate hexes.

    Adjacent same-minute cells merge exactly along the H3 lattice
    (h3.cells_to_h3shape — no float geometry, no hairline gaps), which
    shrinks the file several-fold and makes client-side tiling cheap.
    Rendering is pixel-identical: popups already show whole minutes.
    """
    cells = h3.h3shape_to_cells(h3.geo_to_h3shape(boundary_geom), H3_RES)
    print(f"Hex cells at res {H3_RES}: {len(cells):,}")

    to_meters = Transformer.from_crs(4326, 2154, always_xy=True)
    lats, lngs = zip(*(h3.cell_to_latlng(c) for c in cells))
    xs, ys = to_meters.transform(lngs, lats)

    # Snap each hex center to the graph; the leftover meters to the node
    # are walked too, so they are added to the node's minutes.
    nodes, dists = ox.distance.nearest_nodes(G, xs, ys, return_dist=True)

    bands = {}
    unreachable = 0
    for cell, node, dist in zip(cells, nodes, dists):
        node_min = node_minutes.get(node)
        if node_min is None:
            unreachable += 1
            continue
        minute = round(node_min + dist / METERS_PER_MIN)
        bands.setdefault(minute, []).append(cell)
    if unreachable:
        print(f"Cells with unreachable nearest node (skipped): {unreachable}")

    features = []
    for minute in sorted(bands):
        geom = h3.cells_to_h3shape(bands[minute]).__geo_interface__
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": geom["type"],
                    "coordinates": round_coords(geom["coordinates"]),
                },
                "properties": {"m": minute},
            }
        )
    print(f"Minute bands: {len(features)} (0..{max(bands)})")
    return features


def main():
    toilets = download_toilets()
    G = build_graph()
    node_minutes = compute_field(G, toilets)

    boundary = ox.geocode_to_gdf(PLACES).geometry.union_all()
    features = band_features(G, node_minutes, boundary)

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(
        json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":"))
    )
    print(f"Wrote {len(features):,} bands -> {OUT_PATH} ({OUT_PATH.stat().st_size / 1e6:.1f} MB)")

    points = toilet_features(toilets)
    TOILETS_PATH.write_text(
        json.dumps({"type": "FeatureCollection", "features": points}, separators=(",", ":"))
    )
    print(f"Wrote {len(points):,} toilets -> {TOILETS_PATH} ({TOILETS_PATH.stat().st_size / 1e3:.0f} KB)")


if __name__ == "__main__":
    main()
