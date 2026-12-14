"""地块、片区与线路的双水平年标准经纬度 GeoJSON。"""
from collections import defaultdict
from math import fsum

from shapely import orient_polygons, union_all
from shapely.geometry import mapping, shape

from backend.core.schemas import HYBRID, PERSPECTIVES, EvaluationResult, PlanningRequest

HORIZONS = ("near", "far")
PERSPECTIVE_NAMES = dict(zip(PERSPECTIVES, ("全社会综合", "电网侧综合", "电网侧纯财务")))
HORIZON_NAMES = {"near": "近期（2026–2030）", "far": "远期（2030–2035）"}
HYBRID_MODE_NAMES = {"shared_110kv": "站内合建直降换流", "dedicated_110kv": "独立换流站"}


def selected_network(horizon, perspective):
    return {"unified": horizon.best_unified, "partitioned": horizon.best_partitioned}.get(
        horizon.recommended_mode[perspective], {}
    ).get(perspective)


def selected_zone(zone, perspective):
    return zone.candidates_by_perspective[perspective].get(zone.decisions[perspective].best_sequence_id)


def parcel_allocations(horizon, perspective):
    for zone_id, zone in horizon.zones.items():
        candidate = zone.candidates_by_perspective[perspective].get(HYBRID)
        split = candidate.hybrid_split if candidate else None
        selected = set(split.dc_parcel_ids) if split else set()
        for parcel in zone.zone.parcels:
            yield zone_id, parcel, parcel.id in selected
    for parcel in horizon.unassigned_parcels:
        yield None, parcel, False


def _geometry(model):
    return model.model_dump(mode="json") if model else None


def _feature(key, kind, geometry, **properties):
    return {"type": "Feature", "id": key, "geometry": geometry,
            "properties": {"feature_kind": kind, **properties}}


def _parcel_features(result, request):
    rows = defaultdict(lambda: defaultdict(list))
    original = {p.id: p.geometry for p in request.parcels} if request else {}
    for period in HORIZONS:
        for zone_id, parcel, in_core in parcel_allocations(getattr(result, period), result.perspective):
            rows[parcel.id][period].append((zone_id, parcel, in_core))
    for key in sorted(rows):
        horizons = rows[key]
        seed = next(iter(horizons.values()))[0][1]
        props = {"parcel_id": key, "land_code": seed.code, "land_name": seed.name,
                 "area_m2": fsum(p.area_m2 for _, p, _ in next(iter(horizons.values())))}
        for period, portions in horizons.items():
            total = fsum(p.total_load_mw for _, p, _ in portions)
            dc = fsum(p.dc_load_mw for _, p, _ in portions)
            sources = sorted({p.load_source for _, p, _ in portions})
            known_penetrations = {p.dc_penetration for _, p, _ in portions if p.dc_penetration is not None}
            penetration = next(iter(known_penetrations)) if len(known_penetrations) == 1 else None
            if total:
                penetration = dc / total
            props[period] = {
                "total_load_mw": total, "dc_load_mw": dc, "dc_penetration": penetration,
                "load_source": sources[0] if len(sources) == 1 else "mixed",
                "load_sources": sources, "selected_in_m1_core": any(in_core for _, _, in_core in portions),
                "m1_core_zone_ids": [z for z, _, in_core in portions if in_core],
                "allocations": [{"zone_id": z, "fraction": p.allocation_fraction} for z, p, _ in portions],
            }
        if key in original:
            geometry = original[key]
        else:
            shapes = [p.geometry for _, p, _ in next(iter(horizons.values())) if p.geometry]
            if len(shapes) > 1:
                geo = mapping(orient_polygons(union_all([shape(p.model_dump()) for p in shapes])))
                yield _feature(f"parcel:{key}", "parcel", geo, **props)
                continue
            geometry = shapes[0] if shapes else None
        yield _feature(f"parcel:{key}", "parcel", _geometry(geometry), **props)


def _zone_properties(result, zone, period):
    primary_decision = zone.decisions[result.perspective]
    primary_winner = selected_zone(zone, result.perspective)
    network = selected_network(period, result.perspective)
    ledgers = {}
    for perspective in PERSPECTIVES:
        candidate = selected_zone(zone, perspective)
        ledgers[perspective] = {
            "annual_cost_wan_yr": getattr(candidate.costs, perspective) if candidate and candidate.costs else None,
            "breakeven_dc_cost_scale": zone.breakeven_dc_cost_scale.get(perspective),
            **zone.decisions[perspective].model_dump(mode="json"),
        }
    return {
        "total_load_mw": zone.zone.peak_load_mw, "area_km2": zone.zone.area_km2,
        "load_density_mw_km2": zone.zone.load_density_mw_per_km2, "dc_penetration": zone.zone.dc_penetration,
        **primary_decision.model_dump(mode="json"),
        "breakeven_dc_cost_scale": zone.breakeven_dc_cost_scale.get(result.perspective),
        "recommended_network_sequence_id": network.zone_sequence_map.get(zone.zone.zone_id) if network else None,
        "annual_costs_wan_yr": {p: getattr(primary_winner.costs, p) if primary_winner and primary_winner.costs else None
                                for p in PERSPECTIVES},
        "by_perspective": ledgers,
    }


def _zone_features(result):
    for zid in dict.fromkeys((*result.near.zones, *result.far.zones)):
        seed = result.near.zones.get(zid) or result.far.zones[zid]
        yield _feature(f"zone:{zid}", "zone", _geometry(seed.zone.geometry), zone_id=zid, zone_name=seed.zone.zone_name,
                       **{year: _zone_properties(result, horizon.zones[zid], horizon)
                          for year in HORIZONS if zid in (horizon := getattr(result, year)).zones})


def _point_dc_features(result):
    for period in HORIZONS:
        for point in getattr(result, period).point_dc_recommendations:
            primary = point.costs_by_perspective[result.perspective]
            if not primary.recommended:
                continue
            properties = point.model_dump(mode="json", exclude={"geometry"})
            geometry = ({"type": "Point", "coordinates": list(point.center_lonlat)} if point.center_lonlat
                        else _geometry(point.geometry))
            yield _feature(
                f"point_dc:{period}:{point.zone_id}:{point.parcel_id}", "point_dc", geometry,
                horizon=period, **properties, **primary.model_dump(mode="json"),
            )


def _line(points):
    return {"type": "LineString", "coordinates": [list(point) for point in points]}


def _line_features(result):
    for year in HORIZONS:
        horizon = getattr(result, year)
        plan = selected_network(horizon, result.perspective)
        for zid, zone in horizon.zones.items():
            candidate = zone.candidates_by_perspective[result.perspective].get(HYBRID)
            if not candidate or not candidate.hybrid_split:
                continue
            split = candidate.hybrid_split
            edges = [*split.mst_edges, *([split.lead_edge] if split.lead_edge else [])]
            for index, edge in enumerate(edges, 1):
                if edge.coordinates_lonlat[0] == edge.coordinates_lonlat[1]:
                    continue
                used_length = split.l_mst_km if edge.kind == "mst" else split.l_lead_km
                source_length_m = fsum(e.distance_m for e in edges if e.kind == edge.kind)
                yield _feature(
                    f"m1:{year}:{zid}:{index}", f"m1_{edge.kind}_edge", _line(edge.coordinates_lonlat),
                    horizon=year, zone_id=zid, mode=split.mode, from_id=edge.from_id, to_id=edge.to_id,
                    selected_in_network=bool(plan and plan.zone_sequence_map.get(zid) == HYBRID),
                    edge_distance_km=edge.distance_m / 1000,
                    length_km=used_length * edge.distance_m / source_length_m if source_length_m else 0,
                    section_mm2=split.trunk.section_mm2, circuits=split.trunk.circuits,
                )
        links = {(link.from_zone_id, link.to_zone_id): link for link in plan.link_results} if plan else {}
        for link in horizon.links:
            key = (link.from_zone_id, link.to_zone_id)
            if not link.geometry:
                continue
            design = links.get(key)
            points = link.geometry.coordinates_lonlat
            geometry_role = "polygon_edge_distance"
            if points[0] == points[1]:
                boundaries = [horizon.zones[zid].zone.geometry for zid in key]
                if not all(boundaries):
                    continue
                a, b = [shape(boundary.model_dump()).representative_point().coords[0] for boundary in boundaries]
                if a == b:
                    continue
                points = (a, points[0], b)
                geometry_role = "schematic_shared_boundary"
            yield _feature(
                f"link:{year}:{key[0]}:{key[1]}", "inter_zone_link", _line(points), geometry_role=geometry_role,
                horizon=year, from_zone_id=key[0], to_zone_id=key[1], void_distance_km=link.void_distance_km,
                length_km=design.effective_length_km if design else None,
                circuits=design.circuits if design else None, voltage_kv=design.tie_voltage_kv if design else None,
            )


def export_geojson(result: EvaluationResult, request: PlanningRequest | None = None) -> dict:
    return {"type": "FeatureCollection", "project_name": result.project_name, "perspective": result.perspective,
            "features": [*_parcel_features(result, request), *_zone_features(result), *_line_features(result),
                         *_point_dc_features(result)]}
