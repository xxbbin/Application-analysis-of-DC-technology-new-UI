"""一维密度包络曲线与二维密度/渗透率相图。"""

from typing import Literal

from .judge import best_candidate, judge_zone
from .schemas import (
    PlanningRequest, Sensitivity1DPoint, Sensitivity1DResult, Sensitivity2DResult, SensitivityYAxis, SubZoneInput,
)
from .single_zone import evaluate_candidates
from .spec_loader import default_spec


def _sample(sigma, lam, area, laying, land):
    if sigma < 0:
        raise ValueError("扫描负荷密度须为非负")
    return SubZoneInput(
        zone_id="sensitivity", zone_name="灵敏度扫参片区", area_km2=area, peak_load_mw=sigma * area,
        dc_penetration=lam, laying_mode=laying, cable_ratio=.5 if laying == "mixed" else None,
        land_cost_factor=land,
    )


def _request_for(zone, perspective, cost_scale, request):
    changes = {"perspective": perspective, "include_breakeven": False}
    if cost_scale is not None:
        if not .2 <= cost_scale <= 2:
            raise ValueError("换流造价系数超出允许范围")
        changes["dc_converter_cost_scale"] = cost_scale
    if request:
        return request.model_copy(update=changes)
    return PlanningRequest(zones=[zone], **changes)


def run_1d_load_density_sensitivity(
    kb=None, densities_mw_km2=None, dc_penetration=.50, laying_mode="cable", area_km2=10.0,
    land_cost_factor=1.2, dc_converter_cost_scale=None, *, perspective="social_total_wan_yr", request=None,
):
    kb = kb or default_spec()
    densities = [1.5, 3.0, 5.0, 8.0, 12.0, 18.0, 25.0, 35.0, 50.0] if densities_mw_km2 is None else densities_mw_km2
    scale = dc_converter_cost_scale
    if scale is None:
        scale = kb.cost_scale(request) if request else kb.macro_defaults.dc_converter_cost_scale_default
    points = []
    for density in densities:
        zone = _sample(density, dc_penetration, area_km2, laying_mode, land_cost_factor)
        settings = _request_for(zone, perspective, dc_converter_cost_scale, request)
        results = evaluate_candidates(zone, settings, kb)[perspective]
        best = best_candidate(results.values(), perspective)
        points.append(Sensitivity1DPoint(
            load_density_mw_km2=density, best_sequence_id=best.sequence_id if best else None,
            costs_by_sequence_wan_km2_yr={
                key: getattr(r.costs, perspective) / area_km2 if r.feasible else None for key, r in results.items()
            },
        ))
    return Sensitivity1DResult(perspective=perspective, dc_penetration=dc_penetration, laying_mode=laying_mode,
                               points=points, dc_converter_cost_scale=scale)


def run_2d_phase_diagram(
    kb=None, load_densities=None, dc_penetrations=None, laying_mode="cable", area_km2=8.0,
    land_cost_factor=1.2, dc_converter_cost_scale=None, *, perspective="social_total_wan_yr", request=None,
    y_axis: Literal["auto", SensitivityYAxis] = "auto",
    dc_converter_cost_scales: list[float] | None = None, dc_penetration: float = .5,
):
    kb = kb or default_spec()
    densities = [2, 5, 10, 18, 28, 40] if load_densities is None else load_densities
    if y_axis == "auto":
        y_axis = ("dc_penetration" if dc_penetrations is not None or perspective == "social_total_wan_yr"
                  else "dc_converter_cost_scale")
    penetrations, scales = [], []
    if y_axis == "dc_penetration":
        penetrations = [0, .2, .4, .6, .8, 1] if dc_penetrations is None else dc_penetrations
        slices = [(lam, dc_converter_cost_scale) for lam in penetrations]
    else:
        scales = [.3, .45, .6, .75, .9, 1.05, 1.2] if dc_converter_cost_scales is None else dc_converter_cost_scales
        slices = [(dc_penetration, scale) for scale in scales]
    seq_grid, system_grid, advantage_grid = [], [], []
    for lam, scale in slices:
        row_seq, row_system, row_adv = [], [], []
        for density in densities:
            zone = _sample(density, lam, area_km2, laying_mode, land_cost_factor)
            settings = _request_for(zone, perspective, scale, request)
            results = evaluate_candidates(zone, settings, kb)[perspective]
            decision = judge_zone(zone, results, perspective, kb)
            winner = results.get(decision.best_sequence_id)
            row_seq.append(decision.best_sequence_id)
            row_system.append(winner.system_type if winner else None)
            row_adv.append(decision.dc_advantage_pct)
        seq_grid.append(row_seq)
        system_grid.append(row_system)
        advantage_grid.append(row_adv)
    return Sensitivity2DResult(
        perspective=perspective, load_densities=densities, dc_penetrations=penetrations, y_axis=y_axis,
        y_values=penetrations if y_axis == "dc_penetration" else scales, dc_converter_cost_scales=scales,
        best_sequence_grid=seq_grid, best_system_grid=system_grid, dc_advantage_pct_grid=advantage_grid,
    )
