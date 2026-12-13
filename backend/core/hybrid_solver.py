"""高直核剥离、几何干线及 M1-a / M1-b 接入层级比选。"""

from dataclasses import dataclass
from math import ceil, floor, fsum, sqrt

from shapely import union_all
from shapely.geometry import LineString, Point
from shapely.ops import nearest_points

from .finance import energy_cost_wan
from .layer_solvers import ACLayerSolver, DCLayerSolver, constraint
from .projection import distance_edge, edge_distance, minimum_spanning_edges, projection_for
from .schemas import FormulaTraceItem, HybridSplitDetail, TrunkDetail, VoltageLayerSpec


@dataclass(frozen=True)
class HybridNetwork:
    detail: HybridSplitDetail
    layers: list
    traces: list[FormulaTraceItem]
    upstream_load_mw: float


def _components(ids, shapes, max_distance, barriers):
    """按真实净距连通。穿过物理隔断的最近边不用于合簇。"""
    remaining = set(ids)
    result = []
    while remaining:
        first = min(remaining)
        remaining.remove(first)
        component = [first]
        for current in component:
            adjacent = []
            for candidate in sorted(remaining):
                a, b = shapes[current], shapes[candidate]
                if edge_distance(a, b) > max_distance:
                    continue
                if not barriers.is_empty and not a.intersects(b):
                    if LineString(nearest_points(a, b)).relate_pattern(barriers, "T********"):
                        continue
                adjacent.append(candidate)
            remaining.difference_update(adjacent)
            component.extend(adjacent)
        result.append(sorted(component))
    return result


def _geometry_candidates(zone, kb, request, projection):
    rules = kb.hybrid_rules
    eligible = {
        p.id: p for p in zone.parcels
        if p.status == "active" and not p.low_load_base_warning and not p.is_void_barrier
        and p.geometry and p.total_load_mw > 0
    }
    if not eligible:
        return
    shapes = {key: projection.project(parcel.geometry) for key, parcel in eligible.items()}
    barriers = union_all([projection.project(p.geometry) for p in zone.parcels if p.geometry and p.is_void_barrier])
    coincidence = zone.coincidence_factor or request.coincidence_factor
    dc = {key: p.dc_load_mw * coincidence for key, p in eligible.items()}
    zone_center = [
        (projection.project(p.geometry).centroid, p.total_load_mw)
        for p in zone.parcels if p.geometry and p.total_load_mw > 0
    ]
    weight = fsum(load for _, load in zone_center)
    hub = Point(fsum(center.x * load for center, load in zone_center) / weight,
                fsum(center.y * load for center, load in zone_center) / weight)
    solver = DCLayerSolver(kb, request, zone)
    mv = kb.sequence("DC_10_0375").layers[0]
    rectifier = kb.terminal_interface.ac_bus_dc_load_rectifier_wan_per_mw_yr
    tried = set()
    for cutoff in rules.cutoffs:
        threshold_ids = [key for key, p in eligible.items() if (p.dc_penetration or 0) >= cutoff]
        initial = []
        for cluster in _components(threshold_ids, shapes, rules.neighborhood_m, barriers):
            full_cluster = fsum(dc[key] for key in cluster) >= rules.min_subnet_mw
            initial.extend(key for key in cluster if full_cluster or dc[key] >= rules.min_parcel_dc_mw)
        if not initial:
            continue
        clusters = _components(initial, shapes, rules.cluster_m, barriers)
        clusters.sort(key=lambda c: (-fsum(dc[key] for key in c), c))
        unions = [union_all([shapes[key] for key in c]) for c in clusters]
        keep = [0]
        # Admit a small cluster only when connected to the main or an already
        # accepted cluster. Large clusters are retained as independent poles.
        keep.extend(i for i, c in enumerate(clusters[1:], 1)
                    if fsum(dc[key] for key in c) >= rules.small_cluster_dc_mw)
        pending = set(range(1, len(clusters))) - set(keep)
        while pending:
            closest = sorted((min(edge_distance(unions[i], unions[j]) for j in keep), i) for i in pending)
            for distance, i in closest:
                cluster = clusters[i]
                demand = fsum(eligible[key].total_load_mw for key in cluster) * coincidence
                line = solve_trunk(solver, mv, demand, solver.kq * distance / 1000)
                line_cost = line.capex_wan_yr + line.om_wan_yr + line.loss_wan_yr
                if line_cost <= rectifier * fsum(dc[key] for key in cluster):
                    keep.append(i)
                    pending.remove(i)
                    break
            else:
                break
        final = tuple(sorted(key for i in keep for key in clusters[i]))
        if final in tried:
            continue
        tried.add(final)
        p_dc = fsum(eligible[key].total_load_mw for key in final) * coincidence
        p_ac = zone.peak_load_mw - p_dc
        if p_dc < rules.min_subnet_mw or p_ac < rules.min_ac_mw:
            continue
        a_dc_raw = fsum(eligible[key].area_m2 for key in final) / 1e6
        a_dc = max(rules.min_area_km2, a_dc_raw)
        a_ac = max(rules.min_area_km2, zone.area_km2 - a_dc)
        dc_direct = fsum(dc[key] for key in final)
        ac_direct = zone.peak_load_mw * zone.dc_penetration - dc_direct
        if ac_direct < -1e-8 or ac_direct > p_ac + 1e-8 or dc_direct > p_dc + 1e-8:
            raise ValueError(f"片区 {zone.zone_id} 汇总负荷与地块直流负荷不守恒")
        ac_zone = zone.model_copy(update={
            "area_km2": a_ac, "peak_load_mw": p_ac, "dc_penetration": min(1, max(0, ac_direct / p_ac)),
        })
        dc_zone = zone.model_copy(update={
            "area_km2": a_dc, "peak_load_mw": p_dc, "dc_penetration": min(1, dc_direct / p_dc),
        })
        poles = {f"core-{i + 1}": unions[j] for i, j in enumerate(keep)}
        mst = minimum_spanning_edges(poles, projection)
        lead = None
        if a_dc < rules.lead_area_fraction * zone.area_km2:
            nearest = min(poles, key=lambda key: (hub.distance(poles[key]), key))
            lead = distance_edge("hub", nearest, hub, poles[nearest], projection, "lead")
        yield ac_zone, dc_zone, dict(
            cutoff=cutoff, dc_parcel_ids=list(final),
            ac_parcel_ids=sorted(p.id for p in zone.parcels if p.id not in final),
            cluster_parcel_ids=[clusters[i] for i in keep],
            a_dc_km2=a_dc, a_ac_km2=a_ac, p_dc_sub_mw=p_dc, p_ac_sub_mw=p_ac,
            lambda_dc_sub=dc_zone.dc_penetration, lambda_ac_sub=ac_zone.dc_penetration,
            hub_coordinates_m=(hub.x, hub.y), hub_coordinates_lonlat=projection.inverse(hub.x, hub.y),
            projection_origin_lonlat=projection.origin_lonlat, mst_edges=mst, lead_edge=lead,
            l_mst_km=solver.kq * fsum(edge.distance_m for edge in mst) / 1000,
            l_lead_km=solver.kq * lead.distance_m / 1000 if lead else 0,
        )


def solve_trunk(solver, layer, load_mw, length_km) -> TrunkDetail:
    if not length_km or not load_mw:
        return TrunkDetail(length_km=length_km)
    rates = solver.rates()
    options = []
    for cable in solver.kb.conductor_library[layer.conductor_group]["cable"]:
        thermal = solver.feeder_capacity(layer, cable)
        drop_per_mw = 100 * solver.voltage_drop_coefficient(layer, cable) * length_km
        minimum = ceil(load_mw / min(thermal, layer.max_voltage_drop_pct / drop_per_mw))
        investment_per_circuit = cable.cost_wan_per_km * length_km
        circuit_annual = (rates.line_crf + rates.line_om) * investment_per_circuit
        loss_one_circuit = solver.line_loss(layer, cable, load_mw, length_km)
        loss_annual = energy_cost_wan(loss_one_circuit, solver.tau_max, solver.c_e)
        stationary_point = sqrt(loss_annual / circuit_annual)
        circuits = min(
            {minimum, max(minimum, floor(stationary_point)), max(minimum, ceil(stationary_point))},
            key=lambda n: (n * circuit_annual + loss_annual / n, n),
        )
        per = load_mw / circuits
        peak = loss_one_circuit / circuits
        investment = circuits * investment_per_circuit
        options.append(TrunkDetail(
            length_km=length_km, circuits=circuits, section_mm2=cable.section_mm2,
            peak_loss_mw=peak, voltage_drop_pct=per * drop_per_mw, feeder_power_mw=per,
            feeder_limit_mw=thermal, investment_wan=investment,
            capex_wan_yr=rates.line_crf * investment, om_wan_yr=rates.line_om * investment,
            loss_wan_yr=energy_cost_wan(peak, solver.tau_max, solver.c_e),
            audits=[
                constraint("直流干线热稳定", per, thermal, "MW"),
                constraint("直流干线电压降落", per * drop_per_mw, layer.max_voltage_drop_pct, "%"),
            ],
        ))
    return min(options, key=lambda x: x.capex_wan_yr + x.om_wan_yr + x.loss_wan_yr)


def hybrid_geometry_candidates(zone, request, kb, projection=None):
    projection = projection or projection_for([p.geometry for p in zone.parcels if p.geometry])
    return tuple(_geometry_candidates(zone, kb, request, projection)) if projection else ()


def hybrid_networks(zone, request, kb, projection=None, *, geometry_candidates=None) -> list[HybridNetwork]:
    if not zone.parcels:
        return []
    if geometry_candidates is None:
        geometry_candidates = hybrid_geometry_candidates(zone, request, kb, projection)
    if not geometry_candidates:
        return []
    ac_mv, ac_lv = kb.sequence("AC_110_10_04").layers
    dc_mv, dc_lv = kb.sequence("DC_10_0375").layers
    vsc = kb.hybrid_vsc_defaults
    vsc_layer = VoltageLayerSpec.model_validate({
        **dc_mv.model_dump(), **vsc.model_dump(exclude={"life_years", "om_rate"}),
        "layer_name": "10kV/±10kV 同址模块化 VSC 与直流中压馈线",
        "max_station_capacity_mva": max(vsc.allowed_unit_counts) * max(vsc.unit_capacities_mva),
    })
    rules = kb.hybrid_rules
    networks = []
    for ac_zone, dc_zone, geometry in geometry_candidates:
        ac = ACLayerSolver(kb, request, ac_zone)
        dc = DCLayerSolver(kb, request, dc_zone.model_copy(update={"laying_mode": "cable", "cable_ratio": 1}))
        ac_low = ac.solve_layer(ac_lv, ac_zone.peak_load_mw)
        dc_low = dc.solve_layer(dc_lv, dc_zone.peak_load_mw)
        p_ac_lv_up = ac_low.station_load_mw + ac_low.station_loss_mw
        p_dc_mv = dc_low.station_load_mw + dc_low.station_loss_mw
        trunk = solve_trunk(dc, dc_mv, p_dc_mv, geometry["l_mst_km"] + geometry["l_lead_km"])
        modes = []
        if dc_zone.peak_load_mw <= rules.m1a_max_mw:
            modes.append(("M1-a", vsc_layer, 1))
        if dc_zone.peak_load_mw >= rules.m1b_min_mw:
            modes.append(("M1-b", dc_mv, None))
        for mode, layer, fixed_count in modes:
            colocated = mode == "M1-a"
            dc_high = dc.solve_layer(
                layer, p_dc_mv, extra_station_load_mw=trunk.peak_loss_mw, extra_feeders=trunk.circuits,
                fixed_station_count=fixed_count, colocated_vsc=colocated,
            )
            vsc_ac_input = dc_high.station_load_mw + dc_high.station_loss_mw
            p_dc_10kv = vsc_ac_input if colocated else None
            ac_high = ac.solve_layer(
                ac_mv, p_ac_lv_up, extra_station_load_mw=p_dc_10kv or 0, concentrated_station_load=colocated,
            )
            p_ac_10kv = ac_high.feeder_load_mw + ac_high.feeder_loss_mw
            dc_investment = dc_low.equip_investment_wan + dc_high.equip_investment_wan + trunk.investment_wan
            mix = kb.mix_penalty_defaults
            local_mix = (
                mix.inventory_holding_rate * (mix.spare_ratio_dc * dc_investment + rules.local_tools_factor * mix.tool_base_dc_wan)
                + mix.extra_om_rate_dc * dc_investment + rules.local_tools_factor * mix.mgmt_fixed_dc_wan_yr
            )
            detail = HybridSplitDetail(
                **geometry, mode=mode, trunk=trunk, p_dc_mv_mw=p_dc_mv, p_vsc_out_mw=dc_high.station_load_mw,
                p_ac_10kv=p_ac_10kv, p_dc_10kv=p_dc_10kv, p_station_total=ac_high.station_load_mw,
                vsc_capacity_mva=dc_high.installed_capacity_mva, local_mix_wan_yr=local_mix,
            )
            trace = FormulaTraceItem(
                step_name="110/10kV 主变承载负荷",
                formula="P_ac_10kv + P_dc_10kv" if colocated else "P_ac_10kv",
                substituted=f"{p_ac_10kv:.12g} + {p_dc_10kv:.12g}" if colocated else f"{p_ac_10kv:.12g}",
                result_value=ac_high.station_load_mw, unit="MW",
            )
            upstream = ac_high.station_load_mw + ac_high.station_loss_mw
            if not colocated:
                upstream += vsc_ac_input
            networks.append(HybridNetwork(detail, [ac_high, ac_low, dc_high, dc_low], [trace], upstream))
    return networks


def pv_savings(zone, direct_dc_mw, kb, request) -> tuple[float, float]:
    gamma = request.gamma_pv if zone.gamma_pv is None else zone.gamma_pv
    defaults = kb.pv_dc_defaults
    macro = kb.macro_defaults
    t_max = request.t_max_hours or macro.t_max_hours_default
    price = request.electricity_price_yuan_per_kwh or macro.electricity_price_yuan_per_kwh
    efficiency_gain = defaults.eta_dc_dcdc - defaults.eta_pv_inverter * defaults.eta_ac_rectifier
    local_power = gamma * direct_dc_mw
    return energy_cost_wan(local_power * efficiency_gain, t_max, price), local_power * defaults.pv_inverter_cost_diff_wan_per_mw_yr
