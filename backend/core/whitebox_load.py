"""地块五分项、按相交面积分摊、区内供冷转移与负荷汇总。"""

from collections import defaultdict
from math import fsum, isclose

from shapely import union_all
from shapely.geometry import MultiPolygon, Polygon

from .projection import LocalProjection, projection_for
from .schemas import (
    GridInput, Horizon, KnowledgeBase, LOAD_ITEMS, ParcelInput, ParcelResult, PartResult,
    PlanningRequest, SubZoneInput,
)
from .spec_loader import default_spec, normalize_code

RELIABILITY_RANK = {"normal": 0, "high": 1, "precision": 2}


def _source(parcel, area, density):
    for value, source, multiplier in (
        (parcel.custom_total_load_kw, "manual", .001),
        (parcel.total_load_kw, "platform_load", .001),
        (parcel.load_density_mw_km2, "platform_density", area / 1e6),
        (parcel.load_density_kw_m2, "platform_density", area / 1000),
        (parcel.load_density_w_m2, "platform_density", area / 1e6),
    ):
        if value is not None:
            return source, value * multiplier
    return "catalog_density", density * area / 1e6


def _apportion_penetration(parts, final, model, limits):
    """保持地块渗透率守恒，同时所有分项的直流功率均不超过各自负荷。"""
    provisional = [min(limit, part.model_penetration * final / model if model else final)
                   for part, limit in zip(parts, limits)]
    allocated = fsum(part.effective_share * eta for part, eta in zip(parts, provisional))
    maximum = fsum(part.effective_share * limit for part, limit in zip(parts, limits))
    if final <= allocated or maximum <= allocated:
        return provisional
    # Redistribute any clipped increment over the remaining capacity.
    fraction = min(1, (final - allocated) / (maximum - allocated))
    return [eta + (limit - eta) * fraction for eta, limit in zip(provisional, limits)]


def calculate_parcel(
    parcel: ParcelInput, request: PlanningRequest, horizon: Horizon,
    kb: KnowledgeBase | None = None, projection: LocalProjection | None = None,
    *, area_override: float | None = None, cooling: bool | None = None,
) -> ParcelResult:
    kb = kb or default_spec()
    code = normalize_code(parcel.land_code, parcel.land_name, kb)
    entry = kb.landuses.get(code)
    area = area_override if area_override is not None else parcel.area_m2
    if area is None:
        if parcel.geometry is None:
            area = 0.0
        else:
            area = (projection or projection_for([parcel.geometry])).project(parcel.geometry).area
    if parcel.mix_components:
        shares = defaultdict(float)
        for component in parcel.mix_components:
            shares[normalize_code(component.code, kb=kb)] += component.share
        if any(part not in kb.landuses or not kb.landuses[part].prototype for part in shares):
            raise ValueError(f"地块 {parcel.id} 的自定义混合用地须引用已知单一用地")
    elif entry and entry.parts:
        shares = entry.parts
    elif not entry and "+" in code:
        shares = dict.fromkeys(code.split("+"), 1.0)
    else:
        shares = {code: 1.0}
    use_cooling = request.district_cooling if cooling is None else cooling
    if any(kb.landuses[part].parts for part in shares if part in kb.landuses and part != code):
        expanded = defaultdict(float)
        for part, share in shares.items():
            subparts = kb.landuses[part].parts if part in kb.landuses else None
            for subpart, subshare in (subparts or {part: 1}).items():
                expanded[subpart] += share * subshare
        shares = expanded
    active = {part: share for part, share in shares.items()
              if part in kb.landuses and kb.landuses[part].status == "active" and kb.landuses[part].prototype}
    status = entry.status if entry else "unknown"
    if not entry and (parcel.mix_components or all(part in kb.landuses for part in shares)):
        status = "active" if active else (
            "zero" if all(kb.landuses[p].status == "zero" for p in shares) else "excluded"
        )
    if status == "active" and not active:
        status = "pending"
    manual = parcel.custom_dc_penetration
    if isinstance(manual, dict):
        manual = manual.get(horizon)
    if status == "pending" and (manual is not None or parcel.custom_total_load_kw is not None):
        status = "active"
    if status == "unknown" and manual is not None and (parcel.custom_total_load_kw is not None or parcel.total_load_kw is not None):
        status = "active"

    density = 0.0
    if entry and not parcel.mix_components:
        density = entry.density[request.density_preset]
    elif active:
        density = fsum(share * kb.landuses[part].density[request.density_preset]
                       for part, share in active.items()) / fsum(active.values())
    low_base = any(kb.landuses[part].low_load_base_warning for part in shares if part in kb.landuses)
    result = ParcelResult(
        id=parcel.id, code=code, name=parcel.land_name or (entry.name if entry else code),
        zone_id=parcel.zone_id, geometry=parcel.geometry, area_m2=area, status=status,
        density_mw_km2=density, load_source="excluded", low_load_base_warning=low_base,
        is_void_barrier=bool(entry and entry.is_void_barrier) or
            (code == "G1" and area >= kb.hybrid_rules.g1_barrier_area_m2),
        land_cost_factor=entry.land_cost_factor if entry else 1,
        reliability_level=entry.reliability_level if entry else "normal",
        laying_mode=entry.laying_mode if entry else "cable",
    )
    if status != "active":
        return result.model_copy(update={"dc_penetration": 0.0}) if status == "zero" else result

    parts = []
    share_sum = fsum(active.values())
    for part, share in active.items():
        land = kb.landuses[part]
        prototype = kb.prototypes[land.prototype]
        weights = prototype.weights
        alpha = getattr(prototype, horizon)
        factor = 1.0
        if part == "U31" and horizon == "far":
            alpha = {**alpha, "OT": kb.whitebox_defaults.fire_far_ot_alpha}
        if use_cooling and land.cooling_eligible:
            target = kb.whitebox_defaults.cooling_ac_share
            factor = (1 - weights["AC"]) / (1 - target)
            weights = {key: target if key == "AC" else value / factor for key, value in weights.items()}
        eta = fsum(weights[key] * alpha[key] for key in LOAD_ITEMS)
        parts.append(PartResult(
            code=part, share=share / share_sum, effective_share=0,
            weights=weights, alpha=alpha, model_penetration=eta, load_factor=factor,
            total_load_mw=0, dc_load_mw=0,
        ))

    combined_factor = fsum(p.share * p.load_factor for p in parts) if parts else 1.0
    source, original = _source(parcel, area, density)
    # A manually specified total is the post-cooling load, as in the heatmap.
    total = original if source == "manual" else original * combined_factor
    parts = [p.model_copy(update={"effective_share": p.share * p.load_factor / combined_factor}) for p in parts]
    model = fsum(p.effective_share * p.model_penetration for p in parts)
    limits = [kb.whitebox_defaults.fire_far_cap if p.code == "U31" and horizon == "far" else 1.0 for p in parts]
    limit = min(1, fsum(p.effective_share * cap for p, cap in zip(parts, limits))) if parts else 1.0
    penetration = min(limit, model * kb.whitebox_defaults.scenario_factors[request.scenario]) if manual is None else manual
    ratios = ([penetration] * len(parts) if manual is not None
              else _apportion_penetration(parts, penetration, model, limits))
    parts = [p.model_copy(update={
        "total_load_mw": total * p.effective_share,
        "dc_load_mw": total * p.effective_share * ratio,
    }) for p, ratio in zip(parts, ratios)]
    return result.model_copy(update={
        "load_source": source, "original_load_mw": original, "total_load_mw": total,
        "dc_load_mw": total * penetration, "dc_penetration": penetration, "model_penetration": model,
        "cooling_removed_mw": max(0.0, original - total), "parts": parts,
    })


def _station_receive(station, added):
    eta = station.dc_penetration or 0.0
    parts = [
        p.model_copy(update={
            "total_load_mw": p.total_load_mw + added * p.effective_share,
            "dc_load_mw": p.dc_load_mw + added * p.effective_share * eta,
        }) for p in station.parts
    ]
    return station.model_copy(update={
        "total_load_mw": station.total_load_mw + added, "dc_load_mw": station.dc_load_mw + added * eta,
        "cooling_received_mw": added, "parts": parts,
    })


def _calculate_zone_parcels(rows, request, horizon, kb, projection):
    station_indices = [
        i for i, row in enumerate(rows)
        if row[1] > 0 and normalize_code(row[0].land_code, row[0].land_name, kb) == "U14"
    ]
    results = []
    received = defaultdict(float)
    for index, row in enumerate(rows):
        parcel, fraction, geometry = row[:3]
        geo_geometry = row[3] if len(row) > 3 else None
        base_area = parcel.area_m2 if parcel.area_m2 is not None else (
            projection.project(parcel.geometry).area if parcel.geometry else 0.0
        )
        # Apply each allocation exactly once to area and to any absolute load.
        allocated = parcel.model_copy(update={
            name: value * fraction
            for name in ("custom_total_load_kw", "total_load_kw")
            if (value := getattr(parcel, name)) is not None
        })
        result = calculate_parcel(
            allocated, request, horizon, kb, projection, area_override=base_area * fraction,
            cooling=request.district_cooling and bool(station_indices),
        )
        if geometry is not None and fraction < 1:
            clipped_geo = geo_geometry if geo_geometry is not None else _try_unproject(projection, geometry)
            if clipped_geo is not None:
                result = result.model_copy(update={"geometry": clipped_geo})
        # G1's barrier test uses the area of the original parcel, before grid clipping.
        result = result.model_copy(update={
            "allocation_fraction": fraction,
            "is_void_barrier": result.is_void_barrier or
                (result.code == "G1" and base_area >= kb.hybrid_rules.g1_barrier_area_m2),
        })
        if request.district_cooling and not station_indices:
            potential = calculate_parcel(
                allocated, request, horizon, kb, projection, area_override=base_area * fraction, cooling=True,
            ).cooling_removed_mw
            result = result.model_copy(update={"cooling_unassigned_mw": potential})
        elif result.cooling_removed_mw:
            def rank(i):
                station_geometry = rows[i][2]
                distance = geometry.centroid.distance(station_geometry.centroid) if (
                    geometry is not None and station_geometry is not None
                ) else float("inf")
                return distance, rows[i][0].id

            station_index = min(station_indices, key=rank)
            received[station_index] += result.cooling_removed_mw
        results.append(result)
    for i, mw in received.items():
        results[i] = _station_receive(results[i], mw)
    if not isclose(fsum(p.original_load_mw for p in results), fsum(p.total_load_mw for p in results),
                   abs_tol=1e-9, rel_tol=1e-12):
        raise ArithmeticError("集中供冷跨地块负荷分摊不守恒")

    if request.h6_policy == "zone_mean":
        active = [p for p in results if p.status == "active" and p.area_m2 > 0 and p.total_load_mw > 0]
        known_area = fsum(p.area_m2 for p in active)
        known_load = fsum(p.total_load_mw for p in active)
        if known_load:
            density = known_load * 1e6 / known_area
            ratio = fsum(p.dc_load_mw for p in active) / known_load
            for i, p in enumerate(results):
                if p.code == "H6" and p.status == "pending":
                    total = p.area_m2 * density / 1e6
                    results[i] = p.model_copy(update={
                        "load_source": "zone_mean", "total_load_mw": total, "dc_load_mw": total * ratio,
                        "dc_penetration": ratio, "density_mw_km2": density,
                    })
    return results


def zone_parcel_summary(grid, results, request, projection):
    area = grid.area_km2
    if area is None and grid.geometry:
        area = projection.project(grid.geometry).area / 1e6
    if area is None:
        area = fsum(p.area_m2 for p in results) / 1e6
    if area <= 0:
        raise ValueError(f"片区 {grid.zone_id} 缺少正面积")
    total = fsum(p.total_load_mw for p in results)
    dc = fsum(p.dc_load_mw for p in results)
    coincidence = grid.coincidence_factor or request.coincidence_factor
    active = [p for p in results if p.total_load_mw > 0]
    land = grid.land_cost_factor or (
        fsum(p.total_load_mw * p.land_cost_factor for p in active) / total if total else 1.0
    )
    rel = grid.reliability_level or max(
        (p.reliability_level for p in active), key=RELIABILITY_RANK.get, default="normal"
    )
    cable = grid.cable_ratio
    if cable is None:
        shares = {"cable": 1.0, "overhead": 0.0, "mixed": .5}
        cable = fsum(p.total_load_mw * shares[p.laying_mode] for p in active) / total if total else 1.0
    laying = grid.laying_mode or ("cable" if cable >= 1 else "overhead" if cable <= 0 else "mixed")
    return SubZoneInput(
        **grid.model_dump(exclude={"area_km2", "land_cost_factor", "reliability_level", "laying_mode",
                                   "cable_ratio", "coincidence_factor"}),
        area_km2=area, peak_load_mw=total * coincidence, dc_penetration=min(1, dc / total) if total else 0,
        coincidence_factor=coincidence, land_cost_factor=land, reliability_level=rel,
        laying_mode=laying, cable_ratio=cable, parcels=results,
    )


def _polygonal(geometry):
    if isinstance(geometry, (Polygon, MultiPolygon)):
        return geometry
    parts = []
    for sub in getattr(geometry, "geoms", ()):
        extracted = _polygonal(sub)
        if not extracted.is_empty:
            parts.append(extracted)
    if not parts:
        return Polygon()
    return parts[0] if len(parts) == 1 else union_all(parts)


def _try_unproject(projection, geometry):
    if projection is None or geometry is None or geometry.is_empty or geometry.area <= 0:
        return None
    try:
        return projection.unproject(geometry)
    except ValueError:
        return None


def _exterior_parts(geometry, min_area):
    parts = geometry.geoms if isinstance(geometry, MultiPolygon) else (
        (geometry,) if isinstance(geometry, Polygon) else getattr(geometry, "geoms", ())
    )
    return [Polygon(part.exterior) for part in parts if isinstance(part, Polygon) and part.area >= min_area]


def _display_outline(shape, others, projection):
    if shape is None or projection is None:
        return None
    complex_shape = (isinstance(shape, MultiPolygon) or len(shape.interiors) > 0
                     or len(shape.exterior.coords) > 60)
    if not complex_shape:
        return None
    closed = shape.buffer(55, join_style="round", quad_segs=4).buffer(-48, join_style="round", quad_segs=4)
    min_area = max(3000.0, shape.area * 0.015)
    parts = _exterior_parts(closed, min_area)
    if not parts:
        return None
    envelope = union_all(parts)
    if others is not None and not others.is_empty:
        trimmed = envelope.difference(others)
        kept = _exterior_parts(trimmed, min_area)
        if kept:
            envelope = union_all(kept)
    smoothed = envelope.simplify(18, preserve_topology=True)
    smoothed = smoothed.buffer(6, join_style="round", quad_segs=3).buffer(-6, join_style="round", quad_segs=3)
    final_parts = _exterior_parts(smoothed, min_area)
    if not final_parts:
        return None
    combined = final_parts[0] if len(final_parts) == 1 else MultiPolygon(final_parts)
    try:
        return projection.unproject(combined)
    except ValueError:
        return None


def prepare_zones(request: PlanningRequest, horizon: Horizon, kb: KnowledgeBase | None = None):
    """规范化手工片区或地块网格，返回片区、公共投影及未分配部分。"""
    kb = kb or default_spec()
    geometries = [p.geometry for p in request.parcels if p.geometry]
    geometries.extend(z.geometry for z in (*request.grids, *request.zones) if z.geometry)
    geometries.extend(p.geometry for z in request.zones for p in z.parcels if p.geometry)
    projection = projection_for(geometries)
    zones = []
    for zone in request.zones:
        override = zone.horizons.get(horizon)
        overrides = override.model_dump(exclude_none=True) if override else {}
        zones.append(zone.model_copy(update={"zone_name": zone.zone_name or zone.zone_id, **overrides}))

    grids = {grid.zone_id: grid for grid in request.grids}
    if not grids and request.parcels:
        named = {p.zone_id for p in request.parcels if p.zone_id is not None}
        if not named and len(zones) == 1:
            named = {zones[0].zone_id}
        for zone in zones:
            if zone.zone_id in named or zone.geometry:
                grids[zone.zone_id] = GridInput.model_validate(
                    zone.model_dump(include=set(GridInput.model_fields))
                )
        for key in named - grids.keys():
            grids[key] = GridInput(zone_id=key)
        if not grids:
            grids["default"] = GridInput(zone_id="default")
        zones = [zone for zone in zones if zone.zone_id not in grids]
    grid_shapes = {key: projection.project(grid.geometry) for key, grid in grids.items() if grid.geometry}
    assigned = defaultdict(list)
    unassigned = []
    for parcel in request.parcels:
        geometry = projection.project(parcel.geometry) if parcel.geometry else None
        if parcel.zone_id is not None:
            if parcel.zone_id not in grids:
                raise ValueError(f"地块 {parcel.id} 引用了未知网格 {parcel.zone_id}")
            assigned[parcel.zone_id].append((parcel, 1.0, geometry))
            continue
        if geometry is not None and grid_shapes:
            entries = []
            for key, grid in grid_shapes.items():
                intersection = geometry.intersection(grid)
                if intersection.area <= 0:
                    continue
                clip = _polygonal(intersection)
                if clip.is_empty or clip.area <= 0:
                    continue
                part_fraction = min(1.0, clip.area / geometry.area)
                if part_fraction <= 1e-9:
                    continue
                geo_clip = None if part_fraction >= 1.0 else _try_unproject(projection, clip)
                if part_fraction < 1.0 and geo_clip is None:
                    continue
                entries.append((key, clip, part_fraction, geo_clip))
            if entries:
                clips = [clip for _, clip, _, _ in entries]
                covered = union_all(clips).area
                if not isclose(fsum(c.area for c in clips), covered, rel_tol=1e-9, abs_tol=1e-5):
                    raise ValueError(f"地块 {parcel.id} 与重叠网格相交，无法守恒分摊")
                fraction = max(0.0, 1 - covered / geometry.area)
                remainder = _polygonal(geometry.difference(union_all(clips))) if fraction > 1e-9 else Polygon()
                geo_remainder = _try_unproject(projection, remainder) if fraction > 1e-9 else None
                absorb_sliver = fraction <= 1e-9 or (geo_remainder is None and fraction <= 1e-3)
                if absorb_sliver:
                    if len(entries) == 1:
                        key, _, _, _ = entries[0]
                        assigned[key].append((parcel.model_copy(update={"zone_id": key}), 1.0, geometry, None))
                    else:
                        for key, clip, _, geo_clip in entries:
                            assigned[key].append((parcel.model_copy(update={"zone_id": key}), clip.area / covered, clip, geo_clip))
                else:
                    for key, clip, part_fraction, geo_clip in entries:
                        assigned[key].append((parcel.model_copy(update={"zone_id": key}), part_fraction, clip, geo_clip))
                    unassigned.append((parcel, fraction, remainder if not remainder.is_empty else geometry, geo_remainder))
                continue
        if not grid_shapes and (len(grids) == 1 or "default" in grids):
            key = "default" if "default" in grids else next(iter(grids))
            assigned[key].append((parcel.model_copy(update={"zone_id": key}), 1.0, geometry))
        else:
            unassigned.append((parcel, 1.0, geometry))

    for key, grid in grids.items():
        rows = assigned[key]
        results = _calculate_zone_parcels(rows, request, horizon, kb, projection)
        summary = zone_parcel_summary(grid, results, request, projection)
        if summary.display_geometry is None and key in grid_shapes:
            neighbor_shapes = [s for other, s in grid_shapes.items() if other != key and s.distance(grid_shapes[key]) <= 120]
            others = union_all(neighbor_shapes).buffer(2, join_style="round", quad_segs=2) if neighbor_shapes else None
            display = _display_outline(grid_shapes[key], others, projection)
            if display is not None:
                summary = summary.model_copy(update={"display_geometry": display})
        zones.append(summary)
    # An uncovered part cannot transfer cooling to another uncovered parcel.
    uncovered = [
        _calculate_zone_parcels([row], request.model_copy(update={"district_cooling": False}), horizon, kb, projection)[0]
        for row in unassigned
    ]
    return zones, projection, uncovered
