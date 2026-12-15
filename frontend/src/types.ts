export type XY = [number, number]
export type Area = { type: 'Polygon'; coordinates: XY[][] } | { type: 'MultiPolygon'; coordinates: XY[][][] }
export type Horizon = 'near' | 'far'
export type Perspective = 'social_total_wan_yr' | 'utility_with_rel_wan_yr' | 'utility_financial_wan_yr'
export type Tier = 'T0' | 'T1' | 'T2' | 'T3'
export type Nature = 'new' | 'existing'
export type Laying = 'cable' | 'overhead' | 'mixed'
export type ViewMode = 'recommendation' | 'heat' | 'parcels'
export type HybridMode = 'shared_110kv' | 'dedicated_110kv'
export type Settings = {
  perspective?: Perspective
  density_preset?: 'v8_high_intensity' | 'gb50293_ev_adjusted' | 'gb50293_raw'
  scenario?: 'conservative' | 'baseline' | 'optimistic'
  district_cooling?: boolean
  h6_policy?: 'exclude' | 'zone_mean'
  coincidence_factor?: number
  gamma_pv?: number
  discount_rate?: number | null
  electricity_price_yuan_per_kwh?: number | null
  dc_converter_cost_scale?: number | null
  candidate_sequence_ids?: string[] | null
}
export interface Grid {
  zone_id: string
  zone_name?: string | null
  geometry?: Area | null
  display_geometry?: Area | null
  area_km2?: number | null
  planning_nature?: Nature
  laying_mode?: Laying | null
  land_cost_factor?: number | null
  cable_ratio?: number | null
  coincidence_factor?: number | null
  gamma_pv?: number | null
  reliability_level?: 'normal' | 'high' | 'precision' | null
}
export interface ManualValues { peak_load_mw?: number | null; dc_penetration?: number | null }
export interface Zone extends Grid {
  area_km2: number
  peak_load_mw: number
  dc_penetration: number
  horizons?: Partial<Record<Horizon, ManualValues>>
  parcels?: Parcel[]
}
export interface ParcelInput {
  id: string
  land_code: string
  zone_id?: string | null
  geometry?: Area | null
  custom_total_load_kw?: number | null
  custom_dc_penetration?: number | Partial<Record<Horizon, number>> | null
}
export interface Link {
  from_zone_id: string
  to_zone_id: string
  void_distance_km: number
  mutual_support_ratio?: number | null
}
export interface PlanningRequest extends Settings {
  project_name?: string
  zones?: Zone[]
  grids?: Grid[]
  parcels?: ParcelInput[]
  zone_links?: Link[]
}
export interface Part {
  code: string
  share: number
  effective_share: number
  weights: Record<string, number>
  alpha: Record<string, number>
  model_penetration: number
  load_factor: number
  total_load_mw: number
  dc_load_mw: number
}
export interface Parcel {
  id: string
  code: string
  name: string
  zone_id?: string | null
  geometry?: Area | null
  area_m2: number
  density_mw_km2: number
  original_load_mw: number
  total_load_mw: number
  dc_load_mw: number
  dc_penetration: number | null
  model_penetration: number | null
  status: 'active' | 'zero' | 'excluded' | 'pending' | 'unknown'
  load_source: string
  low_load_base_warning: boolean
  allocation_fraction: number
  cooling_removed_mw: number
  cooling_received_mw: number
  cooling_unassigned_mw: number
  parts: Part[]
}
export interface Decision {
  tier: Tier | null
  best_sequence_id: string | null
  hybrid_mode: HybridMode | null
  is_gray_zone: boolean
  dc_advantage_pct: number | null
  industry_threshold_conflict: boolean
  reasons: { code: string; message: string }[]
}
export interface Ledger {
  breakdown_6d: Record<string, number>
  total_wan_yr: number
  pv_loss_wan_yr: number
  pv_inverter_wan_yr: number
}
export type Costs = Record<Perspective, number> & {
  social: Ledger; utility_with_rel: Ledger; utility_financial: Ledger
}
export interface Trace { step_name: string; formula: string; substituted: string; result_value: number; unit: string }
export interface Audit {
  rule_name: string; actual_value: number; comparator: string; limit_value: number; unit: string; passed: boolean; note: string
}
export interface Layer {
  layer_name: string; voltage_label: string; input_load_mw: number; station_load_mw: number
  station_count: number; installed_capacity_mva: number; feeders_per_station: number; selected_section_mm2: number
  line_length_km: number; actual_voltage_drop_pct: number
  station_groups: { station_count: number; unit_count_per_station: number; unit_capacity_mva: number }[]
  traces: Trace[]; audits: Audit[]
}
export interface DistanceEdge {
  from_id: string; to_id: string; kind: 'mst' | 'lead' | 'inter_zone'
  coordinates_m: [XY, XY]; coordinates_lonlat: [XY, XY]; distance_m: number
}
export interface Hybrid {
  mode: HybridMode
  ac_backbone_sequence_id: string
  cutoff: number
  dc_parcel_ids: string[]
  ac_parcel_ids: string[]
  cluster_parcel_ids: string[][]
  p_dc_sub_mw: number
  p_ac_sub_mw: number
  a_dc_km2: number
  a_ac_km2: number
  lambda_dc_sub: 1
  lambda_ac_sub: number
  hub_coordinates_m: XY
  hub_coordinates_lonlat: XY
  projection_origin_lonlat: XY
  mst_edges: DistanceEdge[]
  lead_edge: DistanceEdge | null
  l_mst_km: number
  l_lead_km: number
  p_dc_mv_mw: number
  p_vsc_out_mw: number
  p_ac_110kv: number
  p_dc_110kv: number
  p_110_total: number
  local_mix_wan_yr: number
  vsc_capacity_mva: number
  trunk: {
    length_km: number; circuits: number; section_mm2: number | null; voltage_drop_pct: number; audits: Audit[]
    peak_loss_mw: number; feeder_power_mw: number; feeder_limit_mw: number; investment_wan: number
    capex_wan_yr: number; om_wan_yr: number; loss_wan_yr: number
  }
}
export interface PointDCCostComparison {
  ac_cost_wan_yr: number
  point_dc_cost_wan_yr: number
  saving_wan_yr: number
  saving_pct: number
  recommended: boolean
  breakeven_dc_cost_scale: number | null
}
export interface PointDCEquipment {
  unit_group_count: number
  units_per_group: number
  unit_capacity_mva: number
  installed_capacity_mva: number
}
export interface PointDCRecommendation {
  parcel_id: string
  zone_id: string
  code: string
  name: string
  area_m2: number
  total_load_mw: number
  dc_load_mw: number
  dc_penetration: number
  geometry: Area | null
  center_lonlat: XY | null
  costs_by_perspective: Record<Perspective, PointDCCostComparison>
  ac_equipment: PointDCEquipment
  point_dc_equipment: PointDCEquipment
  reason: string
  delta_station_wan_yr?: number
  delta_om_wan_yr?: number
  delta_loss_wan_yr?: number
  delta_interface_wan_yr?: number
  delta_pv_loss_wan_yr?: number
  delta_pv_inverter_wan_yr?: number
  delta_equip_investment_wan?: number
}
export interface Candidate {
  sequence_id: string; feasible: boolean; costs: Costs | null; layers: Layer[]; hybrid_split: Hybrid | null
  failed_reasons: string[]; traces: Trace[]
}
export interface ZoneResult {
  point_dc_recommendations: PointDCRecommendation[]
  zone: Zone
  candidates_by_perspective: Record<Perspective, Record<string, Candidate>>
  decisions: Record<Perspective, Decision>
  breakeven_dc_cost_scale: Partial<Record<Perspective, number | null>>
}
export interface NetworkPlan {
  sequence_id: string | null
  zone_sequence_map: Record<string, string>
  link_results: (Link & { effective_length_km: number; circuits: number; tie_voltage_kv: number; annual_cost_wan_yr: number; traces: Trace[] })[]
  mix_penalty: {
    total_wan_yr: number; traces: Trace[]
    spare_wan_yr?: number; om_wan_yr?: number; boundary_wan_yr?: number; boundary_reliability_wan_yr?: number
  }
  costs: Costs
  static_total_investment_wan?: number
  static_station_investment_wan?: number
  static_line_investment_wan?: number
  static_interzone_investment_wan?: number
  point_dc_count?: number
  point_dc_saving_wan_yr?: number
}
export interface Period {
  point_dc_recommendations: PointDCRecommendation[]
  zones: Record<string, ZoneResult>
  total_area_km2: number
  total_load_mw: number
  dc_penetration: number
  unassigned_parcels: Parcel[]
  decisions: Record<Perspective, Decision>
  unified_rankings: NetworkPlan[]
  unified_rankings_by_perspective?: Record<Perspective, NetworkPlan[]>
  best_unified: Record<Perspective, NetworkPlan | null>
  best_partitioned: Record<Perspective, NetworkPlan | null>
  point_dc_combined_plan?: Partial<Record<Perspective, NetworkPlan | null>>
  recommended_mode: Record<Perspective, 'unified' | 'partitioned' | null>
}
export interface Evaluation { project_name: string; near: Period; far: Period; perspective: Perspective }
export interface Spec {
  metadata: Record<string, string>
  benchmark: PlanningRequest
  platform_demo: unknown
  plan_defaults: { anchor: XY; opacity: number }
  macro_defaults: { discount_rate: number; electricity_price_yuan_per_kwh: number; dc_converter_cost_scale_default: number }
  decision_defaults: { experience_threshold: number; gray_zone_fraction: number }
  inter_zone_defaults: { mutual_support_ratio: number }
  sequence_catalog: { sequence_id: string; name: string; system_type: string }[]
  landuses: Record<string, { name: string }>
}
export interface Preview {
  planning_request: PlanningRequest
  stats: { parcel_count: number; grid_count: number; coverage_ratio: number; area_coverage_ratio: number | null }
  warnings: string[]
}
export type TransformMode = 'affine' | 'homography' | 'tps'
export interface ControlPoint { pixel: XY; geo: XY }
export interface Registration {
  center_lon?: number; center_lat?: number; m_per_pixel?: number; rotation_deg?: number
  width_m?: number; height_m?: number; opacity: number; corners?: XY[]
  transform_mode?: TransformMode; control_points?: ControlPoint[]
}
export interface RasterMapping {
  mapPixelToGeo: (px: XY) => XY; mapGeoToPixel: (geo: XY) => XY
  corners: XY[]; rmseMetres: number; mPerPixel: number
}
export interface Overlay {
  src: string; corners: XY[]; opacity: number; width?: number; height?: number; mapping?: RasterMapping
}
export interface SkeletonMatch {
  initial_overlap_score: number; overlap_score: number; mean_error_m: number | null; corners: XY[]
  registration: Pick<Registration, 'corners' | 'transform_mode'>
  plan_skeleton_geo: XY[][]; reference_skeleton_geo: XY[][]
}
export interface Swatch {
  id?: string; colors?: [number, number, number][]; land_code: string | null; land_name?: string
  label?: string; parcel_count?: number; matched_area_m2?: number
}
export interface Preflight {
  preview_base64: string; width_px: number; height_px: number
  legend: Swatch[]; legend_stats: { total: number; classified: number }
  scale: { m_per_pixel: number | null; source: string; needs_scale_confirm: boolean; pixel_span?: number; actual_meters?: number | null }
  warnings: string[]
  coordinate_system?: string
  registration?: {
    corners: XY[]; opacity?: number; position_source: string
    transform_mode?: TransformMode; control_points?: ControlPoint[] | null; rmse_m?: number
  }
}
export interface PlanResult extends Preflight, Preview {
  llm?: { ok: boolean; classified: number; message?: string }
}
export interface Vision { base_url: string; model: string; api_key: string }
export interface SearchItem { name: string; kind: 'district' | 'place'; coordinate?: XY; boundary?: Area }
export interface Basemap {
  mode: 'offline' | 'proxy' | 'direct' | 'xyz' | 'wms' | 'wmts'
  tk: string; imagery: boolean; url: string; layer: string; matrixSet: string; projection: string
  wmtsStyle: string; wmtsFormat: string; wmtsEncoding: 'KVP' | 'REST'; matrixIds: string; resolutions: string; origin: string
}
export type PhaseYAxis = 'dc_penetration' | 'dc_converter_cost_scale'
export interface Phase {
  load_densities: number[]; dc_penetrations: number[]
  best_sequence_grid: (string | null)[][]; best_system_grid: (string | null)[][]; dc_advantage_pct_grid: (number | null)[][]
  y_axis?: PhaseYAxis; y_values?: number[]; dc_converter_cost_scales?: number[]
}
export interface CurvePoint {
  load_density_mw_km2: number; costs_by_sequence_wan_km2_yr: Record<string, number | null>; best_sequence_id: string | null
}
export interface Sensitivity {
  phase_2d: Phase
  curve_1d: { dc_penetration: number; dc_converter_cost_scale?: number | null; points: CurvePoint[] }
}
