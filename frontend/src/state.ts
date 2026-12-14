import { computed, ref, shallowRef } from 'vue'
import type { Evaluation, Horizon, Nature, ParcelInput, Perspective, PlanningRequest, Settings, Spec, Zone } from './types'

export function snapshot<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

export function withNature(request: PlanningRequest, nature: Nature): PlanningRequest {
  const named = new Set(request.parcels?.flatMap(parcel => parcel.zone_id ? [parcel.zone_id] : []))
  const grids: PlanningRequest['grids'] = request.grids?.length || request.zones?.length || !request.parcels?.length ? request.grids
    : (named.size ? [...named] : ['default']).map(zone_id => ({ zone_id }))
  return {
    ...request,
    zones: request.zones?.map(zone => ({ ...zone, planning_nature: nature })),
    grids: grids?.map(grid => ({ ...grid, planning_nature: nature })),
  }
}

export type SettingsSpec = Pick<Spec, 'benchmark' | 'macro_defaults' | 'sequence_catalog'>

export const pearlRiverDeltaSequenceIds = ['AC_110_10_04', 'AC_110_20_04', 'DC_10_0375', 'DC_20_15_0375', 'HYBRID_AC_DC'] as const

export function settingsValues(spec: SettingsSpec, request?: PlanningRequest): Settings {
  const baseline = spec.benchmark
  const macro = spec.macro_defaults
  const selected = request?.candidate_sequence_ids
  const allSelected = selected?.length === spec.sequence_catalog.length
    && spec.sequence_catalog.every(row => selected.includes(row.sequence_id))
  return {
    scenario: request?.scenario ?? baseline.scenario,
    density_preset: request?.density_preset ?? baseline.density_preset,
    h6_policy: request?.h6_policy ?? baseline.h6_policy,
    gamma_pv: request?.gamma_pv ?? baseline.gamma_pv,
    coincidence_factor: request?.coincidence_factor ?? baseline.coincidence_factor,
    district_cooling: request?.district_cooling ?? baseline.district_cooling,
    dc_converter_cost_scale: request?.dc_converter_cost_scale ?? macro.dc_converter_cost_scale_default,
    electricity_price_yuan_per_kwh: request?.electricity_price_yuan_per_kwh ?? macro.electricity_price_yuan_per_kwh,
    discount_rate: request?.discount_rate ?? macro.discount_rate,
    candidate_sequence_ids: selected?.length && !allSelected ? [...selected] : null,
  }
}

export function planningNature(request: PlanningRequest): Nature | 'source' {
  const natures = new Set([...(request.zones ?? []), ...(request.grids ?? [])].map(row => row.planning_nature ?? 'new'))
  return natures.size > 1 ? 'source' : natures.has('existing') ? 'existing' : 'new'
}

export function settingsChanged(spec: SettingsSpec, request: PlanningRequest) {
  const defaults = settingsValues(spec)
  const current = settingsValues(spec, request)
  return (Object.keys(defaults) as (keyof Settings)[]).some(key => current[key] !== defaults[key])
    || [...(request.zones ?? []), ...(request.grids ?? [])].some(row => row.planning_nature === 'existing')
}

export function overrideParcel(request: PlanningRequest, id: string, kw: number | null, fraction: ParcelInput['custom_dc_penetration']) {
  const current = request.parcels?.find(parcel => parcel.id === id)
  if (!current) throw new Error('当前数据源没有可覆写的原始地块。')
  const updated: ParcelInput = { ...current, custom_total_load_kw: kw, custom_dc_penetration: fraction }
  return { ...request, parcels: request.parcels?.map(parcel => parcel.id === id ? updated : parcel) }
}

export function manualValue(zone: Zone, period: Horizon, key: 'peak_load_mw' | 'dc_penetration') {
  return zone.horizons?.[period]?.[key] ?? zone[key]
}

export function removeZone(request: PlanningRequest, id: string) {
  request.zones = request.zones?.filter(zone => zone.zone_id !== id)
  request.zone_links = request.zone_links?.filter(link => link.from_zone_id !== id && link.to_zone_id !== id)
}

export function createWorkbench(evaluate: (request: PlanningRequest) => Promise<Evaluation>) {
  const analysis = shallowRef<{ request: PlanningRequest; result: Evaluation }>()
  const pending = ref(false)
  const horizon = ref<Horizon>('far')
  const perspective = ref<Perspective>('social_total_wan_yr')
  const zoneId = ref('')
  const period = computed(() => analysis.value?.result[horizon.value])
  let revision = 0

  async function run(input: PlanningRequest) {
    const current = ++revision
    const request = snapshot(input)
    pending.value = true
    try {
      const result = await evaluate(request)
      if (current !== revision) return false
      analysis.value = { request, result }
      const zones = result[horizon.value].zones
      if (!Object.hasOwn(zones, zoneId.value)) zoneId.value = Object.keys(zones)[0] ?? ''
      return true
    } catch (error) {
      if (current === revision) throw error
      return false
    } finally {
      if (current === revision) pending.value = false
    }
  }
  return { analysis, pending, horizon, perspective, zoneId, period, run }
}
