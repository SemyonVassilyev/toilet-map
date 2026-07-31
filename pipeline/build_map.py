"""Build the walking-time field: OSM -> multi-source Dijkstra -> GeoJSON.

Run from anywhere:  uv run python pipeline/build_map.py
Outputs (site/data/):
    travel_times.geojson  4 smooth visual bands (property `m` = lower bound)
    minutes.geojson       93 hex-lattice bands, exact minutes for popups;
                          loaded lazily by the site as an invisible hit layer
    toilets.geojson       toilet points (property `fee`)

Why two field files: per-minute bands in a saturated city shatter into
thousands of shards (thin rings around every toilet) — fine for a deferred
hit-test layer, deadly for first paint. The eye only needs the 4 buckets
cut at 2/5/10 minutes, which covers both UI modes (ADR-006).
"""

import json
from pathlib import Path

import geopandas as gpd
import h3
import networkx as nx
import osmnx as ox
from pyproj import Transformer
from shapely import set_precision
from shapely.geometry import shape as shapely_shape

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
SMOOTH_R = 50  # meters; < cell size, so no green island can be swallowed
SIMPLIFY_M = 8  # vertex thinning after smoothing, meters
SNAP_M = 1.0  # precision grid: collapses near-coincident boundaries
COORD_DECIMALS = 5  # ~1 m precision; more is noise that bloats the file
EXCLUDED_ACCESS = {"private", "no", "customers"}  # v1: public toilets only

# Visual buckets: cut at 2, 5 and 10 minutes — serves both UI modes.
# `m` ships the bucket's lower bound so existing paint expressions work.
BUCKETS = [(0, 1), (2, 4), (5, 9), (10, None)]

REPO_ROOT = Path(__file__).resolve().parents[1]
FIELD_PATH = REPO_ROOT / "site" / "data" / "travel_times.geojson"
MINUTES_PATH = REPO_ROOT / "site" / "data" / "minutes.geojson"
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
    print(f"Nodes reached: {len(minutes):,} / {len(G.nodes):,}")
    return minutes


def cells_by_minute(G, node_minutes, boundary_geom):
    """H3 cells grouped by rounded walking minutes."""
    cells = h3.h3shape_to_cells(h3.geo_to_h3shape(boundary_geom), H3_RES)
    print(f"Hex cells at res {H3_RES}: {len(cells):,}")

    to_meters = Transformer.from_crs(4326, 2154, always_xy=True)
    lats, lngs = zip(*(h3.cell_to_latlng(c) for c in cells))
    xs, ys = to_meters.transform(lngs, lats)

    # Snap each hex center to the graph; the leftover meters to the node
    # are walked too, so they are added to the node's minutes.
    nodes, dists = ox.distance.nearest_nodes(G, xs, ys, return_dist=True)

    by_minute = {}
    unreachable = 0
    for cell, node, dist in zip(cells, nodes, dists):
        node_min = node_minutes.get(node)
        if node_min is None:
            unreachable += 1
            continue
        minute = round(node_min + dist / METERS_PER_MIN)
        by_minute.setdefault(minute, []).append(cell)
    if unreachable:
        print(f"Cells with unreachable nearest node (skipped): {unreachable}")
    return by_minute


def round_coords(obj):
    if isinstance(obj, (int, float)):
        return round(obj, COORD_DECIMALS)
    return [round_coords(x) for x in obj]


def geom_feature(geom_2154, minute):
    geo = gpd.GeoSeries([geom_2154], crs=2154).to_crs(4326).iloc[0].__geo_interface__
    return {
        "type": "Feature",
        "geometry": {"type": geo["type"], "coordinates": round_coords(geo["coordinates"])},
        "properties": {"m": minute},
    }


def smooth(geom):
    """Morphological closing then opening: rounds hex stairs both ways."""
    r = SMOOTH_R
    return (
        geom.buffer(r, join_style="round")
        .buffer(-2 * r, join_style="round")
        .buffer(r, join_style="round")
        .simplify(SIMPLIFY_M)
    )


def only_polygons(geom):
    """Difference can leave line/point slivers — keep polygonal parts."""
    if geom.geom_type in ("Polygon", "MultiPolygon"):
        return geom
    polys = [g for g in getattr(geom, "geoms", []) if g.geom_type in ("Polygon", "MultiPolygon")]
    return gpd.GeoSeries(polys).union_all() if polys else None


def visual_features(by_minute):
    """4 smooth bucket bands. Cumulative regions are smoothed independently,
    then each band subtracts the running union of everything below it —
    disjoint by set algebra, no gaps, no sliver overlaps (ADR-006)."""
    def cum_region(hi):
        cells = [c for m, cc in by_minute.items() if hi is None or m <= hi for c in cc]
        geom = shapely_shape(h3.cells_to_h3shape(cells).__geo_interface__)
        geom = gpd.GeoSeries([geom], crs=4326).to_crs(2154).iloc[0]
        return set_precision(smooth(geom), SNAP_M)

    features = []
    covered = None
    band_area = 0.0
    for lo, hi in BUCKETS:
        region = cum_region(hi)
        band = region if covered is None else region.difference(covered)
        covered = region if covered is None else covered.union(region)
        band = only_polygons(band)
        if band is None or band.is_empty:
            continue
        band_area += band.area
        features.append(geom_feature(band, lo))

    total_area = covered.area
    mismatch = abs(band_area - total_area) / total_area
    print(f"Visual bands: {len(features)}; area check mismatch {mismatch:.4%}")
    if mismatch > 0.001:
        raise SystemExit("Visual bands do not tile the region — gaps or overlaps")
    return features


def minutes_features(by_minute):
    """Exact per-minute bands merged along the H3 lattice — popup hit layer."""
    features = []
    for minute in sorted(by_minute):
        geo = h3.cells_to_h3shape(by_minute[minute]).__geo_interface__
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": geo["type"], "coordinates": round_coords(geo["coordinates"])},
                "properties": {"m": minute},
            }
        )
    print(f"Minute bands: {len(features)} (0..{max(by_minute)})")
    return features


def write_collection(path, features):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":"))
    )
    print(f"Wrote {len(features):,} features -> {path} ({path.stat().st_size / 1e6:.1f} MB)")


def main():
    toilets = download_toilets()
    G = build_graph()
    node_minutes = compute_field(G, toilets)

    boundary = ox.geocode_to_gdf(PLACES).geometry.union_all()
    by_minute = cells_by_minute(G, node_minutes, boundary)

    write_collection(FIELD_PATH, visual_features(by_minute))
    write_collection(MINUTES_PATH, minutes_features(by_minute))
    write_collection(TOILETS_PATH, toilet_features(toilets))


if __name__ == "__main__":
    main()
