"""双水平年联算、片区净距 MST 联络和全域/分区经济比选。"""

from collections import OrderedDict, defaultdict
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, replace
from functools import lru_cache
from hashlib import sha256
import json
from math import ceil, fsum, sqrt
from threading import Lock
from types import MappingProxyType

from shapely import union_all

from .finance import capital_recovery_factor, energy_cost_wan
from .hybrid_solver import hybrid_geometry_candidates
from .judge import assess_tier, point_dc_reason
from .projection import LocalProjection, minimum_spanning_edges
from .schemas import (
    AnnualCostComponents, EvaluationResult, FormulaTraceItem, HYBRID, InterZoneLinkResult,
    MixPenaltyBreakdown, MultiZoneComparisonResult, NetworkPlanResult, ParcelResult,
    PERSPECTIVES, Perspective, SubZoneInput, TriplePerspectiveCost, ZoneLinkSpec, ZoneSequenceResult,
)
from .single_zone import evaluate_single_zone
from .spec_loader import default_spec
from .whitebox_load import prepare_zones


POINT_COST_COMPONENTS = ("station_wan_yr", "om_wan_yr", "loss_wan_yr", "interface_wan_yr")
POINT_SAVING_COMPONENTS = ("pv_loss_wan_yr", "pv_inverter_wan_yr")


@dataclass(frozen=True)
class _ZonePrecomputations:
    geometry_candidates: tuple
    ac_cache: Mapping[str, ZoneSequenceResult]
    breakeven: Mapping[Perspective, float | None]


@dataclass(frozen=True)
class _PreparedHorizon:
    zones: tuple[SubZoneInput, ...]
    projection: LocalProjection | None
    unassigned: tuple[ParcelResult, ...]
    links: tuple[ZoneLinkSpec, ...]
    candidates: tuple[_ZonePrecomputations, ...] | None = None


_HORIZON_CACHE_MAXSIZE = 4
_horizon_cache = OrderedDict()
_horizon_cache_lock = Lock()


def clear_horizon_cache():
    with _horizon_cache_lock:
        _horizon_cache.clear()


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


def _prepared_horizon(request, horizon, kb):
    def prepare(source):
        zones, projection, unassigned = prepare_zones(source, horizon, kb)
        return _PreparedHorizon(tuple(zones), projection, tuple(unassigned),
                                tuple(build_zone_links(source, zones, projection)))

    if kb is not default_spec():
        return None, prepare(request)

    canonical = json.dumps(request.model_dump(mode="json", exclude={"dc_converter_cost_scale", "perspective"}),
                           sort_keys=True, separators=(",", ":"))
    key = (horizon, kb.metadata["version"], request.include_breakeven, sha256(canonical.encode()).digest())
    with _horizon_cache_lock:
        if key in _horizon_cache:
            _horizon_cache.move_to_end(key)
            return key, _horizon_cache[key]

    # Spatial work runs outside the lock. Cache-owned models never alias the API request.
    prepared = prepare(request.model_copy(deep=True))
    with _horizon_cache_lock:
        prepared = _horizon_cache.setdefault(key, prepared)
        _horizon_cache.move_to_end(key)
        if len(_horizon_cache) > _HORIZON_CACHE_MAXSIZE:
            _horizon_cache.popitem(last=False)
    return key, prepared


def prepared_horizon_zones(request, horizon, kb=None):
    _, prepared = _prepared_horizon(request, horizon, kb or default_spec())
    return deepcopy(prepared.zones)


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
    station_inv = fsum(r.sub_investment_wan for r in results)
    line_inv = fsum(r.line_investment_wan for r in results)
    interzone_inv = fsum(link.link_investment_wan for link in tie_results)
    return NetworkPlanResult(
        sequence_id=sequence_id, zone_sequence_map={key: value.sequence_id for key, value in mapping.items()},
        link_results=tie_results, mix_penalty=penalty, costs=TriplePerspectiveCost(social=AnnualCostComponents(**parts)),
        static_station_investment_wan=station_inv, static_line_investment_wan=line_inv,
        static_interzone_investment_wan=interzone_inv,
        static_total_investment_wan=fsum((station_inv, line_inv, interzone_inv)),
    )


def _combine_point_dc(ac_plan, zone_results, request, perspective):
    if ac_plan is None:
        return None
    annual_deltas = defaultdict(list)
    investment_deltas = []
    count = 0
    for zone_id, sequence in ac_plan.zone_sequence_map.items():
        result = zone_results[zone_id]
        points = [point for point in result.point_dc_recommendations
                  if point.costs_by_perspective[perspective].recommended]
        if not points:
            continue
        count += len(points)
        coincidence = result.zone.coincidence_factor or request.coincidence_factor
        ac_zone = result.candidates_by_perspective[perspective][sequence]
        for component in (*POINT_COST_COMPONENTS, *POINT_SAVING_COMPONENTS):
            delta = coincidence * fsum(getattr(point, f"delta_{component}") for point in points)
            if component in POINT_COST_COMPONENTS:
                # 台区级测算的抵扣以本片区已计提的对应费用为限。
                delta = max(delta, -getattr(ac_zone.costs.social, component))
            annual_deltas[component].append(delta)
        investment_delta = coincidence * fsum(point.delta_equip_investment_wan for point in points)
        investment_deltas.append(max(investment_delta, -ac_zone.sub_investment_wan))
    if not count:
        return None
    parts = ac_plan.costs.social.model_dump(include=set(AnnualCostComponents.model_fields))
    for component, deltas in annual_deltas.items():
        updated = fsum((parts[component], *deltas))
        # 全域费用已汇总一次，各片区全额抵扣时抵消求和舍入产生的尾差。
        parts[component] = max(0.0, updated) if component in POINT_COST_COMPONENTS else updated
    costs = TriplePerspectiveCost(social=AnnualCostComponents(**parts))
    station_inv = fsum((ac_plan.static_station_investment_wan, *investment_deltas))
    return ac_plan.model_copy(update={
        "sequence_id": "AC_WITH_POINT_DC",
        "costs": costs,
        "static_station_investment_wan": station_inv,
        "static_total_investment_wan": fsum((station_inv, ac_plan.static_line_investment_wan,
                                             ac_plan.static_interzone_investment_wan)),
        "point_dc_count": count,
        "point_dc_saving_wan_yr": getattr(ac_plan.costs, perspective) - getattr(costs, perspective),
    })


def _boundary_cost(a, b, std_a, sys_a, std_b, sys_b, transfer_mw, zones, kb, request, perspective):
    if std_a == std_b or not transfer_mw:
        return 0.0
    mp, m, iz = kb.mix_penalty_defaults, kb.macro_defaults, kb.inter_zone_defaults
    ac_rate = capital_recovery_factor(kb.discount(request), m.ac_substation_life_years) + m.ac_substation_om_rate
    dc_rate = capital_recovery_factor(kb.discount(request), m.dc_converter_life_years) + m.dc_converter_om_rate
    price = request.electricity_price_yuan_per_kwh or m.electricity_price_yuan_per_kwh
    pair = "_".join(sorted((sys_a.lower(), sys_b.lower())))
    dc_boundary = "dc" in pair
    scale = kb.cost_scale(request) if dc_boundary else 1
    exchange = iz.diversity_factor * transfer_mw
    coupling = (dc_rate if dc_boundary else ac_rate) * scale * (
        getattr(mp, f"couple_{pair}_fixed_wan") + getattr(mp, f"couple_{pair}_per_mw_wan") * transfer_mw
    ) + energy_cost_wan(mp.couple_loss_rate * exchange, iz.tau_exchange_hours, price)
    isolation = ac_rate * mp.iso_avg_sub_unit_cost_wan_per_mw * mp.iso_redundancy_theta * transfer_mw
    voll = fsum(m.voll_yuan_per_kwh_by_reliability[zones[key].reliability_level or "normal"] for key in (a, b)) / 2
    outage = energy_cost_wan(exchange, mp.iso_delta_eens_hours_per_yr, voll) if request.include_reliability_cost else 0.0
    priced_outage = 0.0 if perspective == "utility_financial_wan_yr" else outage
    return min(coupling, isolation + priced_outage)


def _partitioned(options, zones, links, tie, tie_sequence, zone_map, kb, request, perspective, plan_factory):
    """带增量边界/制式下界与初值剪枝的精确分支定界，避免无 35kV 等紧价差场景组合爆炸。"""
    if not all(options) or len(options) <= 1:
        return {}
    n = len(options)
    zone_ids = [z.zone_id for z in zones]
    idx_by_id = {zid: i for i, zid in enumerate(zone_ids)}

    # 按跨区联络图 BFS 重排片区顺序，让每个新展开片区立刻结算其父联络边与异质边界费用。
    adj = defaultdict(list)
    for link in links:
        u, v = idx_by_id[link.from_zone_id], idx_by_id[link.to_zone_id]
        adj[u].append(v)
        adj[v].append(u)
    order = []
    visited = set()
    for start_node in sorted(range(n), key=lambda i: (-len(adj[i]), -zones[i].peak_load_mw, i)):
        if start_node in visited:
            continue
        queue = [start_node]
        visited.add(start_node)
        for cur in queue:
            order.append(cur)
            for nxt in sorted(adj[cur], key=lambda i: (-zones[i].peak_load_mw, i)):
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
    pos_of_orig = {orig: pos for pos, orig in enumerate(order)}

    mp = kb.mix_penalty_defaults
    fixed_minor = {
        "AC": mp.inventory_holding_rate * mp.tool_base_ac_wan + mp.mgmt_fixed_ac_wan_yr,
        "DC": mp.inventory_holding_rate * mp.tool_base_dc_wan + mp.mgmt_fixed_dc_wan_yr,
    }
    var_minor = {
        "AC": mp.inventory_holding_rate * mp.spare_ratio_ac + mp.extra_om_rate_ac,
        "DC": mp.inventory_holding_rate * mp.spare_ratio_dc + mp.extra_om_rate_dc,
    }

    # 预处理每个片区候选的费用、主标准、制式和投资额。
    ordered_opts = []
    for pos, orig in enumerate(order):
        row = []
        for res in options[orig]:
            cost = getattr(res.costs, perspective)
            std = res.dominant_standard
            sys_type = "AC" if res.system_type == "HYBRID" else res.system_type
            layers = res.layers if res.system_type != "HYBRID" else [l for l in res.layers if l.system_type == "AC"]
            inv = fsum(l.equip_investment_wan for l in layers)
            row.append((cost, res, std, sys_type, inv, bool(res.hybrid_split), res.system_type != "AC", tie_sequence(res)))
        row.sort(key=lambda item: (item[0], item[1].sequence_id))
        ordered_opts.append(row)

    # 预计算每条联络边在两端确定后的精确费用（联络线 + 异质边界）及每条边的下界。
    resolved_at = [[] for _ in range(n)]
    edge_costs = []
    link_mins = []
    for seg, link in enumerate(links):
        p_from, p_to = pos_of_orig[idx_by_id[link.from_zone_id]], pos_of_orig[idx_by_id[link.to_zone_id]]
        if p_from < p_to:
            lo, hi, swapped = p_from, p_to, False
        else:
            lo, hi, swapped = p_to, p_from, True
        table = {}
        min_edge = float("inf")
        for i_lo, opt_lo in enumerate(ordered_opts[lo]):
            for i_hi, opt_hi in enumerate(ordered_opts[hi]):
                oa, ob = (opt_hi, opt_lo) if swapped else (opt_lo, opt_hi)
                tie_res = tie(seg, oa[7], ob[7])
                bc = _boundary_cost(
                    link.from_zone_id, link.to_zone_id, oa[2], oa[3], ob[2], ob[3],
                    tie_res.transfer_power_mw, zone_map, kb, request, perspective,
                )
                total_e = tie_res.annual_cost_wan_yr + bc
                table[(i_lo, i_hi)] = total_e
                if total_e < min_edge:
                    min_edge = total_e
        edge_costs.append(table)
        link_mins.append(0.0 if min_edge == float("inf") else min_edge)
        resolved_at[hi].append((seg, lo))

    suffix_link_lb = [0.0] * (n + 1)
    for k in range(n - 1, -1, -1):
        suffix_link_lb[k] = suffix_link_lb[k + 1] + fsum(link_mins[seg] for seg, _ in resolved_at[k])

    suffix_all = [0.0] * (n + 1)
    suffix_ac = [0.0] * (n + 1)
    remaining_dc = [False] * (n + 1)
    remaining_ac = [True] * (n + 1)
    for k in range(n - 1, -1, -1):
        suffix_all[k] = suffix_all[k + 1] + ordered_opts[k][0][0]
        ac_costs = [item[0] for item in ordered_opts[k] if not item[6]]
        suffix_ac[k] = (suffix_ac[k + 1] + min(ac_costs)) if (ac_costs and suffix_ac[k + 1] != float("inf")) else float("inf")
        remaining_dc[k] = remaining_dc[k + 1] or any(item[6] for item in ordered_opts[k])
        remaining_ac[k] = remaining_ac[k + 1] and bool(ac_costs)

    best = {}
    limits = {}

    def record_choice(choice_indices):
        selected_orig = [None] * n
        seq_ids = set()
        has_dc = False
        for pos, opt_idx in enumerate(choice_indices):
            item = ordered_opts[pos][opt_idx]
            selected_orig[order[pos]] = item[1]
            seq_ids.add(item[1].sequence_id)
            if item[6]:
                has_dc = True
        if len(seq_ids) <= 1:
            return
        plan = plan_factory(None, selected_orig)
        cost = getattr(plan.costs, perspective)
        if cost < limits.get(has_dc, float("inf")) - 1e-12:
            limits[has_dc], best[has_dc] = cost, plan

    # 先用贪心与单区邻域 1-flip 快速种下紧上界，大幅提升分支定界剪枝率。
    greedy_all = [0] * n
    record_choice(greedy_all)
    if remaining_ac[0]:
        greedy_ac = [next(i for i, item in enumerate(ordered_opts[k]) if not item[6]) for k in range(n)]
        record_choice(greedy_ac)
    shared_seqs = set.intersection(*({item[1].sequence_id for item in row} for row in ordered_opts))
    for seq_id in shared_seqs:
        base = [next(i for i, item in enumerate(ordered_opts[k]) if item[1].sequence_id == seq_id) for k in range(n)]
        for k in range(n):
            for alt in range(len(ordered_opts[k])):
                if alt != base[k]:
                    cand = list(base)
                    cand[k] = alt
                    record_choice(cand)

    def minor_lb(inv_by_std, sys_by_std):
        if len(inv_by_std) <= 1:
            return 0.0
        total = 0.0
        largest = 0.0
        for std, inv in inv_by_std.items():
            sys_t = sys_by_std[std]
            c = fixed_minor[sys_t] + var_minor[sys_t] * inv
            total += c
            if c > largest:
                largest = c
        return total - largest

    # 迭代 DFS，带精确增量边费与可采纳制式下界剪枝。
    stack = [(0, [], 0.0, 0.0, False, {}, {})]
    while stack:
        start, picked, spent_z, spent_e, has_dc, inv_map, sys_map = stack.pop()
        m_lb = minor_lb(inv_map, sys_map)
        base_lb = spent_z + spent_e + suffix_link_lb[start] + m_lb
        can_dc = has_dc or remaining_dc[start]
        can_ac = (not has_dc) and remaining_ac[start]
        pruned_dc = (not can_dc) or (base_lb + suffix_all[start] >= limits.get(True, float("inf")) - 1e-9)
        pruned_ac = (not can_ac) or (base_lb + suffix_ac[start] >= limits.get(False, float("inf")) - 1e-9)
        if pruned_dc and pruned_ac:
            continue
        if start == n:
            record_choice(picked)
            continue
        # 优先探索与已选主标准一致且便宜的分支，尽快刷新紧上界。
        children = []
        for opt_idx, item in enumerate(ordered_opts[start]):
            cost, _, std, sys_t, inv, has_hyb, is_dc, _ = item
            edge_inc = fsum(edge_costs[seg][(picked[lo], opt_idx)] for seg, lo in resolved_at[start])
            next_inv = dict(inv_map)
            next_sys = dict(sys_map)
            next_inv[std] = next_inv.get(std, 0.0) + inv
            next_sys[std] = sys_t
            if has_hyb:
                next_inv.setdefault("DC_10kV", 0.0)
                next_sys["DC_10kV"] = "DC"
            next_dc = has_dc or is_dc
            next_lb = (spent_z + cost) + (spent_e + edge_inc) + suffix_link_lb[start + 1] + minor_lb(next_inv, next_sys)
            next_can_dc = next_dc or remaining_dc[start + 1]
            next_can_ac = (not next_dc) and remaining_ac[start + 1]
            if ((not next_can_dc or next_lb + suffix_all[start + 1] >= limits.get(True, float("inf")) - 1e-9)
                    and (not next_can_ac or next_lb + suffix_ac[start + 1] >= limits.get(False, float("inf")) - 1e-9)):
                continue
            children.append((next_lb, opt_idx, spent_z + cost, spent_e + edge_inc, next_dc, next_inv, next_sys))
        children.sort(key=lambda c: c[0], reverse=True)
        for _, opt_idx, nz, ne, ndc, ninv, nsys in children:
            stack.append((start + 1, [*picked, opt_idx], nz, ne, ndc, ninv, nsys))
    return best


def _evaluate_prepared_zones(request, kb, key, prepared, zones):
    projection = prepared.projection
    if key is None:
        return {zone.zone_id: evaluate_single_zone(zone, request, kb, projection) for zone in zones}

    zone_results, precomputations = {}, []
    for index, zone in enumerate(zones):
        previous = prepared.candidates[index] if prepared.candidates is not None else None
        if previous is not None:
            # The output can retain geometry detail and AC models. Keep their cache copies private.
            geometry = tuple((ac, dc, deepcopy(details)) for ac, dc, details in previous.geometry_candidates)
            ac_cache = deepcopy(dict(previous.ac_cache))
        else:
            selected = request.candidate_sequence_ids
            geometry = (hybrid_geometry_candidates(zone, request, kb, projection)
                        if selected is None or HYBRID in selected else ())
            ac_cache = None
        result = evaluate_single_zone(zone, request, kb, projection, ac_cache=ac_cache, geometry_candidates=geometry,
                                      breakeven_override=previous.breakeven if previous is not None else None)
        zone_results[zone.zone_id] = result
        if previous is None:
            precomputations.append(_ZonePrecomputations(
                deepcopy(geometry),
                MappingProxyType({seq: candidate.model_copy(deep=True) for seq, candidate in result.candidates.items()
                                  if candidate.system_type == "AC"}),
                MappingProxyType(dict(result.breakeven_dc_cost_scale)),
            ))
    if prepared.candidates is None:
        with _horizon_cache_lock:
            if _horizon_cache.get(key) is prepared:
                _horizon_cache[key] = replace(prepared, candidates=tuple(precomputations))
    return zone_results


def evaluate_horizon(request, horizon, kb=None):
    kb = kb or default_spec()
    key, prepared = _prepared_horizon(request, horizon, kb)
    zones, unassigned, links = deepcopy((prepared.zones, prepared.unassigned, prepared.links))
    zone_map = {zone.zone_id: zone for zone in zones}
    zone_results = _evaluate_prepared_zones(request, kb, key, prepared, zones)
    area, demand = fsum(z.area_km2 for z in zones), fsum(z.peak_load_mw for z in zones)
    penetration = fsum(z.peak_load_mw * z.dc_penetration for z in zones) / demand if demand else 0

    @lru_cache(maxsize=None)
    def tie(segment, a, b):
        return _compute_tie_link(links[segment], zone_map, _tie_layer(a, kb), _tie_layer(b, kb), kb, request)

    unified_by_p = {}
    best_unified, best_partitioned, recommended, decisions = {}, {}, {}, {}
    point_dc_combined = {}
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
        partitioned = _partitioned(
            [list(row.values()) for row in options], zones, links, tie, tie_sequence,
            zone_map, kb, request, perspective, make_plan,
        )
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
        point_dc_combined[perspective] = _combine_point_dc(ac, zone_results, request, perspective)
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
        decision = decisions[perspective]
        combined = point_dc_combined[perspective]
        if (decision.industry_threshold_conflict and decision.tier in ("T0", "T1")
                and combined and combined.point_dc_count > 0):
            decision.reasons.append(point_dc_reason(combined.point_dc_count, combined.point_dc_saving_wan_yr))
    points = sorted(
        (point for result in zone_results.values() for point in result.point_dc_recommendations),
        key=lambda point: (-point.costs_by_perspective[request.perspective].saving_wan_yr, point.zone_id, point.parcel_id),
    )
    return MultiZoneComparisonResult(
        horizon=horizon, perspective=request.perspective, zones=zone_results, links=links,
        unified_rankings=unified_by_p[request.perspective], unified_rankings_by_perspective=unified_by_p, best_unified=best_unified,
        best_partitioned=best_partitioned, point_dc_combined_plan=point_dc_combined,
        recommended_mode=recommended, decisions=decisions,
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
