import { clamp, finite, nonnegative } from './config.ts'
import { areaM2, containsPoint, geometryAnchor } from './geometry.ts'
import { CATALOG_BY_CODE, COOLING_CODES, LOW_BASE_CODES, normalizeCode, type CatalogEntry } from './landuseCatalog.ts'
import { LOAD_ITEMS, type AreaGeometry, type FeatureId, type LoadVector, type MixComponent,
  type ParcelFeature, type ParcelFeatureCollection, type PluginConfig, type ZoneFeatureCollection } from './types.ts'

export const LOAD_LABELS = {
  EV: '电动交通充换电', IT: 'IT／通信／牵引', AC: '暖通空调及制冷',
  LT: '照明与小家电', OT: '传统动力及特种负荷',
}

const SCALING = { conservative: .8, baseline: 1, optimistic: 1.2 }
const ZERO: LoadVector = [0, 0, 0, 0, 0]
const EMPTY_MODEL: LoadVector = [0, 0, 0, 0, 100]
const sum = (values: readonly number[]) => values.reduce((total, value) => total + value, 0)
export const whiteBox = (weights: LoadVector, alpha: LoadVector) =>
  LOAD_ITEMS.reduce((total, _, i) => total + weights[i] * alpha[i], 0)

export interface PartResult {
  code: string
  share: number
  weight: LoadVector
  alpha: LoadVector
  modelPenetration: number
  appliedPenetration: number
  loadFactor: number
  effectiveShare: number
  total_load_mw: number
  dc_load_mw: number
}

export interface ParcelResult {
  id: string
  code: string
  name: string
  geometry: AreaGeometry
  area_m2: number
  total_load_mw: number
  dc_load_mw: number
  dc_penetration: number | null
  modelPenetration: number | null
  loadSource: 'density' | 'reported' | 'manual' | 'excluded'
  status: 'active' | 'excluded' | 'zero' | 'pending' | 'unknown'
  density: number
  parts: PartResult[]
  lowLoadBaseWarning: boolean
  overridden: boolean
  coolingRemovedMw: number
  coolingReceivedMw: number
  coolingUnassignedMw: number
}

export const parcelId = (parcel: ParcelFeature, index: number) =>
  String(parcel.id ?? parcel.properties.id ?? `parcel-${index + 1}`)

function mixParts(code: string, entry: CatalogEntry | undefined, custom?: MixComponent[]): MixComponent[] {
  if (custom?.length) {
    return custom.filter(part => part.share > 0).map(part => ({ ...part, code: normalizeCode(part.code) }))
  }
  if (entry?.parts) return entry.parts
  if (code.includes('+')) {
    const codes = code.split('+')
    return codes.map(part => ({ code: part, share: 1 / codes.length }))
  }
  return [{ code, share: 1 }]
}

export function catalogWeights(entry: CatalogEntry): LoadVector {
  if (!entry.parts) return entry.prototype?.weightPct ?? EMPTY_MODEL
  const weights = LOAD_ITEMS.map((_, index) => sum(entry.parts!.map(part =>
    part.share * (CATALOG_BY_CODE.get(part.code)?.prototype?.weightPct[index] ?? 0))))
  return [weights[0], weights[1], weights[2], weights[3], 100 - sum(weights.slice(0, 4))]
}

function partModel(component: MixComponent, config: PluginConfig): PartResult {
  const p = CATALOG_BY_CODE.get(component.code)?.prototype
  let weight = (p?.weightPct.map(value => value / 100) ?? ZERO) as LoadVector
  const base = p?.[config.horizon] ?? ZERO
  const alpha = LOAD_ITEMS.map((key, i) =>
    config.alphaOverrides[config.horizon][key] ??
      (component.code === 'U31' && config.horizon === 'far' && key === 'OT' ? .025 : base[i] / 100)) as unknown as LoadVector
  let loadFactor = 1
  if (config.districtCooling && COOLING_CODES.has(component.code)) {
    // Keep the four non-AC absolute loads. Their combined share becomes 90%.
    loadFactor = (1 - weight[2]) / .9
    weight = weight.map((value, i) => i === 2 ? .10 : value / loadFactor) as unknown as LoadVector
  }
  const active = p?.status === 'active'
  const modelPenetration = active ? whiteBox(weight, alpha) : 0
  const override = config.landuseOverrides[component.code]?.penetration?.[config.horizon]
  const value = active || p?.status === 'pending' ? override ?? modelPenetration : 0
  const appliedPenetration = clamp(value)
  return { code: component.code, share: component.share, weight, alpha, modelPenetration, appliedPenetration,
    loadFactor, effectiveShare: 0, total_load_mw: 0, dc_load_mw: 0 }
}

function densityFor(code: string, config: PluginConfig): number {
  return config.landuseOverrides[code]?.density ?? CATALOG_BY_CODE.get(code)?.density[config.densityPreset] ?? 0
}

function parcelDensity(code: string, parts: MixComponent[], custom: boolean, config: PluginConfig): number {
  const manual = config.landuseOverrides[code]?.density
  if (manual !== undefined) return manual
  const entry = CATALOG_BY_CODE.get(code)
  if (!custom && entry && (!entry.parts || !parts.some(part => config.landuseOverrides[part.code]?.density !== undefined))) {
    return densityFor(code, config)
  }
  return sum(parts.map(part => part.share * densityFor(part.code, config)))
}

export function calculateParcel(feature: ParcelFeature, config: PluginConfig, index = 0): ParcelResult {
  const props = feature.properties
  const id = parcelId(feature, index)
  const code = normalizeCode(props.land_code, props.land_name)
  const entry = CATALOG_BY_CODE.get(code)
  const supplied = Object.hasOwn(config.parcelOverrides, id) ? config.parcelOverrides[id] : {
    custom_dc_penetration: props.custom_dc_penetration ?? props.custom_override?.custom_dc_penetration,
    custom_total_load_kw: props.custom_total_load_kw ?? props.custom_override?.custom_total_load_kw,
  }
  const area = nonnegative(props.area_m2) ? props.area_m2 : areaM2(feature.geometry)
  let status: ParcelResult['status'] = entry?.prototype?.status ?? (entry || props.mix_components?.length ? 'active' : 'unknown')
  const components = mixParts(code, entry, props.mix_components)
  if (status === 'unknown' && components.every(part => CATALOG_BY_CODE.get(part.code)?.prototype)) status = 'active'
  const activeParts = components.filter(part => {
    const state = CATALOG_BY_CODE.get(part.code)?.prototype?.status
    return state === 'active' || (state === 'pending' &&
      config.landuseOverrides[part.code]?.penetration?.[config.horizon] !== undefined)
  })
  const componentsForModel = activeParts.length ? activeParts : components
  const onlyInactive = components.every(part => ['excluded', 'zero'].includes(CATALOG_BY_CODE.get(part.code)?.prototype?.status ?? ''))
  if (status === 'active' && onlyInactive) status = components.every(part =>
    CATALOG_BY_CODE.get(part.code)?.prototype?.status === 'zero') ? 'zero' : 'excluded'
  if (status === 'active' && !activeParts.length) status = 'pending'
  const density = parcelDensity(code, componentsForModel, Boolean(props.mix_components?.length), config)
  const hasManualTotal = nonnegative(supplied.custom_total_load_kw)
  const hasManualPenetration = finite(supplied.custom_dc_penetration)
  const reported = nonnegative(props.total_load_kw)
  const classOverride = config.landuseOverrides[code]?.penetration?.[config.horizon]
  if (status === 'pending' && (hasManualPenetration || classOverride !== undefined)) status = 'active'
  if (status === 'unknown' && hasManualPenetration && (reported || hasManualTotal)) status = 'active'

  const base = {
    id, code, name: props.land_name || entry?.name || code, geometry: feature.geometry, area_m2: area,
    status, density, lowLoadBaseWarning: components.some(part => LOW_BASE_CODES.has(part.code)),
    coolingRemovedMw: 0, coolingReceivedMw: 0, coolingUnassignedMw: 0,
  }
  if (status !== 'active') return {
    ...base, dc_penetration: status === 'zero' ? 0 : null, modelPenetration: null, loadSource: 'excluded',
    parts: [], total_load_mw: 0, dc_load_mw: 0, overridden: false,
  }

  const parts = componentsForModel.map(part => partModel(part, config))
  const factor = sum(parts.map(part => part.share * part.loadFactor)) / sum(parts.map(part => part.share))
  const sourceMw = hasManualTotal ? supplied.custom_total_load_kw! / 1000 : reported ?
    props.total_load_kw! / 1000 : area * density / 1_000_000
  const total = sourceMw * (hasManualTotal ? 1 : factor)
  const adjustedShare = sum(parts.map(part => part.share * part.loadFactor))
  for (const part of parts) part.effectiveShare = part.share * part.loadFactor / adjustedShare
  const model = sum(parts.map(part => part.effectiveShare * part.modelPenetration))
  const weighted = sum(parts.map(part => part.effectiveShare * part.appliedPenetration))
  const useClassOverride = !entry?.prototype && classOverride !== undefined
  const computed = (useClassOverride ? classOverride : weighted) * SCALING[config.scenario]
  const limit = code === 'U31' && config.horizon === 'far' && classOverride === undefined && !hasManualPenetration ? .15 : 1
  const penetration = clamp(hasManualPenetration ? supplied.custom_dc_penetration! : computed, 0, limit)
  for (const part of parts) {
    part.total_load_mw = total * part.effectiveShare
    const apportioned = hasManualPenetration || useClassOverride || !weighted ? penetration :
      part.appliedPenetration * penetration / weighted
    part.dc_load_mw = part.total_load_mw * apportioned
  }
  return {
    ...base, dc_penetration: penetration, modelPenetration: model, total_load_mw: total, dc_load_mw: total * penetration,
    parts, loadSource: hasManualTotal ? 'manual' : reported ? 'reported' : 'density',
    overridden: hasManualTotal || hasManualPenetration, coolingRemovedMw: hasManualTotal ? 0 : sourceMw * (1 - factor),
  }
}

export function calculateParcels(data: ParcelFeatureCollection, config: PluginConfig, zones?: ZoneFeatureCollection): ParcelResult[] {
  const results = data.features.map((parcel, i) => calculateParcel(parcel, config, i))
  if (!config.districtCooling) return results
  const memberships = results.map((result, i) => {
    const declared = data.features[i].properties.zone_id
    if (declared !== undefined) return String(declared)
    const center = geometryAnchor(result.geometry)
    const index = zones?.features.findIndex(zone => containsPoint(center, zone.geometry)) ?? -1
    if (!zones || index < 0) return undefined
    const zone = zones.features[index]
    return String(zone.id ?? zone.properties.id ?? `zone-${index + 1}`)
  })
  const stations = results.flatMap((result, index) => result.code === 'U14'
    ? [{ result, index, point: geometryAnchor(result.geometry) }] : [])
  for (const [i, building] of results.entries()) {
    if (building.coolingRemovedMw <= 0) continue
    const zone = memberships[i]
    const candidates = zone === undefined ? stations : stations.filter(station => memberships[station.index] === zone)
    const [x, y] = geometryAnchor(building.geometry)
    const dxScale = Math.cos(y * Math.PI / 180)
    const distance = (point: [number, number]) => ((point[0] - x) * dxScale) ** 2 + (point[1] - y) ** 2
    const station = candidates.reduce<typeof candidates[number] | undefined>(
      (best, next) => !best || distance(next.point) < distance(best.point) ? next : best, undefined)
    if (!station) {
      building.coolingUnassignedMw = building.coolingRemovedMw
      continue
    }
    station.result.coolingReceivedMw += building.coolingRemovedMw
  }
  for (const { result } of stations) {
    // An explicit station load already includes the transferred cooling plant load.
    if (result.loadSource !== 'density' || !result.coolingReceivedMw) continue
    result.total_load_mw += result.coolingReceivedMw
    result.dc_load_mw = result.total_load_mw * (result.dc_penetration ?? 0)
    result.parts[0].total_load_mw = result.total_load_mw
    result.parts[0].dc_load_mw = result.dc_load_mw
  }
  return results
}

export function baselineLanduse(code: string, config: PluginConfig): ParcelResult {
  return calculateParcel({
    type: 'Feature', geometry: { type: 'Polygon', coordinates: [] },
    properties: { land_code: code, area_m2: 1_000_000 },
  }, { ...config, parcelOverrides: {} })
}

export const zoneId = (feature: { id?: FeatureId; properties: { id?: FeatureId } }, index: number) =>
  String(feature.id ?? feature.properties.id ?? `zone-${index + 1}`)
