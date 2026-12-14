"""按经济口径给出四档研判、临界灰区和经验门槛冲突归因。"""

from math import fsum

from .schemas import DecisionReason, TierDecision


def assess_tier(perspective, penetration, best_id, best_type, ac_cost, dc_cost, kb,
                *, hybrid_mode=None, density=None, link_km=None, mix_penalty=0):
    rules = kb.decision_defaults
    reasons = []
    advantage = None
    if ac_cost is not None and dc_cost is not None and ac_cost > 0:
        advantage = 100 * (ac_cost - dc_cost) / ac_cost
    gray = advantage is not None and abs(advantage) <= 100 * rules.gray_zone_fraction + 1e-10
    if best_type == "DC":
        tier = "T3"
    elif best_type == "HYBRID":
        tier = "T2"
    elif best_type == "AC":
        tier = "T1" if penetration >= rules.t1_min_penetration else "T0"
    else:
        tier = None
        reasons.append(DecisionReason(code="no_feasible_plan", message="当前输入下无通过物理约束的候选方案。"))
    conflict = tier is not None and ((penetration >= rules.experience_threshold) != (tier in ("T2", "T3")))
    if conflict:
        if tier in ("T0", "T1"):
            if perspective != "social_total_wan_yr":
                reasons.append(DecisionReason(
                    code="grid_perspective", message="当前电网侧口径的费用比较排除了末端整流接口收益。",
                ))
            if link_km:
                reasons.append(DecisionReason(code="spatial_trunk", message=f"候选直流子网的增量中压干线为 {link_km:.2f} km。"))
            if mix_penalty:
                reasons.append(DecisionReason(code="mixed_standard", message=f"候选方案的多标准费用为 {mix_penalty:.2f} 万元/年。"))
            if density is not None:
                reasons.append(DecisionReason(code="load_density", message=f"当前负荷密度 {density:.2f} MW/km²，已计入站点、馈线定容和费用比较。"))
            message = "可行含直流方案年费用高于或等于最优交流方案。" if dc_cost is not None else "当前候选中没有通过约束的含直流方案。"
            reasons.append(DecisionReason(code="ac_economic_advantage", message=message))
        else:
            if hybrid_mode:
                reasons.append(DecisionReason(code="dc_core", message="局域高直核的用电结构和几何集聚支持中压直流分供。"))
            reasons.append(DecisionReason(code="dc_economic_advantage", message="当前口径下含直流方案通过约束且在年费用比较中胜出。"))
    return TierDecision(
        tier=tier, perspective=perspective, best_sequence_id=best_id, hybrid_mode=hybrid_mode,
        is_gray_zone=gray, dc_advantage_pct=advantage, industry_threshold_conflict=conflict, reasons=reasons,
    )


def judge_zone(zone, candidates, perspective, kb, point_dc_recommendations=()):
    ac = best_candidate((r for r in candidates.values() if r.system_type == "AC"), perspective)
    dc = best_candidate((r for r in candidates.values() if r.system_type != "AC"), perspective)
    winner = best_candidate((r for r in (ac, dc) if r), perspective)
    hybrid = dc.hybrid_split if dc else None
    decision = assess_tier(
        perspective, zone.dc_penetration, winner.sequence_id if winner else None,
        winner.system_type if winner else None,
        getattr(ac.costs, perspective) if ac else None, getattr(dc.costs, perspective) if dc else None, kb,
        hybrid_mode=winner.hybrid_split.mode if winner and winner.hybrid_split else None,
        density=zone.load_density_mw_per_km2, link_km=hybrid.trunk.length_km if hybrid else None,
        mix_penalty=hybrid.local_mix_wan_yr if hybrid else 0,
    )
    if decision.tier in ("T0", "T1"):
        recommended = [comparison for point in point_dc_recommendations
                       if (comparison := point.costs_by_perspective[perspective]).recommended]
        if recommended:
            saving = fsum(point.saving_wan_yr for point in recommended)
            decision.reasons.append(DecisionReason(
                code="point_dc", message=f"主网维持交流，建议在 {len(recommended)} 处高直重点地块实施点状直流直供"
                f"（合计年省 {saving:.2f} 万元）。",
            ))
    return decision


def best_candidate(candidates, perspective):
    return min(
        (r for r in candidates if r.feasible and r.costs is not None),
        key=lambda result: (getattr(result.costs, perspective), result.system_type != "AC", result.sequence_id),
        default=None,
    )
