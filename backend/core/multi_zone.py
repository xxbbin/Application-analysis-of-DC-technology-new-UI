"""双水平年联算、片区净距 MST 联络和全域/分区经济比选。"""

from collections import defaultdict
from functools import lru_cache
from math import ceil, fsum, sqrt

from shapely import union_all

from .finance import capital_recovery_factor, energy_cost_wan
from .judge import assess_tier
from .projection import minimum_spanning_edges
from .schemas import (
    AnnualCostComponents, EvaluationResult, FormulaTraceItem, InterZoneLinkResult,
    MixPenaltyBreakdown, MultiZoneComparisonResult, NetworkPlanResult, PERSPECTIVES,
    TriplePerspectiveCost, ZoneLinkSpec,
)
from .single_zone import evaluate_single_zone
from .spec_loader import default_spec
from .whitebox_load import prepare_zones


def _tie_layer(sequence_id, kb):
    sequence = kb.sequence(sequence_id)
    return min((layer for layer in sequence.layers if not layer.shared_upstream_hub),
               key=lambda layer: layer.layer_index)


def _compute_tie_link(link, zones, layer_a, layer_b, kb, request):
    """V8 联络容量与压降约束，超过中压回路上限时升至高压联络。"""
    iz = kb.inter_zone_defaults
    macro = kb.macro_defaults
    r = kb.discount(request)
    price = request.electricity_price_yuan_per_kwh or macro.electricity_price_yuan_per_kwh
    distance = iz.kq_inter * link.void_distance_km
    ratio = iz.mutual_support_ratio if link.mutual_support_ratio is None else link.mutual_support_ratio
    transfer = ratio * min(zones[link.from_zone_id].peak_load_mw, zones[link.to_zone_id].peak_load_mw)
    tie = max((layer_a, layer_b), key=lambda layer: (layer.calc_voltage_kv, layer.system_type))
    cond = max(kb.conductor_library[tie.conductor_group]["cable"], key=lambda item: item.section_mm2)
    voltage, cos_phi, system = tie.calc_voltage_kv, tie.cos_phi, tie.system_type
    r0, x0, amps, line_unit = cond.r0_ohm_per_km, cond.x0_ohm_per_km, cond.i_th_a, cond.cost_wan_per_km

    def capacity():
        if system == "AC":
            thermal = sqrt(3) * voltage * amps / 1000 * cos_phi
            resistance = r0 + x0 * sqrt(1 - cos_phi**2) / cos_phi
        else:
            thermal = voltage * amps / 1000
            resistance = 2 * r0
        volt_limit = iz.max_tie_voltage_drop_pct * voltage**2 / (100 * distance * resistance) if distance else None
        feasible_limit = min(iz.eta_tie * thermal, volt_limit) if volt_limit is not None else iz.eta_tie * thermal
        return thermal, volt_limit, feasible_limit, ceil(transfer / feasible_limit)

    thermal, volt_limit, limit, circuits = capacity()
    step_up = circuits > iz.max_tie_circuits_before_stepup
    if step_up:
        voltage, cos_phi, system = iz.hv_stepup_voltage_kv, iz.hv_cos_phi, "AC"
        r0, x0, amps = iz.hv_stepup_r0_ohm_per_km, iz.hv_stepup_x0_ohm_per_km, iz.hv_stepup_i_th_a
        line_unit = iz.hv_stepup_line_cost_wan_per_km
        thermal, volt_limit, limit, circuits = capacity()

    if system == "DC":
        bay_unit = iz.dc_tie_bay_cost_wan * kb.cost_scale(request)
        line_crf = capital_recovery_factor(r, macro.dc_line_life_years)
        bay_crf = capital_recovery_factor(r, macro.dc_converter_life_years)
        line_om, bay_om = macro.dc_line_om_rate, macro.dc_converter_om_rate
        loss_coef = 2 * r0 * distance / voltage**2
    else:
        bay_unit = iz.hv_stepup_bay_cost_wan if step_up else iz.ac_tie_bay_cost_wan
        line_crf = capital_recovery_factor(r, macro.ac_line_life_years)
        bay_crf = capital_recovery_factor(r, macro.ac_substation_life_years)
        line_om, bay_om = macro.ac_line_om_rate, macro.ac_substation_om_rate
        loss_coef = r0 * distance / (voltage * cos_phi)**2

    line = circuits * distance * line_unit
    bays = 2 * circuits * bay_unit
    capex = line * line_crf + bays * bay_crf
    om = line * line_om + bays * bay_om
    peak_loss = loss_coef * transfer**2 / circuits if circuits else 0
    loss = energy_cost_wan(peak_loss, iz.diversity_factor**2 * iz.tau_exchange_hours + iz.t_emergency_hours, price)
    annual = fsum((capex, om, loss))
    return InterZoneLinkResult(
        from_zone_id=link.from_zone_id, to_zone_id=link.to_zone_id, void_distance_km=link.void_distance_km,
        effective_length_km=distance, transfer_power_mw=transfer, tie_voltage_kv=voltage, tie_system_type=system,
        stepped_up_to_hv=step_up, p_thermal_mw=thermal, p_volt_mw=volt_limit, p_cap_mw=limit, circuits=circuits,
        link_investment_wan=line + bays, link_capex_wan_yr=capex, link_om_wan_yr=om, link_loss_wan_yr=loss,
        annual_cost_wan_yr=annual, geometry=link.geometry,
        traces=[FormulaTraceItem(
            step_name="跨片区联络走廊", formula="C_line + C_bay + C_loss",
            substituted=f"{transfer:.6g} MW / {circuits} 回 × {distance:.6g} km @ {voltage:g} kV",
            result_value=annual, unit="万元/年",
        )],
    )


def _mix_penalty(results, tie_results, zones, kb, request, perspective):
    mp, m, iz = kb.mix_penalty_defaults, kb.macro_defaults, kb.inter_zone_defaults
    investments = defaultdict(float)
    systems = {}
    for result in results.values():
        standard = result.dominant_standard
        # The local DC equipment already incurs its own O&M and spares.
        layers = result.layers if result.system_type != "HYBRID" else [l for l in result.layers if l.system_type == "AC"]
        investments[standard] += fsum(l.equip_investment_wan for l in layers)
        systems[standard] = "AC" if result.system_type == "HYBRID" else result.system_type
        if result.hybrid_split:
            # 混联直流设备的比例备品及运维已计入片区，仅在全域登记该制式。
            investments.setdefault("DC_10kV", 0.0)
            systems["DC_10kV"] = "DC"
    dominant = max(investments, key=lambda key: (investments[key], key), default=None)
    minors = sorted(set(investments) - {dominant})
    spare, om, boundary, reliability = 0.0, 0.0, 0.0, 0.0
    traces = []
    for standard in minors:
        suffix = systems[standard].lower()
        inventory = getattr(mp, f"tool_base_{suffix}_wan") + getattr(mp, f"spare_ratio_{suffix}") * investments[standard]
        spare += mp.inventory_holding_rate * inventory
        om += getattr(mp, f"mgmt_fixed_{suffix}_wan_yr") + getattr(mp, f"extra_om_rate_{suffix}") * investments[standard]
        traces.append(FormulaTraceItem(
            step_name=f"全域制式管理与工具费 {standard}", formula="C_management + r_inventory × C_tools",
            substituted=standard, result_value=getattr(mp, f"mgmt_fixed_{suffix}_wan_yr")
            + mp.inventory_holding_rate * getattr(mp, f"tool_base_{suffix}_wan"), unit="万元/年",
        ))
    ac_rate = capital_recovery_factor(kb.discount(request), m.ac_substation_life_years) + m.ac_substation_om_rate
    dc_rate = capital_recovery_factor(kb.discount(request), m.dc_converter_life_years) + m.dc_converter_om_rate
    price = request.electricity_price_yuan_per_kwh or m.electricity_price_yuan_per_kwh
    for tie in tie_results:
        a, b = tie.from_zone_id, tie.to_zone_id
        x, y = results[a].dominant_standard, results[b].dominant_standard
        if x == y or not tie.transfer_power_mw:
            continue
        pair = "_".join(sorted((systems[x].lower(), systems[y].lower())))
        dc_boundary = "dc" in pair
        scale = kb.cost_scale(request) if dc_boundary else 1
        p = tie.transfer_power_mw
        exchange = iz.diversity_factor * p
        coupling = (dc_rate if dc_boundary else ac_rate) * scale * (
            getattr(mp, f"couple_{pair}_fixed_wan") + getattr(mp, f"couple_{pair}_per_mw_wan") * p
        ) + energy_cost_wan(mp.couple_loss_rate * exchange, iz.tau_exchange_hours, price)
        isolation = ac_rate * mp.iso_avg_sub_unit_cost_wan_per_mw * mp.iso_redundancy_theta * p
        voll = fsum(m.voll_yuan_per_kwh_by_reliability[zones[key].reliability_level or "normal"] for key in (a, b)) / 2
        outage = energy_cost_wan(exchange, mp.iso_delta_eens_hours_per_yr, voll) if request.include_reliability_cost else 0
        priced_outage = 0 if perspective == "utility_financial_wan_yr" else outage
        use_isolation = isolation + priced_outage < coupling
        annual = isolation if use_isolation else coupling
        boundary += annual
        reliability += outage if use_isolation else 0
        traces.append(FormulaTraceItem(
            step_name=f"异质边界 {a}—{b}", formula="min(C_couple, C_iso)",
            substituted=f"min({coupling:.6g}, {isolation:.6g} + {priced_outage:.6g})",
            result_value=annual + (priced_outage if use_isolation else 0), unit="万元/年",
        ))
    return MixPenaltyBreakdown(
        dominant_standard=dominant, minor_standards=minors, spare_wan_yr=spare, om_wan_yr=om,
        boundary_wan_yr=boundary, boundary_reliability_wan_yr=reliability, traces=traces,
    )


def build_zone_links(request, zones, projection):
    if request.zone_links or not projection:
        return request.zone_links
    geometries = {}
    for zone in zones:
        if zone.geometry:
            geometries[zone.zone_id] = projection.project(zone.geometry)
        else:
            parcels = [projection.project(p.geometry) for p in zone.parcels if p.geometry]
            if parcels:
                geometries[zone.zone_id] = union_all(parcels)
    return [
        ZoneLinkSpec(from_zone_id=edge.from_id, to_zone_id=edge.to_id, void_distance_km=edge.distance_m / 1000, geometry=edge)
        for edge in minimum_spanning_edges(geometries, projection, "inter_zone")
    ]


def _network_plan(sequence_id, results, tie_results, zones, kb, request, perspective):
    mapping = {result.zone_id: result for result in results}
    penalty = _mix_penalty(mapping, tie_results, zones, kb, request, perspective)
    parts = {
        key: fsum(getattr(z.costs.social, key) for z in results)
        for key in AnnualCostComponents.model_fields
    }
    parts["reliability_wan_yr"] += penalty.boundary_reliability_wan_yr
    parts["inter_zone_wan_yr"] += fsum(link.annual_cost_wan_yr for link in tie_results)
    parts["mix_penalty_wan_yr"] += penalty.spare_wan_yr + penalty.om_wan_yr + penalty.boundary_wan_yr
    return NetworkPlanResult(
        sequence_id=sequence_id, zone_sequence_map={key: value.sequence_id for key, value in mapping.items()},
        link_results=tie_results, mix_penalty=penalty, costs=TriplePerspectiveCost(social=AnnualCostComponents(**parts)),
        static_total_investment_wan=fsum(r.total_equip_investment_wan for r in results)
            + fsum(link.link_investment_wan for link in tie_results),
    )


def _partitioned(options, perspective, plan_factory, link_lower_bound):
    """用片区与走廊的独立最小年费为精确分支定界提供下界。"""
    if not all(options):
        return {}
    options = [sorted(((getattr(result.costs, perspective), result) for result in row),
                      key=lambda item: (item[0], item[1].sequence_id)) for row in options]
    n = len(options)
    best = {}
    limits = {}
    suffix = [link_lower_bound] * (n + 1)
    remaining_dc = [False] * (n + 1)
    remaining_ac = [True] * (n + 1)
    for i in range(n - 1, -1, -1):
        suffix[i] = suffix[i + 1] + options[i][0][0]
        remaining_dc[i] = remaining_dc[i + 1] or any(r.system_type != "AC" for _, r in options[i])
        remaining_ac[i] = remaining_ac[i + 1] and any(r.system_type == "AC" for _, r in options[i])
    stack = [(0, [], 0.0, False)]
    while stack:
        start, selected, spent, has_dc = stack.pop()
        categories = []
        if has_dc or remaining_dc[start]:
            categories.append(True)
        if not has_dc and remaining_ac[start]:
            categories.append(False)
        if all(spent + suffix[start] >= limits.get(category, float("inf")) + 1e-9 for category in categories):
            continue
        if start == n:
            if len({r.sequence_id for r in selected}) <= 1:
                continue
            plan = plan_factory(None, selected)
            cost = getattr(plan.costs, perspective)
            if cost < limits.get(has_dc, float("inf")):
                limits[has_dc], best[has_dc] = cost, plan
            continue
        for cost, result in reversed(options[start]):
            stack.append((start + 1, [*selected, result], spent + cost,
                          has_dc or result.system_type != "AC"))
    return best


def evaluate_horizon(request, horizon, kb=None):
    kb = kb or default_spec()
    zones, projection, unassigned = prepare_zones(request, horizon, kb)
    zone_map = {zone.zone_id: zone for zone in zones}
    links = build_zone_links(request, zones, projection)
    zone_results = {zone.zone_id: evaluate_single_zone(zone, request, kb, projection) for zone in zones}
    area, demand = fsum(z.area_km2 for z in zones), fsum(z.peak_load_mw for z in zones)
    penetration = fsum(z.peak_load_mw * z.dc_penetration for z in zones) / demand if demand else 0

    @lru_cache(maxsize=None)
    def tie(segment, a, b):
        return _compute_tie_link(links[segment], zone_map, _tie_layer(a, kb), _tie_layer(b, kb), kb, request)

    unified_by_p = {}
    best_unified, best_partitioned, recommended, decisions = {}, {}, {}, {}
    for perspective in PERSPECTIVES:
        options = [{key: r for key, r in result.candidates_by_perspective[perspective].items() if r.feasible}
                   for result in zone_results.values()]

        def tie_sequence(result):
            return result.hybrid_split.ac_backbone_sequence_id if result.hybrid_split else result.sequence_id

        def make_plan(seq_id, results):
            ids = {r.zone_id: tie_sequence(r) for r in results}
            ties = [tie(i, ids[link.from_zone_id], ids[link.to_zone_id]) for i, link in enumerate(links)]
            return _network_plan(seq_id, results, ties, zone_map, kb, request, perspective)

        shared = set.intersection(*(set(options_row) for options_row in options)) if options else set()
        unified = sorted(
            (make_plan(sequence_id, [row[sequence_id] for row in options]) for sequence_id in shared),
            key=lambda p: (getattr(p.costs, perspective), not p.sequence_id.startswith("AC_"), p.sequence_id),
        )
        # Search category optima independently so the comparison includes the best
        # genuinely differentiated plan even when a unified plan wins overall.
        tie_options = {zone.zone_id: {tie_sequence(r) for r in row.values()} for zone, row in zip(zones, options)}
        link_lower_bound = fsum(min((tie(i, a, b).annual_cost_wan_yr
                                    for a in tie_options[link.from_zone_id] for b in tie_options[link.to_zone_id]),
                                   default=0) for i, link in enumerate(links))
        partitioned = _partitioned([list(row.values()) for row in options], perspective, make_plan, link_lower_bound)
        partition_ranked = sorted(partitioned.values(), key=lambda p: getattr(p.costs, perspective))
        unified_by_p[perspective] = unified
        best_unified[perspective] = unified[0] if unified else None
        best_partitioned[perspective] = partition_ranked[0] if partition_ranked else None

        def plan_type(plan):
            ids = plan.zone_sequence_map.values()
            if all(seq.startswith("AC_") for seq in ids):
                return "AC"
            if all(seq.startswith("DC_") for seq in ids):
                return "DC"
            return "HYBRID"

        ranked = sorted([*unified, *partition_ranked],
                        key=lambda p: (getattr(p.costs, perspective), plan_type(p) != "AC"))
        winner = ranked[0] if ranked else None
        recommended[perspective] = ("unified" if winner.sequence_id else "partitioned") if winner else None
        ac = next((p for p in ranked if plan_type(p) == "AC"), None)
        dc = next((p for p in ranked if plan_type(p) != "AC"), None)
        modes = {
            zone_results[z].candidates_by_perspective[perspective][seq].hybrid_split.mode
            for z, seq in winner.zone_sequence_map.items() if seq == "HYBRID_AC_DC"
        } if winner else set()
        decisions[perspective] = assess_tier(
            perspective, penetration, (winner.sequence_id or "partitioned") if winner else None,
            plan_type(winner) if winner else None, getattr(ac.costs, perspective) if ac else None,
            getattr(dc.costs, perspective) if dc else None, kb, hybrid_mode=next(iter(modes)) if len(modes) == 1 else None,
            density=demand / area if area else None, mix_penalty=dc.mix_penalty.total_wan_yr if dc else 0,
        )
    points = sorted(
        (point for result in zone_results.values() for point in result.point_dc_recommendations),
        key=lambda point: (-point.costs_by_perspective[request.perspective].saving_wan_yr, point.zone_id, point.parcel_id),
    )
    return MultiZoneComparisonResult(
        horizon=horizon, perspective=request.perspective, zones=zone_results, links=links,
        unified_rankings=unified_by_p[request.perspective], unified_rankings_by_perspective=unified_by_p, best_unified=best_unified,
        best_partitioned=best_partitioned, recommended_mode=recommended, decisions=decisions,
        total_area_km2=area, total_load_mw=demand, dc_penetration=min(1, penetration), unassigned_parcels=unassigned,
        point_dc_recommendations=points,
    )


def evaluate_multi_zone(request, kb=None) -> EvaluationResult:
    kb = kb or default_spec()
    return EvaluationResult(
        project_name=request.project_name, perspective=request.perspective,
        near=evaluate_horizon(request, "near", kb), far=evaluate_horizon(request, "far", kb),
    )


evaluate = evaluate_multi_zone
