"""Willis 半径初选、离散设备回代及 AC/DC 分层物理审计。"""

from dataclasses import dataclass
from math import ceil, sqrt

from .finance import capital_recovery_factor, energy_cost_wan, max_loss_hours
from .schemas import ConductorSpec, ConstraintAuditItem, FormulaTraceItem, LayerSolution, StationUnitGroup


def resolve_conductors_for_zone(layer, zone, kb):
    group = kb.conductor_library[layer.conductor_group]
    cables, overheads = group.get("cable", []), group.get("overhead", [])
    if (zone.laying_mode or "cable") == "cable":
        return cables
    if zone.laying_mode == "overhead":
        return overheads or cables
    if not overheads:
        return cables
    ratio = .5 if zone.cable_ratio is None else zone.cable_ratio
    if ratio in (0, 1):
        return cables if ratio else overheads
    return [
        ConductorSpec(
            section_mm2=c.section_mm2,
            **{key: ratio * getattr(c, key) + (1 - ratio) * getattr(o, key)
               for key in ("i_th_a", "r0_ohm_per_km", "x0_ohm_per_km", "cost_wan_per_km")},
        ) for c, o in zip(cables, overheads)
    ]


def constraint(rule, actual, limit, unit, comparator="<=", note=""):
    passed = actual <= limit + 1e-9 if comparator == "<=" else actual >= limit - 1e-9
    return ConstraintAuditItem(rule_name=rule, actual_value=actual, limit_value=limit,
                               comparator=comparator, unit=unit, passed=passed, note=note)


def select_discrete_units(
    required_capacity_mva, unit_capacities, allowed_counts, station_load_mw,
    require_n_minus_1, overload_factor, *, max_station_capacity_mva=float("inf"),
):
    """按装机容量、台数择优，明确计入单站上限与故障后的可用容量。"""
    choices = (
        (count * cap, count, cap)
        for count in allowed_counts for cap in unit_capacities
        if required_capacity_mva <= count * cap + 1e-9 <= max_station_capacity_mva + 1e-9
        and (not require_n_minus_1 or (count - 1) * cap * overload_factor >= station_load_mw - 1e-9)
    )
    best = min(choices, default=None)
    return best[1:] if best else None


@dataclass(frozen=True)
class LayerRates:
    station_crf: float
    line_crf: float
    station_om: float
    line_om: float


class BaseLayerSolver:
    def __init__(self, kb, request, zone):
        self.kb = kb
        self.request = request
        self.zone = zone
        self.macro = kb.macro_defaults
        self.r = kb.discount(request)
        self.c_e = request.electricity_price_yuan_per_kwh or self.macro.electricity_price_yuan_per_kwh
        self.t_max = request.t_max_hours or self.macro.t_max_hours_default
        self.tau_max = max_loss_hours(self.t_max)
        self.cg = self.macro.cg_hexagon if request.geometry_shape == "hexagon" else self.macro.cg_square
        self.kq = request.kq_override or self.macro.kq_default
        self.kc = request.kc_override or self.macro.kc_default
        self.voll = (self.macro.voll_yuan_per_kwh_by_reliability[zone.reliability_level or "normal"]
                     if request.include_reliability_cost else 0)
        self.overload = self.macro.n_minus_1_overload_factor

    def fixed_investment(self, layer, load_mw, colocated):
        land_share = self.macro.land_cost_share_in_fixed_station
        land_factor = 1 if colocated else (1 - land_share) + land_share * (self.zone.land_cost_factor or 1)
        fixed = layer.station_fixed_cost_wan * land_factor
        if layer.shared_upstream_hub:
            share = layer.k_rs * load_mw / layer.upstream_hub_ref_capacity_mva
            fixed = fixed * min(1, max(self.macro.shared_hub_min_share, share)) + layer.upstream_bay_cost_wan
        return fixed

    def _station_counts(self, layer, feeder_mw, extra_mw, conductor, rates, concentrated):
        area = self.zone.area_km2
        sigma = feeder_mw / area
        p_f = self.feeder_capacity(layer, conductor)
        largest_margin = max(
            (min(count * cap / layer.k_rs,
                 (count - 1) * cap * self.overload * layer.cos_phi if layer.require_n_minus_1 else float("inf"))
             for count in layer.allowed_unit_counts for cap in layer.unit_capacities_mva
             if count * cap <= layer.max_station_capacity_mva),
            default=0,
        )
        if largest_margin <= 0:
            raise ValueError(f"层级 {layer.layer_name} 没有合法设备档位")
        r_volt = layer.max_voltage_drop_pct / (
            100 * self.voltage_drop_coefficient(layer, conductor) * p_f * self.kq
        )
        if concentrated and extra_mw < largest_margin:
            r_cap = sqrt((largest_margin - extra_mw) * area / (self.cg * feeder_mw))
        else:
            r_cap = sqrt(largest_margin * area / (self.cg * (feeder_mw + extra_mw)))
        r_bay = sqrt(layer.max_feeders_per_station * p_f / (sigma * self.cg))
        r_max = min(r_volt, r_cap, r_bay)
        scale = self.kb.cost_scale(self.request) if layer.system_type == "DC" else 1
        fixed = self.fixed_investment(layer, feeder_mw + extra_mw, False) * scale
        k1 = (rates.station_crf + rates.station_om) * fixed / self.cg
        k2 = (
            (rates.line_crf + rates.line_om) * sigma * self.kq * self.kc * conductor.cost_wan_per_km / p_f
            + energy_cost_wan(sigma / p_f * self.line_loss(layer, conductor, p_f, 1) * self.kq,
                              self.tau_max, self.c_e)
            + energy_cost_wan(sigma * layer.lambda_line_per_km_yr * self.kq * self.kc,
                              layer.t_line_hours, self.voll)
        )
        r_star = min((2 * k1 / k2) ** (1 / 3), r_max) if k1 else r_max
        n_min = max(1, ceil(area / (self.cg * r_max**2)))
        central = max(n_min, round(area / (self.cg * r_star**2)))
        return sorted({n_min, n_min + 1, n_min + 2, max(n_min, central - 1), central, central + 1}), r_star, r_max

    def solve_layer(
        self, layer, layer_load_mw, *, extra_station_load_mw=0.0, fixed_station_count=None,
        extra_feeders=0, colocated_vsc=False, concentrated_station_load=False,
    ) -> LayerSolution:
        """线路仅配送 layer_load_mw。站容量与站损另计馈线损耗及母线附加功率。"""
        if layer_load_mw <= 0:
            raise ValueError("单层求解须使用正馈线负荷")
        rates = self.rates(colocated_vsc)
        best = None
        for conductor in resolve_conductors_for_zone(layer, self.zone, self.kb):
            if fixed_station_count is None:
                counts, r_analytical, r_max = self._station_counts(
                    layer, layer_load_mw, extra_station_load_mw, conductor, rates, concentrated_station_load,
                )
            else:
                counts, r_analytical, r_max = [fixed_station_count], 0.0, None
            for count in counts:
                result = self._evaluate(
                    layer, layer_load_mw, extra_station_load_mw, count, conductor,
                    rates, r_analytical, r_max, extra_feeders, colocated_vsc, concentrated_station_load,
                )
                if best is None or (not result.feasible, result.total_layer_cost_wan_yr) < (
                    not best.feasible, best.total_layer_cost_wan_yr
                ):
                    best = result
        if best is None:
            raise ValueError(f"层级 {layer.layer_name} 没有可用导线")
        return best

    def _evaluate(self, layer, feeder_mw, extra_mw, count, conductor, rates,
                  r_analytical, r_max, extra_feeders, colocated, concentrated):
        radius = sqrt(self.zone.area_km2 / (count * self.cg))
        route = self.kq * radius
        p_thermal = self.feeder_capacity(layer, conductor)
        drop_coef = self.voltage_drop_coefficient(layer, conductor)
        p_drop = layer.max_voltage_drop_pct / (100 * drop_coef * route)
        feeders = max(1, ceil(feeder_mw / (count * min(p_drop, p_thermal))))
        per_feeder = feeder_mw / (count * feeders)
        line_loss = count * feeders * self.line_loss(layer, conductor, per_feeder, route)
        station_load = feeder_mw + line_loss + extra_mw
        all_feeders = feeders + ceil(extra_feeders / count)
        if concentrated and count > 1:
            ac_each = (feeder_mw + line_loss) / count
            demands = [(1, ac_each + extra_mw), (count - 1, ac_each)]
        else:
            demands = [(count, station_load / count)]
        groups, station_audits = [], []
        station_inv = station_loss = station_loss_cost = 0.0
        for number, load in demands:
            group, audit = self._size_station_group(layer, number, load)
            groups.append(group)
            station_audits.extend(audit)
            capacity = group.unit_count_per_station * group.unit_capacity_mva
            station_inv += number * self.station_investment(
                layer, load, capacity, feeders + extra_feeders / count, colocated,
            )
            peak, annual = self.station_losses(layer, load, capacity, number)
            station_loss += peak
            station_loss_cost += annual
        n_units, unit_cap = groups[0].unit_count_per_station, groups[0].unit_capacity_mva
        kc = 1 if count == 1 else self.kc
        line_length = count * feeders * route * kc
        line_inv = line_length * conductor.cost_wan_per_km
        station_capex = rates.station_crf * station_inv
        line_capex = rates.line_crf * line_inv
        station_om = rates.station_om * station_inv
        line_om = rates.line_om * line_inv
        loss_cost = station_loss_cost + energy_cost_wan(line_loss, self.tau_max, self.c_e)
        rel_cost = energy_cost_wan(station_load, layer.lambda_sub_per_yr * layer.t_sub_hours, self.voll)
        rel_cost += energy_cost_wan(feeder_mw, layer.lambda_line_per_km_yr * route * layer.t_line_hours, self.voll)
        voltage_drop = 100 * drop_coef * per_feeder * route
        audits = [
            constraint("允许电压降落", voltage_drop, layer.max_voltage_drop_pct, "%"),
            constraint("单回允许输送功率", per_feeder, p_thermal, "MW"),
            constraint("单站出线间隔", all_feeders, layer.max_feeders_per_station, "回"),
            *station_audits,
        ]
        return LayerSolution(
            layer_index=layer.layer_index, layer_name=layer.layer_name, system_type=layer.system_type,
            voltage_label=layer.voltage_label, calc_voltage_kv=layer.calc_voltage_kv,
            input_load_mw=feeder_mw, input_load_density_mw_km2=feeder_mw / self.zone.area_km2,
            station_load_mw=station_load, feeder_load_mw=feeder_mw, feeder_loss_mw=line_loss,
            station_loss_mw=station_loss, line_length_km=line_length, selected_section_mm2=conductor.section_mm2,
            feeder_capacity_mw=p_thermal, r_analytical_km=r_analytical or radius,
            r_max_physical_km=r_max or p_drop * route / per_feeder / self.kq, r_effective_km=radius,
            station_count=count, unit_count_per_station=n_units, unit_capacity_mva=unit_cap,
            station_capacity_mva=n_units * unit_cap, station_groups=groups,
            feeders_per_station=feeders, actual_voltage_drop_pct=voltage_drop,
            effective_kc=kc, c_sub_wan_yr=station_capex + station_om, c_line_wan_yr=line_capex + line_om,
            c_loss_wan_yr=loss_cost, c_rel_wan_yr=rel_cost,
            sub_capex_wan_yr=station_capex, line_capex_wan_yr=line_capex, om_wan_yr=station_om + line_om,
            total_layer_cost_wan_yr=station_capex + line_capex + station_om + line_om + loss_cost + rel_cost,
            sub_investment_wan=station_inv, line_investment_wan=line_inv, equip_investment_wan=station_inv + line_inv,
            peak_power_loss_mw=station_loss + line_loss,
            layer_efficiency=feeder_mw / (station_load + station_loss),
            audits=audits, feasible=all(a.passed for a in audits),
            traces=[
                FormulaTraceItem(step_name="Willis 解析半径", formula="min((2K1/K2)^(1/3), R_max)",
                                 substituted="；".join(
                                     f"{g.station_count} 座 × {g.unit_count_per_station} 台 × {g.unit_capacity_mva:g} MVA"
                                     for g in groups
                                 ),
                                 result_value=r_analytical or radius, unit="km"),
                FormulaTraceItem(step_name="站内功率平衡", formula="P_feeder + ΔP_feeder + P_extra",
                                 substituted=f"{feeder_mw:.9g} + {line_loss:.9g} + {extra_mw:.9g}",
                                 result_value=station_load, unit="MW"),
            ],
        )

    def _size_station_group(self, layer, number, load):
        required = load * layer.k_rs
        apparent = load / layer.cos_phi
        units = select_discrete_units(
            required, layer.unit_capacities_mva, layer.allowed_unit_counts, apparent,
            layer.require_n_minus_1, self.overload, max_station_capacity_mva=layer.max_station_capacity_mva,
        )
        if units is None:
            _, n_units, unit_cap = max(
                (n * cap, n, cap) for n in layer.allowed_unit_counts for cap in layer.unit_capacities_mva
            )
        else:
            n_units, unit_cap = units
        capacity = n_units * unit_cap
        note = f"{number} 座 × {n_units} 台 × {unit_cap:g} MVA，每站 {load:.6g} MW"
        audits = [
            constraint("单站装机容量上限", capacity, layer.max_station_capacity_mva, "MVA", note=note),
            constraint("容载比要求的装机", capacity, required, "MVA", ">=", note),
        ]
        if layer.require_n_minus_1:
            audits.append(constraint("主变/换流模块 N-1", (n_units - 1) * unit_cap * self.overload,
                                     apparent, "MVA", ">=", note))
        return StationUnitGroup(
            station_count=number, station_load_each_mw=load, unit_count_per_station=n_units, unit_capacity_mva=unit_cap,
        ), audits


class ACLayerSolver(BaseLayerSolver):
    def rates(self, colocated=False):
        m = self.macro
        return LayerRates(capital_recovery_factor(self.r, m.ac_substation_life_years),
                          capital_recovery_factor(self.r, m.ac_line_life_years),
                          m.ac_substation_om_rate, m.ac_line_om_rate)

    def feeder_capacity(self, layer, cond):
        return layer.eta_feeder * sqrt(3) * layer.calc_voltage_kv * cond.i_th_a / 1000 * layer.cos_phi

    def voltage_drop_coefficient(self, layer, cond):
        tan_phi = sqrt(1 - layer.cos_phi**2) / layer.cos_phi
        return self.macro.gamma_u_volt * (cond.r0_ohm_per_km + cond.x0_ohm_per_km * tan_phi) / layer.calc_voltage_kv**2

    def line_loss(self, layer, cond, power, length):
        return self.macro.gamma_loss * (power / (layer.calc_voltage_kv * layer.cos_phi))**2 * cond.r0_ohm_per_km * length

    def station_investment(self, layer, load, capacity, feeders, colocated):
        return self.fixed_investment(layer, load, colocated) + layer.station_capacity_cost_wan_per_mva * capacity

    def station_losses(self, layer, load, capacity, count):
        no_load = count * capacity * layer.no_load_loss_kw_per_mva / 1000
        load_loss = count * capacity * layer.load_loss_kw_per_mva / 1000 * (load / (layer.cos_phi * capacity))**2
        return no_load + load_loss, .1 * self.c_e * (no_load * self.macro.tau0_hours + load_loss * self.tau_max)


class DCLayerSolver(BaseLayerSolver):
    def rates(self, colocated=False):
        m = self.macro
        vsc = self.kb.hybrid_vsc_defaults
        return LayerRates(capital_recovery_factor(self.r, vsc.life_years if colocated else m.dc_converter_life_years),
                          capital_recovery_factor(self.r, m.dc_line_life_years),
                          vsc.om_rate if colocated else m.dc_converter_om_rate, m.dc_line_om_rate)

    def feeder_capacity(self, layer, cond):
        return layer.eta_feeder * layer.calc_voltage_kv * cond.i_th_a / 1000

    def voltage_drop_coefficient(self, layer, cond):
        return 2 * self.macro.gamma_u_volt * cond.r0_ohm_per_km / layer.calc_voltage_kv**2

    def line_loss(self, layer, cond, power, length):
        return 2 * self.macro.gamma_loss * (power / layer.calc_voltage_kv)**2 * cond.r0_ohm_per_km * length

    def station_investment(self, layer, load, capacity, feeders, colocated):
        fixed = self.fixed_investment(layer, load, colocated)
        adjustable = (layer.station_capacity_cost_wan_per_mva * capacity * layer.dc_voltage_cost_factor
                      + feeders * layer.dccb_cost_wan_per_feeder)
        return fixed + self.kb.cost_scale(self.request) * adjustable if colocated else self.kb.cost_scale(self.request) * (fixed + adjustable)

    def station_losses(self, layer, load, capacity, count):
        p0 = count * layer.conv_c0 * capacity
        p1 = count * layer.conv_c1 * load
        p2 = count * layer.conv_c2 * load**2 / capacity
        return p0 + p1 + p2, .1 * self.c_e * (p0 * self.macro.tau0_hours + p1 * self.t_max + p2 * self.tau_max)


def create_layer_solver(system_type, kb, request, zone):
    return {"AC": ACLayerSolver, "DC": DCLayerSolver}[system_type](kb, request, zone)


def solve_sequence_layers(zone, sequence, kb, request):
    layers = []
    traces = []
    power = zone.peak_load_mw
    if power:
        for layer in sorted(sequence.layers, key=lambda item: item.layer_index, reverse=True):
            solver = create_layer_solver(layer.system_type, kb, request, zone)
            result = solver.solve_layer(layer, power)
            layers.append(result)
            power = result.station_load_mw + result.station_loss_mw
            traces.append(FormulaTraceItem(
                step_name=f"L{layer.layer_index} 逆序功率级联", formula="P_station + ΔP_station",
                substituted=f"{result.station_load_mw:.9g} + {result.station_loss_mw:.9g}",
                result_value=power, unit="MW",
            ))
    return layers[::-1], power, traces
