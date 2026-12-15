"""Pydantic v2 数据模型与白盒追踪结构定义."""

from __future__ import annotations

from collections import Counter

from typing import Dict, List, Literal, Optional
from math import fsum, isclose
from typing import Annotated

from pydantic import BaseModel as PydanticModel, ConfigDict, Field, computed_field, model_validator


class BaseModel(PydanticModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


SystemType = Literal["AC", "DC"]
PlanningNature = Literal["new", "existing"]
LayingMode = Literal["cable", "overhead", "mixed"]
ReliabilityLevel = Literal["normal", "high", "precision"]
GeometryShape = Literal["hexagon", "square"]


class ConductorSpec(BaseModel):
    """标准导线/电缆型号参数."""

    section_mm2: int = Field(..., gt=0, description="标称截面积 (mm²)")
    i_th_a: float = Field(..., gt=0, description="长期允许载流量 (A)")
    r0_ohm_per_km: float = Field(..., gt=0, description="单位长度电阻 (Ω/km)")
    x0_ohm_per_km: float = Field(0.0, ge=0, description="单位长度电抗 (Ω/km，直流为0)")
    cost_wan_per_km: float = Field(..., gt=0, description="单回线路综合造价 (万元/km)")


class VoltageLayerSpec(BaseModel):
    """电压序列中的单个层级配置（含站/换流站与本级出线网络）."""

    layer_index: int = Field(..., ge=1)
    layer_name: str
    system_type: SystemType
    voltage_label: str = Field(..., description="展示电压标签，如 '±10kV' 或 '10kV'")
    upstream_voltage_kv: float = Field(..., gt=0)
    calc_voltage_kv: float = Field(..., gt=0, description="物理计算电压 (kV)，双极直流取极间电压 2*Up")
    conductor_group: str
    k_rs: float = Field(..., gt=1.0, description="容载比")
    eta_feeder: float = Field(..., gt=0, le=1.0, description="线路正常最大允许负载率")
    cos_phi: float = Field(gt=0, le=1.0)
    max_voltage_drop_pct: float = Field(..., gt=0, description="允许最大电压降落百分数 (%)")
    max_feeders_per_station: int = Field(..., ge=1)
    max_station_capacity_mva: float = Field(..., gt=0)
    require_n_minus_1: bool = True
    shared_upstream_hub: bool = Field(
        False,
        description="是否按片区需用容量占参考枢纽容量比例分摊固定建站投资（如 110/35kV 上级电源分摊）",
    )
    upstream_hub_ref_capacity_mva: float | None = Field(None, gt=0, description="共享电源枢纽参考总容量 (MVA)")
    upstream_bay_cost_wan: float | None = Field(None, ge=0, description="共享电源出线间隔固定投资 (万元)")
    station_fixed_cost_wan: float = Field(..., ge=0)
    station_capacity_cost_wan_per_mva: float = Field(..., ge=0)
    unit_capacities_mva: List[Annotated[float, Field(gt=0)]] = Field(..., min_length=1)
    allowed_unit_counts: List[Annotated[int, Field(ge=1)]] = Field(..., min_length=1)

    # 交流主变损耗参数 (kW/MVA)
    no_load_loss_kw_per_mva: float = Field(0.0, ge=0)
    load_loss_kw_per_mva: float = Field(0.0, ge=0)

    # 直流换流器与 DCCB 参数
    dc_voltage_cost_factor: float = Field(1.0, gt=0)
    dccb_cost_wan_per_feeder: float = Field(0.0, ge=0)
    conv_c0: float = Field(0.0, ge=0, description="换流器空载损耗系数")
    conv_c1: float = Field(0.0, ge=0, description="换流器一次负荷损耗系数")
    conv_c2: float = Field(0.0, ge=0, description="换流器二次负荷损耗系数")

    # 可靠性指标
    lambda_sub_per_yr: float = Field(ge=0)
    t_sub_hours: float = Field(ge=0)
    lambda_line_per_km_yr: float = Field(ge=0)
    t_line_hours: float = Field(ge=0)

    @model_validator(mode="after")
    def validate_station(self):
        if self.shared_upstream_hub and (
            self.upstream_hub_ref_capacity_mva is None or self.upstream_bay_cost_wan is None
        ):
            raise ValueError("共享电源枢纽须配置参考容量和出线间隔费用")
        if not any(n * cap <= self.max_station_capacity_mva and (n >= 2 or not self.require_n_minus_1)
                   for n in self.allowed_unit_counts for cap in self.unit_capacities_mva):
            raise ValueError("单站容量上限和设备档位之间无可行组合")
        return self


class VoltageSequenceSpec(BaseModel):
    """完整候选电压等级序列."""

    sequence_id: str
    name: str
    system_type: SystemType
    dominant_standard: str
    terminal_bus_type: SystemType
    terminal_voltage_label: str
    layers: List[VoltageLayerSpec] = Field(..., min_length=1)


class MacroDefaults(BaseModel):
    """宏观经济与几何默认参数."""

    discount_rate: float = Field(gt=0, lt=0.5)
    ac_substation_life_years: int = Field(ge=1)
    ac_line_life_years: int = Field(ge=1)
    dc_converter_life_years: int = Field(ge=1)
    dc_line_life_years: int = Field(ge=1)
    ac_substation_om_rate: float = Field(ge=0)
    ac_line_om_rate: float = Field(ge=0)
    dc_converter_om_rate: float = Field(ge=0)
    dc_line_om_rate: float = Field(ge=0)
    cg_hexagon: float = Field(gt=0)
    cg_square: float = Field(gt=0)
    kq_default: float = Field(ge=1.0)
    kc_default: float = Field(ge=1.0)
    gamma_loss: float = Field(gt=0, le=1.0)
    gamma_u_volt: float = Field(gt=0, le=1.0)
    tau0_hours: float = Field(gt=0)
    t_max_hours_default: float = Field(gt=0, le=8760.0)
    electricity_price_yuan_per_kwh: float = Field(gt=0)
    voll_yuan_per_kwh_by_reliability: Dict[str, float]
    dc_converter_cost_scale_default: float = Field(gt=0)
    land_cost_share_in_fixed_station: float = Field(ge=0, le=1.0)


    n_minus_1_overload_factor: float = Field(ge=1)
    shared_hub_min_share: float = Field(gt=0, le=1)


class TerminalInterfaceDefaults(BaseModel):
    """末端交直流接口变换参数."""

    ac_bus_dc_load_rectifier_wan_per_mw_yr: float = Field(ge=0)
    dc_bus_ac_load_inverter_wan_per_mw_yr: float = Field(ge=0)
    dc_bus_dc_load_match_factor: float = Field(ge=0, le=1)
    dc_bus_dc_load_dcdc_wan_per_mw_yr: float = Field(ge=0)


class InterZoneDefaults(BaseModel):
    """跨片区干线联络参数."""

    kq_inter: float = Field(ge=1)
    max_tie_voltage_drop_pct: float = Field(gt=0)
    eta_tie: float = Field(gt=0, le=1)
    max_tie_circuits_before_stepup: int = Field(ge=1)
    diversity_factor: float = Field(ge=0, le=1)
    tau_exchange_hours: float = Field(ge=0)
    t_emergency_hours: float = Field(ge=0)
    ac_tie_bay_cost_wan: float
    dc_tie_bay_cost_wan: float
    hv_stepup_bay_cost_wan: float
    hv_stepup_line_cost_wan_per_km: float
    hv_stepup_voltage_kv: float = Field(gt=0)
    hv_stepup_i_th_a: float = Field(gt=0)
    hv_stepup_r0_ohm_per_km: float = Field(gt=0)
    hv_stepup_x0_ohm_per_km: float = Field(ge=0)


    mutual_support_ratio: float = Field(ge=0, le=1)
    hv_cos_phi: float = Field(gt=0, le=1)


class MixPenaltyDefaults(BaseModel):
    """多标准共存惩罚基准参数."""

    inventory_holding_rate: float
    spare_ratio_ac: float
    spare_ratio_dc: float
    tool_base_ac_wan: float
    tool_base_dc_wan: float
    mgmt_fixed_ac_wan_yr: float
    mgmt_fixed_dc_wan_yr: float
    extra_om_rate_ac: float
    extra_om_rate_dc: float
    couple_ac_ac_fixed_wan: float
    couple_ac_ac_per_mw_wan: float
    couple_ac_dc_fixed_wan: float
    couple_ac_dc_per_mw_wan: float
    couple_dc_dc_fixed_wan: float
    couple_dc_dc_per_mw_wan: float
    couple_loss_rate: float
    iso_redundancy_theta: float
    iso_avg_sub_unit_cost_wan_per_mw: float
    iso_delta_eens_hours_per_yr: float


class ExistingRetrofitDefaults(BaseModel):
    """既有存量区改造附加成本参数."""

    transition_dual_equip_wan_per_mw: float = Field(ge=0)
    early_retire_residual_loss_wan_per_mw: float = Field(ge=0)
    retrofit_amortization_years: int = Field(ge=1)


    ac_20kv_transition_factor: float = Field(ge=0, le=1)


class FormulaTraceItem(BaseModel):
    """白盒计算过程追踪项."""

    step_name: str
    formula: str
    substituted: str
    result_value: float
    unit: str


class ConstraintAuditItem(BaseModel):
    """硬约束与规程审计项."""

    rule_name: str
    actual_value: float
    limit_value: float
    comparator: Literal["<=", ">=", "=="]
    unit: str
    passed: bool
    note: str = ""


class StationUnitGroup(BaseModel):
    station_count: int
    station_load_each_mw: float
    unit_count_per_station: int
    unit_capacity_mva: float

    @computed_field
    @property
    def installed_capacity_mva(self) -> float:
        return self.station_count * self.unit_count_per_station * self.unit_capacity_mva


class LayerSolution(BaseModel):
    """单层级求解结果（含解析初选、离散回代与分项年费用）."""

    layer_index: int
    layer_name: str
    system_type: SystemType
    voltage_label: str
    calc_voltage_kv: float
    input_load_mw: float
    input_load_density_mw_km2: float
    station_load_mw: float
    feeder_load_mw: float
    feeder_loss_mw: float
    station_loss_mw: float
    line_length_km: float

    selected_section_mm2: int
    feeder_capacity_mw: float
    r_analytical_km: float
    r_max_physical_km: float
    r_effective_km: float
    station_count: int
    unit_count_per_station: int
    unit_capacity_mva: float
    station_capacity_mva: float
    station_groups: list[StationUnitGroup]
    feeders_per_station: int
    actual_voltage_drop_pct: float
    effective_kc: float

    # 年费用分项 (万元/年)
    c_sub_wan_yr: float
    c_line_wan_yr: float
    c_loss_wan_yr: float
    c_rel_wan_yr: float
    sub_capex_wan_yr: float = 0.0
    line_capex_wan_yr: float = 0.0
    om_wan_yr: float = 0.0
    total_layer_cost_wan_yr: float

    # 静态设备投资与效率（用于多标准惩罚和逆序级联）
    sub_investment_wan: float = 0.0
    line_investment_wan: float = 0.0
    equip_investment_wan: float
    peak_power_loss_mw: float
    layer_efficiency: float

    traces: List[FormulaTraceItem] = Field(default_factory=list)
    audits: List[ConstraintAuditItem] = Field(default_factory=list)
    feasible: bool

    @computed_field
    @property
    def installed_capacity_mva(self) -> float:
        return fsum(group.installed_capacity_mva for group in self.station_groups)


class InterZoneLinkResult(BaseModel):
    """单条跨片区联络走廊计算结果."""

    from_zone_id: str
    to_zone_id: str
    void_distance_km: float
    effective_length_km: float
    transfer_power_mw: float
    tie_voltage_kv: float
    tie_system_type: SystemType
    stepped_up_to_hv: bool
    p_thermal_mw: float
    p_volt_mw: float | None
    geometry: DistanceEdge | None = None
    p_cap_mw: float
    circuits: int
    link_investment_wan: float = 0.0
    link_capex_wan_yr: float = 0.0
    link_om_wan_yr: float = 0.0
    link_loss_wan_yr: float = 0.0
    annual_cost_wan_yr: float
    traces: List[FormulaTraceItem] = Field(default_factory=list)



Horizon = Literal["near", "far"]
Perspective = Literal["social_total_wan_yr", "utility_with_rel_wan_yr", "utility_financial_wan_yr"]
PERSPECTIVES: tuple[Perspective, ...] = (
    "social_total_wan_yr", "utility_with_rel_wan_yr", "utility_financial_wan_yr"
)
HYBRID = "HYBRID_AC_DC"
PURE_SEQUENCE_IDS = ("AC_110_10_04", "AC_110_20_04", "AC_35_10_04", "DC_10_0375", "DC_20_15_0375")
LoadItem = Literal["EV", "IT", "AC", "LT", "OT"]
LOAD_ITEMS = ("EV", "IT", "AC", "LT", "OT")
Status = Literal["active", "excluded", "zero", "pending"]
DensityPreset = Literal["v8_high_intensity", "gb50293_ev_adjusted", "gb50293_raw"]
Scenario = Literal["conservative", "baseline", "optimistic"]
Fraction = Annotated[float, Field(ge=0, le=1)]
Nonnegative = Annotated[float, Field(ge=0)]
Positive = Annotated[float, Field(gt=0)]
Vector = dict[LoadItem, Fraction]
XY = tuple[float, float]


class PolygonGeometry(BaseModel):
    type: Literal["Polygon"]
    coordinates: list[list[XY]]


class MultiPolygonGeometry(BaseModel):
    type: Literal["MultiPolygon"]
    coordinates: list[list[list[XY]]]


AreaGeometry = Annotated[PolygonGeometry | MultiPolygonGeometry, Field(discriminator="type")]


class PrototypeSpec(BaseModel):
    weights: Vector
    near: Vector
    far: Vector
    status: Status

    @model_validator(mode="after")
    def validate_vectors(self):
        if any(set(v) != set(LOAD_ITEMS) for v in (self.weights, self.near, self.far)):
            raise ValueError("五分项必须完整")
        if not isclose(fsum(self.weights.values()), 1.0, abs_tol=1e-12):
            raise ValueError("五分项权重之和须为 1")
        return self


class LandUseSpec(BaseModel):
    name: str
    prototype: str | None = None
    parts: dict[str, Positive] | None = None
    status: Status
    low_load_base_warning: bool
    is_void_barrier: bool
    cooling_eligible: bool
    land_cost_factor: Positive
    reliability_level: ReliabilityLevel
    laying_mode: LayingMode
    gb_reference: str | None = None
    density: dict[DensityPreset, Nonnegative]

    @model_validator(mode="after")
    def validate_model(self):
        if bool(self.prototype) == bool(self.parts):
            raise ValueError("用地须关联单一原型或混合用地组成")
        if self.parts and not isclose(fsum(self.parts.values()), 1.0, abs_tol=1e-12):
            raise ValueError("混合用地负荷份额之和须为 1")
        if set(self.density) != {"v8_high_intensity", "gb50293_ev_adjusted", "gb50293_raw"}:
            raise ValueError("三档密度预设须完整")
        return self


class PointDCDefaults(BaseModel):
    min_dc_load_mw: Positive
    rigid_dc_codes: list[str]
    rigid_min_dc_load_mw: Positive
    rectifier_fixed_cost_wan: Nonnegative
    rectifier_capacity_cost_wan_per_mva: Positive
    k_rs: float = Field(gt=1)
    unit_capacities_mva: list[Positive] = Field(min_length=1)
    allowed_unit_counts: list[Annotated[int, Field(ge=1)]] = Field(min_length=1)
    ac_allowed_unit_counts: list[Annotated[int, Field(ge=1)]] = Field(min_length=1)
    conv_c0: Nonnegative
    conv_c1: Nonnegative
    conv_c2: Nonnegative
    life_years: int = Field(ge=1)
    om_rate: Nonnegative


class HybridVscDefaults(BaseModel):
    upstream_voltage_kv: Positive
    calc_voltage_kv: Positive
    unit_capacities_mva: list[Positive] = Field(min_length=1)
    allowed_unit_counts: list[Annotated[int, Field(ge=2)]] = Field(min_length=1)
    k_rs: float = Field(gt=1)
    require_n_minus_1: Literal[True]
    station_fixed_cost_wan: Nonnegative
    station_capacity_cost_wan_per_mva: Nonnegative
    dccb_cost_wan_per_feeder: Nonnegative
    conv_c0: Nonnegative
    conv_c1: Nonnegative
    conv_c2: Nonnegative
    life_years: int = Field(ge=1)
    om_rate: Nonnegative


class HybridRules(BaseModel):
    cutoffs: list[Fraction] = Field(min_length=1)
    min_parcel_dc_mw: Positive
    neighborhood_m: Positive
    cluster_m: Positive
    min_subnet_mw: Positive
    min_ac_mw: Positive
    small_cluster_dc_mw: Positive
    lead_area_fraction: Fraction
    min_area_km2: Positive
    dedicated_min_mw: Positive
    local_tools_factor: Literal[0.0]
    g1_barrier_area_m2: Positive


class PVDCDefaults(BaseModel):
    eta_pv_inverter: Fraction
    eta_ac_rectifier: Fraction
    eta_dc_dcdc: Fraction
    pv_inverter_cost_diff_wan_per_mw_yr: Nonnegative

    @model_validator(mode="after")
    def validate_efficiencies(self):
        if self.eta_dc_dcdc < self.eta_pv_inverter * self.eta_ac_rectifier:
            raise ValueError("直流转换链效率须满足光储降损模型的非负节余条件")
        return self


class WhiteboxDefaults(BaseModel):
    scenario_factors: dict[Scenario, Positive]
    cooling_ac_share: float = Field(gt=0, lt=1)
    fire_far_ot_alpha: Fraction
    fire_far_cap: Fraction


class DecisionDefaults(BaseModel):
    t1_min_penetration: Fraction
    experience_threshold: Fraction
    gray_zone_fraction: Fraction
    breakeven_min_scale: Positive
    breakeven_max_scale: Positive


class MixComponent(BaseModel):
    code: str
    share: Positive


class ParcelInput(BaseModel):
    id: str = Field(min_length=1)
    land_code: str = Field(min_length=1)
    land_name: str = ""
    zone_id: str | None = None
    geometry: AreaGeometry | None = None
    area_m2: Nonnegative | None = None
    custom_total_load_kw: Nonnegative | None = None
    total_load_kw: Nonnegative | None = None
    load_density_mw_km2: Nonnegative | None = None
    load_density_kw_m2: Nonnegative | None = None
    load_density_w_m2: Nonnegative | None = None
    custom_dc_penetration: Fraction | dict[Horizon, Fraction] | None = None
    mix_components: list[MixComponent] = Field(default_factory=list)


class PartResult(BaseModel):
    code: str
    share: Fraction
    effective_share: Fraction
    weights: Vector
    alpha: Vector
    model_penetration: Fraction
    load_factor: Fraction
    total_load_mw: Nonnegative
    dc_load_mw: Nonnegative


class ParcelResult(BaseModel):
    id: str
    code: str
    name: str
    zone_id: str | None = None
    geometry: AreaGeometry | None = None
    area_m2: Nonnegative
    density_mw_km2: Nonnegative
    original_load_mw: Nonnegative = 0
    total_load_mw: Nonnegative = 0
    dc_load_mw: Nonnegative = 0
    dc_penetration: Fraction | None = None
    model_penetration: Fraction | None = None
    load_source: Literal["manual", "platform_load", "platform_density", "catalog_density", "excluded", "zone_mean"]
    status: Status | Literal["unknown"]
    low_load_base_warning: bool = False
    is_void_barrier: bool = False
    land_cost_factor: Positive = 1
    reliability_level: ReliabilityLevel = "normal"
    laying_mode: LayingMode = "cable"
    parts: list[PartResult] = Field(default_factory=list)
    cooling_removed_mw: Nonnegative = 0
    cooling_received_mw: Nonnegative = 0
    cooling_unassigned_mw: Nonnegative = 0
    allocation_fraction: Fraction = 1


class GridInput(BaseModel):
    zone_id: str = Field(min_length=1)
    zone_name: str | None = None
    geometry: AreaGeometry | None = None
    display_geometry: AreaGeometry | None = None
    area_km2: Positive | None = None
    planning_nature: PlanningNature = "new"
    coincidence_factor: float | None = Field(None, ge=.5, le=1)
    laying_mode: LayingMode | None = None
    cable_ratio: Fraction | None = None
    land_cost_factor: Positive | None = None
    reliability_level: ReliabilityLevel | None = None
    gamma_pv: float | None = Field(None, ge=0, le=.5)


class SubZoneInput(GridInput):
    area_km2: Positive
    peak_load_mw: Nonnegative
    dc_penetration: Fraction = 0
    horizons: dict[Horizon, ManualHorizonInput] = Field(default_factory=dict)
    parcels: list[ParcelResult] = Field(default_factory=list)

    @property
    def load_density_mw_per_km2(self) -> float:
        return self.peak_load_mw / self.area_km2


class ManualHorizonInput(BaseModel):
    peak_load_mw: Nonnegative | None = None
    dc_penetration: Fraction | None = None


class DistanceEdge(BaseModel):
    from_id: str
    to_id: str
    distance_m: Nonnegative
    coordinates_m: tuple[XY, XY]
    coordinates_lonlat: tuple[XY, XY]
    kind: Literal["mst", "lead", "inter_zone"] = "mst"


class ZoneLinkSpec(BaseModel):
    from_zone_id: str
    to_zone_id: str
    void_distance_km: Nonnegative
    mutual_support_ratio: Fraction | None = None
    geometry: DistanceEdge | None = None


class PlanningRequest(BaseModel):
    project_name: str = "区域交直流电压等级序列规划"
    zones: list[SubZoneInput] = Field(default_factory=list)
    grids: list[GridInput] = Field(default_factory=list)
    parcels: list[ParcelInput] = Field(default_factory=list)
    zone_links: list[ZoneLinkSpec] = Field(default_factory=list)
    candidate_sequence_ids: list[str] | None = Field(None, min_length=1)
    perspective: Perspective = "social_total_wan_yr"
    density_preset: DensityPreset = "v8_high_intensity"
    scenario: Scenario = "baseline"
    district_cooling: bool = False
    h6_policy: Literal["exclude", "zone_mean"] = "exclude"
    coincidence_factor: float = Field(1, ge=.5, le=1)
    gamma_pv: float = Field(0, ge=0, le=.5)
    geometry_shape: GeometryShape = "hexagon"
    discount_rate: float | None = Field(None, ge=0, lt=.5)
    electricity_price_yuan_per_kwh: Positive | None = None
    t_max_hours: float | None = Field(None, gt=0, le=8760)
    dc_converter_cost_scale: float | None = Field(None, ge=.20, le=2)
    include_reliability_cost: bool = True
    kq_override: float | None = Field(None, ge=1)
    kc_override: float | None = Field(None, ge=1)
    include_breakeven: bool = True

    @model_validator(mode="after")
    def validate_inputs(self):
        if not (self.zones or self.grids or self.parcels):
            raise ValueError("至少提供一个片区、网格或地块")
        ids = [z.zone_id for z in (*self.zones, *self.grids)]
        if len(ids) != len(set(ids)):
            raise ValueError("片区和网格 ID 必须唯一")
        if len({p.id for p in self.parcels}) != len(self.parcels):
            raise ValueError("地块 ID 必须唯一")
        seen = set()
        for edge in self.zone_links:
            pair = frozenset((edge.from_zone_id, edge.to_zone_id))
            if len(pair) != 2 or pair in seen or (ids and not pair.issubset(ids)):
                raise ValueError("联络边重复、连接自身或引用未知片区")
            seen.add(pair)
        if self.candidate_sequence_ids is not None:
            candidates = self.candidate_sequence_ids
            if len(candidates) != len(set(candidates)) or set(candidates) - {*PURE_SEQUENCE_IDS, HYBRID}:
                raise ValueError("候选序列重复或未知")
        return self


class KnowledgeBase(BaseModel):
    metadata: dict[str, str]
    macro_defaults: MacroDefaults
    conductor_library: dict[str, dict[Literal["cable", "overhead"], list[ConductorSpec]]]
    sequences: list[VoltageSequenceSpec]
    terminal_interface: TerminalInterfaceDefaults
    inter_zone_defaults: InterZoneDefaults
    mix_penalty_defaults: MixPenaltyDefaults
    existing_retrofit_defaults: ExistingRetrofitDefaults
    code_aliases: dict[str, str]
    prototypes: dict[str, PrototypeSpec]
    mixed_groups: dict[str, list[str]]
    landuses: dict[str, LandUseSpec]
    point_dc_defaults: PointDCDefaults
    hybrid_vsc_defaults: HybridVscDefaults
    hybrid_rules: HybridRules
    pv_dc_defaults: PVDCDefaults
    whitebox_defaults: WhiteboxDefaults
    decision_defaults: DecisionDefaults
    benchmark: PlanningRequest

    @model_validator(mode="after")
    def validate_references(self):
        if len(self.landuses) != 63 or set(self.prototypes) != {str(i) for i in range(1, 32)}:
            raise ValueError("须完整包含 63 类用地和 31 组单一原型")
        mixed = [code for group in self.mixed_groups.values() for code in group]
        if len(self.mixed_groups) != 8 or Counter(mixed) != Counter([c for c, v in self.landuses.items() if v.parts]):
            raise ValueError("混合用地分组缺失或重复")
        for code, entry in self.landuses.items():
            if entry.prototype and (entry.prototype not in self.prototypes
                                    or entry.status != self.prototypes[entry.prototype].status):
                raise ValueError(f"用地原型引用或状态错误: {code}")
            if entry.parts and any(part not in self.landuses or not self.landuses[part].prototype for part in entry.parts):
                raise ValueError(f"混合用地组成错误: {code}")
        if len(self.code_aliases) < 80 or set(self.code_aliases.values()) - self.landuses.keys():
            raise ValueError("用地别名未完整映射到用地库")
        if Counter(s.sequence_id for s in self.sequences) != Counter(PURE_SEQUENCE_IDS):
            raise ValueError("纯制式序列库须包含五条规定序列")
        if set(self.conductor_library) != {
            "AC_10kV", "AC_20kV", "AC_35kV", "AC_04kV",
            "DC_20kV_LL", "DC_40kV_LL", "DC_3kV_LL", "DC_075kV_LL",
        } or any(not group.get("cable") for group in self.conductor_library.values()):
            raise ValueError("须完整包含八组导线，并为每组配置电缆")
        for seq in self.sequences:
            if sorted(layer.layer_index for layer in seq.layers) != list(range(1, len(seq.layers) + 1)):
                raise ValueError(f"序列分层编号不连续: {seq.sequence_id}")
            if any(layer.conductor_group not in self.conductor_library or layer.system_type != seq.system_type for layer in seq.layers):
                raise ValueError(f"序列分层制式或导线组错误: {seq.sequence_id}")
        if set(self.whitebox_defaults.scenario_factors) != {"conservative", "baseline", "optimistic"}:
            raise ValueError("三档情景系数须完整")
        if set(self.macro_defaults.voll_yuan_per_kwh_by_reliability) != {"normal", "high", "precision"}:
            raise ValueError("可靠性等级 VOLL 参数须完整")
        if self.decision_defaults.breakeven_min_scale >= self.decision_defaults.breakeven_max_scale:
            raise ValueError("平价反算区间错误")
        return self

    def sequence(self, sequence_id: str) -> VoltageSequenceSpec:
        return next(s for s in self.sequences if s.sequence_id == sequence_id)

    def cost_scale(self, request: PlanningRequest) -> float:
        return request.dc_converter_cost_scale or self.macro_defaults.dc_converter_cost_scale_default

    def discount(self, request: PlanningRequest) -> float:
        return self.macro_defaults.discount_rate if request.discount_rate is None else request.discount_rate


class CostBreakdown6D(BaseModel):
    substation_capex_wan_yr: float
    line_capex_wan_yr: float
    annual_om_wan_yr: float
    loss_and_reliability_wan_yr: float
    interface_and_interzone_wan_yr: float
    mix_penalty_wan_yr: float

    @computed_field
    @property
    def total_wan_yr(self) -> float:
        return fsum(getattr(self, key) for key in type(self).model_fields)


class AnnualCostComponents(BaseModel):
    station_wan_yr: Nonnegative = 0
    line_wan_yr: Nonnegative = 0
    om_wan_yr: Nonnegative = 0
    loss_wan_yr: Nonnegative = 0
    reliability_wan_yr: Nonnegative = 0
    interface_wan_yr: Nonnegative = 0
    retrofit_wan_yr: Nonnegative = 0
    inter_zone_wan_yr: Nonnegative = 0
    mix_penalty_wan_yr: Nonnegative = 0
    pv_loss_wan_yr: float = Field(0, le=0)
    pv_inverter_wan_yr: float = Field(0, le=0)

    @computed_field
    @property
    def total_wan_yr(self) -> float:
        return fsum(getattr(self, key) for key in type(self).model_fields)

    @computed_field
    @property
    def breakdown_6d(self) -> CostBreakdown6D:
        return CostBreakdown6D(
            substation_capex_wan_yr=self.station_wan_yr, line_capex_wan_yr=self.line_wan_yr,
            annual_om_wan_yr=self.om_wan_yr,
            loss_and_reliability_wan_yr=fsum((self.loss_wan_yr, self.reliability_wan_yr)),
            interface_and_interzone_wan_yr=fsum((
                self.interface_wan_yr, self.inter_zone_wan_yr, self.retrofit_wan_yr,
                self.pv_loss_wan_yr, self.pv_inverter_wan_yr,
            )),
            mix_penalty_wan_yr=self.mix_penalty_wan_yr,
        )

    @model_validator(mode="after")
    def check_conservation(self):
        if not isclose(self.total_wan_yr, self.breakdown_6d.total_wan_yr, rel_tol=1e-12, abs_tol=1e-9):
            raise ValueError("六维费用分项与总年费不守恒")
        return self


class TriplePerspectiveCost(BaseModel):
    social: AnnualCostComponents

    def components(self, perspective: Perspective) -> AnnualCostComponents:
        if perspective == "social_total_wan_yr":
            return self.social
        excluded = dict(interface_wan_yr=0, pv_loss_wan_yr=0, pv_inverter_wan_yr=0)
        if perspective == "utility_financial_wan_yr":
            excluded["reliability_wan_yr"] = 0
        return self.social.model_copy(update=excluded)

    @computed_field
    @property
    def utility_with_rel(self) -> AnnualCostComponents:
        return self.components("utility_with_rel_wan_yr")

    @computed_field
    @property
    def utility_financial(self) -> AnnualCostComponents:
        return self.components("utility_financial_wan_yr")

    @computed_field
    @property
    def social_total_wan_yr(self) -> float:
        return self.social.total_wan_yr

    @computed_field
    @property
    def utility_with_rel_wan_yr(self) -> float:
        return self.utility_with_rel.total_wan_yr

    @computed_field
    @property
    def utility_financial_wan_yr(self) -> float:
        return self.utility_financial.total_wan_yr


class TrunkDetail(BaseModel):
    length_km: Nonnegative = 0
    circuits: int = Field(0, ge=0)
    section_mm2: int | None = None
    peak_loss_mw: Nonnegative = 0
    voltage_drop_pct: Nonnegative = 0
    feeder_power_mw: Nonnegative = 0
    feeder_limit_mw: Nonnegative = 0
    investment_wan: Nonnegative = 0
    capex_wan_yr: Nonnegative = 0
    om_wan_yr: Nonnegative = 0
    loss_wan_yr: Nonnegative = 0
    audits: list[ConstraintAuditItem] = Field(default_factory=list)


HybridMode = Literal["shared_110kv", "dedicated_110kv"]


class HybridSplitDetail(BaseModel):
    mode: HybridMode
    ac_backbone_sequence_id: str
    cutoff: Fraction
    dc_parcel_ids: list[str]
    ac_parcel_ids: list[str]
    cluster_parcel_ids: list[list[str]]
    a_dc_km2: Positive
    a_ac_km2: Positive
    p_dc_sub_mw: Positive
    p_ac_sub_mw: Positive
    lambda_dc_sub: Literal[1.0]
    lambda_ac_sub: Fraction
    hub_coordinates_m: XY
    hub_coordinates_lonlat: XY
    projection_origin_lonlat: XY
    mst_edges: list[DistanceEdge]
    lead_edge: DistanceEdge | None = None
    l_mst_km: Nonnegative
    l_lead_km: Nonnegative
    trunk: TrunkDetail
    p_dc_mv_mw: Positive
    p_vsc_out_mw: Positive
    p_ac_110kv: Positive
    p_dc_110kv: Positive
    p_110_total: Positive
    vsc_capacity_mva: Positive
    local_mix_wan_yr: Nonnegative

    @model_validator(mode="after")
    def station_conservation(self):
        if not isclose(self.p_110_total, self.p_ac_110kv + self.p_dc_110kv, rel_tol=0, abs_tol=1e-8):
            raise ValueError("混联 110kV 侧总受电功率不守恒")
        return self


class ZoneSequenceResult(BaseModel):
    zone_id: str
    sequence_id: str
    sequence_name: str
    system_type: Literal["AC", "DC", "HYBRID"]
    dominant_standard: str
    costs: TriplePerspectiveCost | None = None
    layers: list[LayerSolution] = Field(default_factory=list)
    hybrid_split: HybridSplitDetail | None = None
    feasible: bool
    failed_reasons: list[str] = Field(default_factory=list)
    traces: list[FormulaTraceItem] = Field(default_factory=list)
    total_equip_investment_wan: Nonnegative = 0
    sub_investment_wan: Nonnegative = 0.0
    line_investment_wan: Nonnegative = 0.0
    upstream_load_mw: Nonnegative = 0


class DecisionReason(BaseModel):
    code: str
    message: str


class TierDecision(BaseModel):
    tier: Literal["T0", "T1", "T2", "T3"] | None
    perspective: Perspective
    best_sequence_id: str | None
    hybrid_mode: HybridMode | None = None
    is_gray_zone: bool
    dc_advantage_pct: float | None = None
    industry_threshold_conflict: bool = False
    reasons: list[DecisionReason] = Field(default_factory=list)


class PointDCCostComparison(BaseModel):
    ac_cost_wan_yr: Nonnegative
    point_dc_cost_wan_yr: float
    saving_wan_yr: float
    saving_pct: float
    recommended: bool
    breakeven_dc_cost_scale: Nonnegative | None = None


class PointDCEquipment(BaseModel):
    unit_group_count: int = Field(ge=1)
    units_per_group: int = Field(ge=1)
    unit_capacity_mva: Positive

    @computed_field
    @property
    def installed_capacity_mva(self) -> float:
        return self.unit_group_count * self.units_per_group * self.unit_capacity_mva


class PointDCRecommendation(BaseModel):
    parcel_id: str
    zone_id: str
    code: str
    name: str
    area_m2: Nonnegative
    total_load_mw: Positive
    dc_load_mw: Positive
    dc_penetration: Fraction
    geometry: AreaGeometry | None = None
    center_lonlat: XY | None = None
    costs_by_perspective: dict[Perspective, PointDCCostComparison]
    ac_equipment: PointDCEquipment
    point_dc_equipment: PointDCEquipment
    reason: str
    delta_station_wan_yr: float = 0
    delta_om_wan_yr: float = 0
    delta_loss_wan_yr: float = 0
    delta_interface_wan_yr: float = 0
    delta_pv_loss_wan_yr: float = 0
    delta_pv_inverter_wan_yr: float = 0
    delta_equip_investment_wan: float = 0


class SingleZoneResult(BaseModel):
    zone: SubZoneInput
    perspective: Perspective
    candidates: dict[str, ZoneSequenceResult]
    candidates_by_perspective: dict[Perspective, dict[str, ZoneSequenceResult]]
    decisions: dict[Perspective, TierDecision]
    breakeven_dc_cost_scale: dict[Perspective, float | None] = Field(default_factory=dict)
    point_dc_recommendations: list[PointDCRecommendation] = Field(default_factory=list)


class MixPenaltyBreakdown(BaseModel):
    dominant_standard: str | None
    minor_standards: list[str]
    spare_wan_yr: Nonnegative = 0
    om_wan_yr: Nonnegative = 0
    boundary_wan_yr: Nonnegative = 0
    boundary_reliability_wan_yr: Nonnegative = 0
    traces: list[FormulaTraceItem] = Field(default_factory=list)

    @computed_field
    @property
    def total_wan_yr(self) -> float:
        return fsum((self.spare_wan_yr, self.om_wan_yr, self.boundary_wan_yr, self.boundary_reliability_wan_yr))


class NetworkPlanResult(BaseModel):
    sequence_id: str | None
    zone_sequence_map: dict[str, str]
    link_results: list[InterZoneLinkResult]
    mix_penalty: MixPenaltyBreakdown
    costs: TriplePerspectiveCost
    static_total_investment_wan: Nonnegative = 0.0
    static_station_investment_wan: Nonnegative = 0.0
    static_line_investment_wan: Nonnegative = 0.0
    static_interzone_investment_wan: Nonnegative = 0.0
    point_dc_count: int = 0
    point_dc_saving_wan_yr: float = 0.0


class MultiZoneComparisonResult(BaseModel):
    horizon: Horizon
    perspective: Perspective
    zones: dict[str, SingleZoneResult]
    links: list[ZoneLinkSpec]
    unified_rankings: list[NetworkPlanResult]
    unified_rankings_by_perspective: dict[Perspective, list[NetworkPlanResult]] = Field(default_factory=dict)
    best_unified: dict[Perspective, NetworkPlanResult | None]
    best_partitioned: dict[Perspective, NetworkPlanResult | None]
    point_dc_combined_plan: dict[Perspective, NetworkPlanResult | None] = Field(default_factory=dict)
    recommended_mode: dict[Perspective, Literal["unified", "partitioned"] | None]
    decisions: dict[Perspective, TierDecision]
    total_area_km2: Nonnegative
    total_load_mw: Nonnegative
    dc_penetration: Fraction
    unassigned_parcels: list[ParcelResult] = Field(default_factory=list)
    point_dc_recommendations: list[PointDCRecommendation] = Field(default_factory=list)


class EvaluationResult(BaseModel):
    project_name: str
    perspective: Perspective
    near: MultiZoneComparisonResult
    far: MultiZoneComparisonResult


class Sensitivity1DPoint(BaseModel):
    load_density_mw_km2: Nonnegative
    costs_by_sequence_wan_km2_yr: dict[str, float | None]
    best_sequence_id: str | None


class Sensitivity1DResult(BaseModel):
    perspective: Perspective
    dc_penetration: Fraction
    laying_mode: LayingMode
    points: list[Sensitivity1DPoint]
    dc_converter_cost_scale: float | None = None


SensitivityYAxis = Literal["dc_penetration", "dc_converter_cost_scale"]


class Sensitivity2DResult(BaseModel):
    perspective: Perspective
    load_densities: list[Nonnegative]
    dc_penetrations: list[Fraction]
    best_sequence_grid: list[list[str | None]]
    best_system_grid: list[list[str | None]]
    dc_advantage_pct_grid: list[list[float | None]]
    y_axis: SensitivityYAxis = "dc_penetration"
    y_values: list[float] = Field(default_factory=list)
    dc_converter_cost_scales: list[float] = Field(default_factory=list)
