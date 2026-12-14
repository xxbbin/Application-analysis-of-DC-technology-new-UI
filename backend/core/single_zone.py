"""单片区逆序级联、三口径账本与平价换流造价反算。"""

from math import fsum

from .finance import capital_recovery_factor, pv_savings
from .hybrid_solver import hybrid_geometry_candidates, hybrid_networks
from .judge import best_candidate, judge_zone
from .layer_solvers import solve_sequence_layers
from .point_dc import evaluate_point_dc_recommendations
from .schemas import (
    AnnualCostComponents, FormulaTraceItem, HYBRID, PERSPECTIVES, PlanningRequest,
    SingleZoneResult, TriplePerspectiveCost, ZoneSequenceResult,
)
from .spec_loader import default_spec


def compute_existing_retrofit_cost(zone, sequence_id, kb, r, dc_load_mw=None) -> float:
    if zone.planning_nature == "new" or sequence_id in {"AC_110_10_04", "AC_35_10_04"}:
        return 0.0
    retrofit = kb.existing_retrofit_defaults
    if sequence_id == "AC_110_20_04":
        load = zone.peak_load_mw * retrofit.ac_20kv_transition_factor
    elif sequence_id in {"DC_10_0375", "DC_20_15_0375"}:
        load = zone.peak_load_mw
    elif sequence_id == HYBRID:
        if dc_load_mw is None or not 0 <= dc_load_mw <= zone.peak_load_mw:
            raise ValueError("混联存量改造须提供有效的实际直流分供负荷")
        load = dc_load_mw
    else:
        raise ValueError(f"未知电压序列: {sequence_id}")
    return load * (
        retrofit.transition_dual_equip_wan_per_mw + retrofit.early_retire_residual_loss_wan_per_mw
    ) * capital_recovery_factor(r, retrofit.retrofit_amortization_years)


def compute_terminal_interface_cost(load, penetration, bus_type, kb):
    interface = kb.terminal_interface
    if bus_type == "AC":
        return load * penetration * interface.ac_bus_dc_load_rectifier_wan_per_mw_yr
    return load * (
        (1 - penetration) * interface.dc_bus_ac_load_inverter_wan_per_mw_yr
        + penetration * interface.dc_bus_dc_load_match_factor * interface.dc_bus_dc_load_dcdc_wan_per_mw_yr
    )


def _result(zone, sequence_id, name, system, dominant, layers, upstream, kb, request, split=None, traces=()):
    if split:
        interface = compute_terminal_interface_cost(split.p_ac_sub_mw, split.lambda_ac_sub, "AC", kb)
        interface += compute_terminal_interface_cost(split.p_dc_sub_mw, split.lambda_dc_sub, "DC", kb)
        dc_direct = split.p_dc_sub_mw * split.lambda_dc_sub
    else:
        interface = compute_terminal_interface_cost(zone.peak_load_mw, zone.dc_penetration, system, kb)
        dc_direct = zone.peak_load_mw * zone.dc_penetration if system == "DC" else 0
    pv_loss, pv_inv = pv_savings(zone, dc_direct, kb, request)
    r = kb.discount(request)
    retrofit = compute_existing_retrofit_cost(zone, sequence_id, kb, r, dc_load_mw=split.p_dc_sub_mw if split else None)
    if split:
        ac_zone = zone.model_copy(update={"peak_load_mw": split.p_ac_sub_mw})
        retrofit += compute_existing_retrofit_cost(ac_zone, split.ac_backbone_sequence_id, kb, r)
    trunk = split.trunk if split else None
    costs = AnnualCostComponents(
        station_wan_yr=fsum(layer.sub_capex_wan_yr for layer in layers),
        line_wan_yr=fsum(layer.line_capex_wan_yr for layer in layers) + (trunk.capex_wan_yr if trunk else 0),
        om_wan_yr=fsum(layer.om_wan_yr for layer in layers) + (trunk.om_wan_yr if trunk else 0),
        loss_wan_yr=fsum(layer.c_loss_wan_yr for layer in layers) + (trunk.loss_wan_yr if trunk else 0),
        reliability_wan_yr=fsum(layer.c_rel_wan_yr for layer in layers),
        interface_wan_yr=interface, retrofit_wan_yr=retrofit,
        mix_penalty_wan_yr=split.local_mix_wan_yr if split else 0,
        pv_loss_wan_yr=-pv_loss, pv_inverter_wan_yr=-pv_inv,
    )
    reasons = [f"{layer.layer_name}：{audit.rule_name} {audit.actual_value:.4g} {audit.comparator} {audit.limit_value:g} {audit.unit} 未通过"
               for layer in layers for audit in layer.audits if not audit.passed]
    if trunk:
        reasons.extend(audit.rule_name for audit in trunk.audits if not audit.passed)
    traces = [
        *traces,
        FormulaTraceItem(step_name="末端接口年费用", formula="Σ P_bus × c_interface(λ_bus)",
                         substituted=f"直供负荷 {dc_direct:.6g} MW", result_value=interface, unit="万元/年"),
        FormulaTraceItem(step_name="存量改造年费用", formula="CRF × P_retrofit × (c_dual + c_retire)",
                         substituted=sequence_id, result_value=retrofit, unit="万元/年"),
        FormulaTraceItem(step_name="光储自消纳降损", formula="0.1 × ce × γ_pv × P_direct × Tmax × Δη",
                         substituted=f"直流直供 {dc_direct:.6g} MW", result_value=pv_loss, unit="万元/年"),
    ]
    return ZoneSequenceResult(
        zone_id=zone.zone_id, sequence_id=sequence_id, sequence_name=name,
        system_type=system, dominant_standard=dominant, costs=TriplePerspectiveCost(social=costs),
        layers=layers, hybrid_split=split, feasible=not reasons, failed_reasons=reasons, traces=traces,
        upstream_load_mw=upstream,
        total_equip_investment_wan=fsum(layer.equip_investment_wan for layer in layers) + (trunk.investment_wan if trunk else 0),
        sub_investment_wan=fsum(layer.sub_investment_wan for layer in layers),
        line_investment_wan=fsum(layer.line_investment_wan for layer in layers) + (trunk.investment_wan if trunk else 0),
    )


def evaluate_single_zone_sequence(zone, sequence, kb, request):
    layers, power, traces = solve_sequence_layers(zone, sequence, kb, request)
    return _result(zone, sequence.sequence_id, sequence.name, sequence.system_type,
                   sequence.dominant_standard, layers, power, kb, request, traces=traces)


def _hybrid_results(zone, request, kb, projection, geometry_candidates):
    return [
        _result(zone, HYBRID, "中压交直流混联分供", "HYBRID",
                kb.sequence(item.detail.ac_backbone_sequence_id).dominant_standard, item.layers,
                item.upstream_load_mw, kb, request, item.detail, item.traces)
        for item in hybrid_networks(zone, request, kb, projection, geometry_candidates=geometry_candidates)
    ]


def _hybrid_placeholder(zone, results, perspective, selected):
    if results:
        return min(results, key=lambda result: getattr(result.costs, perspective))
    reason = "混联分供需可定位的地块明细。" if not any(p.geometry for p in zone.parcels) else (
        "当前候选序列中没有可用的混联交流底盘。" if selected and not any(key.startswith("AC_") for key in selected)
        else "未找到满足直流核心区准入、空间布局和交流底盘配对约束的混联方案。"
    )
    return ZoneSequenceResult(
        zone_id=zone.zone_id, sequence_id=HYBRID, sequence_name="中压交直流混联分供",
        system_type="HYBRID", dominant_standard="AC_10kV", feasible=False, failed_reasons=[reason],
    )


def evaluate_candidates(zone, request, kb, projection=None, *, ac_cache=None, geometry_candidates=None):
    selected = request.candidate_sequence_ids
    pure = {
        sequence.sequence_id: (ac_cache[sequence.sequence_id] if ac_cache is not None and sequence.sequence_id in ac_cache
                               else evaluate_single_zone_sequence(zone, sequence, kb, request))
        for sequence in kb.sequences if selected is None or sequence.sequence_id in selected
    }
    if selected is not None and HYBRID not in selected:
        return {p: pure for p in PERSPECTIVES}
    hybrids = _hybrid_results(zone, request, kb, projection, geometry_candidates)
    return {
        p: {**pure, HYBRID: best_candidate(hybrids, p) or _hybrid_placeholder(zone, hybrids, p, selected)}
        for p in PERSPECTIVES
    }


def breakeven_dc_cost_scale(zone, request, kb=None, projection=None, initial=None, *, geometry_candidates=None):
    kb = kb or default_spec()
    rules = kb.decision_defaults
    if geometry_candidates is None and (request.candidate_sequence_ids is None or HYBRID in request.candidate_sequence_ids):
        # 换流造价系数只影响设备经济比选。空间剥离与飞地剪枝的直流干线年费不依赖该系数。
        geometry_candidates = hybrid_geometry_candidates(zone, request, kb, projection)
    initial = initial or evaluate_candidates(zone, request, kb, projection, geometry_candidates=geometry_candidates)
    ac_cache = {key: value for key, value in initial[request.perspective].items() if value.system_type == "AC"}
    ac_min = {p: best_candidate(ac_cache.values(), p) for p in PERSPECTIVES}
    cache = {}

    def difference(scale, perspective):
        if ac_min[perspective] is None:
            return None
        if scale not in cache:
            revised = request.model_copy(update={"dc_converter_cost_scale": scale})
            cache[scale] = evaluate_candidates(zone, revised, kb, projection, ac_cache=ac_cache,
                                               geometry_candidates=geometry_candidates)
        dc = best_candidate((r for r in cache[scale][perspective].values() if r.system_type != "AC"), perspective)
        return getattr(dc.costs, perspective) - getattr(ac_min[perspective].costs, perspective) if dc else None

    results = {}
    for perspective in PERSPECTIVES:
        low, high = rules.breakeven_min_scale, rules.breakeven_max_scale
        at_low = difference(low, perspective)
        if not zone.peak_load_mw or at_low is None or at_low > 0:
            results[perspective] = None
            continue
        at_high = difference(high, perspective)
        if at_high is not None and at_high <= 0:
            results[perspective] = high
            continue
        while high - low > 1e-5:
            mid = (low + high) / 2
            delta = difference(mid, perspective)
            if delta is not None and delta <= 0:
                low = mid
            else:
                high = mid
        results[perspective] = low
    return results


def evaluate_single_zone(zone, request=None, kb=None, projection=None, *,
                         ac_cache=None, geometry_candidates=None, breakeven_override=None):
    kb = kb or default_spec()
    request = request or PlanningRequest(zones=[zone])
    if geometry_candidates is None and (request.candidate_sequence_ids is None or HYBRID in request.candidate_sequence_ids):
        geometry_candidates = hybrid_geometry_candidates(zone, request, kb, projection)
    alternatives = evaluate_candidates(zone, request, kb, projection, ac_cache=ac_cache,
                                       geometry_candidates=geometry_candidates)
    points = evaluate_point_dc_recommendations(zone, request, kb, projection)
    decisions = {p: judge_zone(zone, results, p, kb, points) for p, results in alternatives.items()}
    scales = {}
    if breakeven_override is not None:
        scales = dict(breakeven_override)
    elif request.include_breakeven:
        scales = breakeven_dc_cost_scale(zone, request, kb, projection, alternatives,
                                        geometry_candidates=geometry_candidates)
    return SingleZoneResult(
        zone=zone, perspective=request.perspective, candidates=alternatives[request.perspective],
        candidates_by_perspective=alternatives, decisions=decisions, breakeven_dc_cost_scale=scales,
        point_dc_recommendations=points,
    )
