"""Build supply areas by joining neighboring parcels through traversable gaps."""
from dataclasses import dataclass
from math import sqrt

from pydantic import TypeAdapter
from shapely import set_precision
from shapely.geometry import LineString, box
from shapely.ops import nearest_points, unary_union
from shapely.strtree import STRtree

from backend.core.schemas import DensityPreset
from backend.core.spec_loader import default_spec
from .geo_transform import feature_geometry, repaired

MAX_AREA_M2 = 4_000_000
MAX_LOAD_MW = 65
MAX_GAP_M = 75
MIN_ZONE_AREA_M2 = 80_000
MIN_ZONE_LOAD_MW = 1.0
VECTOR_PRECISION_M = .05


@dataclass
class Parcel:
    id: str | int
    code: str
    geometry: object
    properties: dict

    def load_mw(self, preset: DensityPreset) -> float:
        land = default_spec().landuses[self.code]
        return self.geometry.area * land.density[preset] / 1e6 if land.status == "active" else 0

    @property
    def barrier(self) -> bool:
        kb = default_spec()
        return (kb.landuses[self.code].is_void_barrier
                or self.code == "G1" and self.geometry.area >= kb.hybrid_rules.g1_barrier_area_m2
                or self.code == "ROAD" and not any(
                    text in self.properties.get("land_name", "") for text in ("支路", "次干", "LOCAL", "SECONDARY")
                ))


def cluster(parcels: list[Parcel], boundary=None, road_barriers=(), *, preset="v8_high_intensity",
            minimum_area=MIN_ZONE_AREA_M2, minimum_load=MIN_ZONE_LOAD_MW) -> list[dict]:
    # Water, hills, large parks and mapped arterial roads stay outside envelopes.
    obstacles = [p.geometry for p in parcels if p.barrier] + list(road_barriers)
    obstacle_tree = STRtree(obstacles)
    supply = [p for p in parcels if p.load_mw(preset) > 0 and not p.barrier]
    if not supply:
        return []
    shapes = [p.geometry for p in supply]
    tree = STRtree(shapes)
    edges = []
    for i, first in enumerate(shapes):
        x0, y0, x1, y1 = first.bounds
        search = box(x0-MAX_GAP_M, y0-MAX_GAP_M, x1+MAX_GAP_M, y1+MAX_GAP_M)
        for j in tree.query(search):
            if j <= i:
                continue
            second = shapes[j]
            gap = first.distance(second)
            if gap > MAX_GAP_M:
                continue
            p, q = nearest_points(first, second)
            corridor = LineString([p, q]).buffer(3, quad_segs=2) if gap else p.buffer(3, quad_segs=2)
            if any(obstacles[k].intersection(corridor).area > corridor.area * .05
                   for k in obstacle_tree.query(corridor, predicate="intersects")):
                continue
            if boundary is not None and not boundary.covers(corridor):
                continue
            # Close, continuous blocks join first. Broad unmapped road gaps and
            # abrupt changes in density have a higher cost before the size limit.
            density_a = supply[i].load_mw(preset) * 1e6 / first.area
            density_b = supply[j].load_mw(preset) * 1e6 / second.area
            cost = gap + 2 * abs(sqrt(density_a) - sqrt(density_b))
            if gap > 42:
                cost += 35
            edges.append((cost, i, int(j), corridor))

    groups = {i: [i] for i in range(len(supply))}
    owners = list(groups)
    areas = [p.geometry.area for p in supply]
    loads = [p.load_mw(preset) for p in supply]
    corridors: dict[int, list] = {i: [] for i in groups}
    for _, i, j, link in sorted(edges, key=lambda edge: edge[:3]):
        a, b = owners[i], owners[j]
        if a == b or areas[a] + areas[b] > MAX_AREA_M2 or loads[a] + loads[b] > MAX_LOAD_MW:
            continue
        if len(groups[b]) > len(groups[a]):
            a, b = b, a
        for member in groups[b]:
            owners[member] = a
        groups[a].extend(groups.pop(b))
        corridors[a].extend(corridors.pop(b))
        corridors[a].append(link)
        areas[a] += areas[b]
        loads[a] += loads[b]

    zones = []
    used = []
    major = {root for root in groups if areas[root] >= minimum_area or loads[root] >= minimum_load}
    for root, members in sorted(groups.items(), key=lambda pair: min(pair[1])):
        if major and root not in major:
            continue
        core = unary_union([shapes[i] for i in members])
        footprint = unary_union([core, *corridors[root]]).buffer(9, quad_segs=2).buffer(-9, quad_segs=2)
        if boundary is not None:
            footprint = footprint.intersection(boundary).union(core)
        other = [shapes[i] for i in tree.query(footprint) if owners[i] != root]
        cuts = [obstacles[k] for k in obstacle_tree.query(footprint, predicate="intersects")]
        cuts.extend(g for g in used if g.intersects(footprint))
        envelope = repaired(footprint.difference(unary_union([*cuts, *other])).union(core))
        if envelope.is_empty:
            continue
        zone_id = f"zone-{len(zones) + 1}"
        for i in members:
            supply[i].properties["zone_id"] = zone_id
        zones.append({"id": zone_id, "name": f"供电片区 {len(zones) + 1}", "geometry": envelope,
                      "parcel_count": len(members), "estimated_load_mw": round(loads[root], 3)})
        used.append(envelope)
    return zones


def _feature(key, geometry, props):
    return {"type": "Feature", "id": key, "geometry": feature_geometry(geometry), "properties": props}


def plan_package(parcels, frame, config, boundary=None, roads=(), *, minimum_area=MIN_ZONE_AREA_M2,
                 minimum_load=MIN_ZONE_LOAD_MW):
    from .platform_adapter import platform_preview

    if not parcels:
        raise ValueError("未提取到有效地块，请核对图例、图层或手工颜色规则")
    kb = default_spec()
    preset = TypeAdapter(DensityPreset).validate_python(config.get("density_preset", "v8_high_intensity"))
    # Snap vectorized subpixel vertices before reprojecting them to a new local frame.
    for parcel in parcels:
        parcel.geometry = set_precision(parcel.geometry, VECTOR_PRECISION_M)
    parcels = [p for p in parcels if not p.geometry.is_empty]
    if not parcels:
        raise ValueError("地块尺寸小于可用图纸精度")
    zones = cluster(parcels, boundary, roads, preset=preset, minimum_area=minimum_area, minimum_load=minimum_load)
    parcel_rows = [
        _feature(p.id, frame.to_geo(p.geometry), {
            "land_code": p.code, "land_name": kb.landuses[p.code].name, **p.properties,
        }) for p in parcels
    ]
    grid_rows = [
        _feature(z["id"], frame.to_geo(set_precision(z["geometry"], VECTOR_PRECISION_M)), {
            "zone_id": z["id"], "zone_name": z["name"],
        }) for z in zones
    ]
    result = platform_preview({
        "crs": "EPSG:4490", "config": config,
        "parcels": {"type": "FeatureCollection", "features": parcel_rows},
        "grids": {"type": "FeatureCollection", "features": grid_rows},
    })
    result["stats"]["supply_area_km2"] = sum(p.geometry.area for p in parcels if p.load_mw(preset) > 0) / 1e6
    return result
