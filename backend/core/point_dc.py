"""保持上级 10kV 网一致的单地块台区及末端年费比选。"""

from math import ceil

from .finance import capital_recovery_factor, pv_savings
from .layer_solvers import ACLayerSolver, DCLayerSolver, select_discrete_units
from .projection import projection_for
from .schemas import PERSPECTIVES, PointDCCostComparison, PointDCEquipment, PointDCRecommendation


def _equipment(required_mva, capacities, counts):
    # 大型地块允许同址并列多组设备，每组仍满足台数和容量档位。
    groups = max(1, ceil(required_mva / (max(capacities) * max(counts))))
    units, capacity = select_discrete_units(required_mva / groups, capacities, counts, 0, False, 1)
    return PointDCEquipment(unit_group_count=groups, units_per_group=units, unit_capacity_mva=capacity)


def evaluate_point_dc_recommendations(zone, request, kb, projection=None) -> list[PointDCRecommendation]:
    defaults = kb.point_dc_defaults
    interface = kb.terminal_interface
    ac_layer = kb.sequence("AC_110_10_04").layers[-1]
    ac, dc = ACLayerSolver(kb, request, zone), DCLayerSolver(kb, request, zone)
    ac_rates = ac.rates()
    ac_annual_rate = ac_rates.station_crf + ac_rates.station_om
    dc_crf = capital_recovery_factor(dc.r, defaults.life_years)
    dc_annual_rate = dc_crf + defaults.om_rate
    scale = kb.cost_scale(request)
    social_perspective = PERSPECTIVES[0]
    results = []
    for parcel in zone.parcels:
        land_use = kb.landuses.get(parcel.code)
        if (parcel.status != "active" or parcel.low_load_base_warning
                or (land_use and land_use.low_load_base_warning)):
            continue
        load = parcel.dc_load_mw
        threshold = defaults.rigid_min_dc_load_mw if parcel.code in defaults.rigid_dc_codes else defaults.min_dc_load_mw
        if load < threshold or not parcel.total_load_mw:
            continue

        penetration = load / parcel.total_load_mw
        ac_equipment = _equipment(ac_layer.k_rs * load, ac_layer.unit_capacities_mva, defaults.ac_allowed_unit_counts)
        dc_equipment = _equipment(defaults.k_rs * load, defaults.unit_capacities_mva, defaults.allowed_unit_counts)
        ac_mva, dc_mva = ac_equipment.installed_capacity_mva, dc_equipment.installed_capacity_mva
        # 各组负荷按装机均分，合计损耗与代入同址总装机的结果相同。
        _, ac_loss = ac.station_losses(ac_layer, load, ac_mva, 1)
        _, dc_loss = dc.station_losses(defaults, load, dc_mva, 1)
        ac_investment = ac_layer.station_fixed_cost_wan * penetration + ac_layer.station_capacity_cost_wan_per_mva * ac_mva
        dc_capacity_cost = defaults.rectifier_capacity_cost_wan_per_mva * dc_mva
        dc_investment = defaults.rectifier_fixed_cost_wan + dc_capacity_cost * scale
        ac_base = ac_annual_rate * ac_investment + ac_loss
        dc_base = dc_annual_rate * defaults.rectifier_fixed_cost_wan + dc_loss
        dc_per_scale = dc_annual_rate * dc_capacity_cost
        ac_interface = load * interface.ac_bus_dc_load_rectifier_wan_per_mw_yr
        dc_interface = load * interface.dc_bus_dc_load_match_factor * interface.dc_bus_dc_load_dcdc_wan_per_mw_yr
        pv_loss, pv_inverter = pv_savings(zone, load, kb, request)

        comparisons = {}
        # 台区边界内按规范核算设备、运维、损耗和用户接口，公用上级网费用抵消。
        for perspective in PERSPECTIVES:
            ac_cost, dc_at_zero_scale = ac_base, dc_base
            if perspective == social_perspective:
                ac_cost += ac_interface
                dc_at_zero_scale += dc_interface - pv_loss - pv_inverter
            dc_cost = dc_at_zero_scale + dc_per_scale * scale
            saving = ac_cost - dc_cost
            parity = (ac_cost - dc_at_zero_scale) / dc_per_scale
            comparisons[perspective] = PointDCCostComparison(
                ac_cost_wan_yr=ac_cost, point_dc_cost_wan_yr=dc_cost,
                saving_wan_yr=saving, saving_pct=100 * saving / ac_cost,
                recommended=saving > 0, breakeven_dc_cost_scale=parity if parity >= 0 else None,
            )

        center = None
        if parcel.geometry:
            local_projection = projection or projection_for([parcel.geometry])
            centroid = local_projection.project(parcel.geometry).centroid
            center = local_projection.inverse(centroid.x, centroid.y)
        primary = comparisons[request.perspective]
        reason = (
            f"建议采用 10kV/±375V 单级直流直供，年省 {primary.saving_wan_yr:.2f} 万元。"
            if primary.recommended else "当前口径下常规交流配变及末端供电的年费较低或持平。"
        )
        results.append(PointDCRecommendation(
            parcel_id=parcel.id, zone_id=zone.zone_id, code=parcel.code, name=parcel.name,
            area_m2=parcel.area_m2, total_load_mw=parcel.total_load_mw, dc_load_mw=load,
            dc_penetration=penetration, geometry=parcel.geometry, center_lonlat=center,
            costs_by_perspective=comparisons, ac_equipment=ac_equipment, point_dc_equipment=dc_equipment,
            reason=reason,
            delta_station_wan_yr=dc_crf * dc_investment - ac_rates.station_crf * ac_investment,
            delta_om_wan_yr=defaults.om_rate * dc_investment - ac_rates.station_om * ac_investment,
            delta_loss_wan_yr=dc_loss - ac_loss,
            delta_interface_wan_yr=dc_interface - ac_interface,
            delta_pv_loss_wan_yr=-pv_loss,
            delta_pv_inverter_wan_yr=-pv_inverter,
            delta_equip_investment_wan=dc_investment - ac_investment,
        ))
    return sorted(results, key=lambda point: (-point.costs_by_perspective[request.perspective].saving_wan_yr,
                                               point.parcel_id))
