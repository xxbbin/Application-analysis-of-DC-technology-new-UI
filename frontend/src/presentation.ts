import type { Costs, Decision, Horizon, HybridMode, NetworkPlan, Period, Perspective, PointDCRecommendation, Settings, Tier } from './types'

export const horizons = ['near', 'far'] as const
export const periodLabels: Record<Horizon, string> = { near: '近期 2026–2030', far: '远期 2030–2035' }
export const perspectives = ['social_total_wan_yr', 'utility_with_rel_wan_yr', 'utility_financial_wan_yr'] as const
export const perspectiveLabels: Record<Perspective, string> = {
  social_total_wan_yr: '全社会综合',
  utility_with_rel_wan_yr: '电网侧综合',
  utility_financial_wan_yr: '电网侧纯财务',
}
const ledgerKey = {
  social_total_wan_yr: 'social',
  utility_with_rel_wan_yr: 'utility_with_rel',
  utility_financial_wan_yr: 'utility_financial',
} as const
export const tiers: Record<Tier, { label: string; color: string }> = {
  T0: { label: '纯交流', color: '#367ad5' },
  T1: { label: '低压直柔', color: '#079583' },
  T2: { label: '中压混联分供', color: '#d5800e' },
  T3: { label: '全直流', color: '#a74e91' },
}
export const noDataColor = '#c8d2dc'
export const penetrationBuckets = [
  { min: 0, label: '<15%', color: '#dbe9f6' },
  { min: .15, label: '15–30%', color: '#fce588' },
  { min: .30, label: '30–45%', color: '#f59e3d' },
  { min: .45, label: '45–60%', color: '#e05a3a' },
  { min: .60, label: '≥60%', color: '#9e1c28' },
]
export const penetrationColors = penetrationBuckets.map(bucket => bucket.color)
export const loadSources: Record<string, string> = {
  manual: '人工覆写', platform_load: '平台总负荷', platform_density: '平台负荷密度',
  catalog_density: '用地库密度', excluded: '不计入负荷', zone_mean: '片区均值', mixed: '多种来源',
}

export const num = (value: number | null | undefined, digits = 2) =>
  value == null || !Number.isFinite(value) ? '—' : value.toLocaleString('zh-CN', { maximumFractionDigits: digits })
export const pct = (fraction: number | null | undefined, digits = 1) => fraction == null ? '—' : num(fraction * 100, digits) + '%'
export const signedPct = (percent: number | null | undefined) => percent == null ? '—' : (percent > 0 ? '+' : '') + num(percent, 2) + '%'
export const tierColor = (decision?: Decision) => decision?.tier ? tiers[decision.tier].color : '#81909f'
export const tierText = (decision?: Decision) => decision?.tier ? decision.tier + ' ' + tiers[decision.tier].label : '待研判'
export const thresholdHint = (decision: Decision | undefined, threshold?: number) =>
  decision?.industry_threshold_conflict
    ? (threshold == null ? '' : pct(threshold, 0) + ' 经验门槛冲突 · ') + decision.reasons.map(r => planningText(r.message)).join(' ')
    : ''

export const densityLabels: Record<NonNullable<Settings['density_preset']>, string> = {
  v8_high_intensity: '高强度远景密度',
  gb50293_ev_adjusted: '国标充换电修正密度',
  gb50293_raw: '国标历史回归密度',
}
export const loadItemLabels: Record<string, string> = {
  EV: '电动汽车充电', IT: '信息与通信设备', AC: '空调与通风', LT: '照明', OT: '其他用电',
}
export function hybridModeLabel(mode: HybridMode | null | undefined) {
  if (mode === 'shared_110kv') return '站内合建直降换流 (110kV/±10kV)'
  if (mode === 'dedicated_110kv') return '独立换流站 (110kV/±10kV)'
  return '中压混联分供'
}

// Backend diagnostics and formula traces may still use internal terminology.
export function planningText(value: string) {
  return value
    .replace(/\b(?:M1-a|shared_110kv)\b/g, hybridModeLabel('shared_110kv'))
    .replace(/\b(?:M1-b|dedicated_110kv)\b/g, hybridModeLabel('dedicated_110kv'))
    .replace(/\b(?:M1|HYBRID_AC_DC)\b/g, '中压混联分供')
    .replace(/γ_pv|\bgamma_pv\b/g, '本地光储直流自消纳比例')
    .replace(/Ω_DC/g, '直流分供核心区').replace(/Ω_AC/g, '常规交流供电区')
    .replace(/λ_bus/g, '末端直流占比').replace(/λ/g, '直流占比')
    .replace(/v8_high_intensity|gb50293_ev_adjusted|gb50293_raw/g, key => densityLabels[key as keyof typeof densityLabels])
    .replace(/\bV8\b/g, '三片区基准算例')
}

export function recommendedPoints(points: readonly PointDCRecommendation[], perspective: Perspective) {
  return points.filter(point => point.costs_by_perspective[perspective].recommended)
    .sort((a, b) => b.costs_by_perspective[perspective].saving_wan_yr - a.costs_by_perspective[perspective].saving_wan_yr
      || a.zone_id.localeCompare(b.zone_id) || a.parcel_id.localeCompare(b.parcel_id))
}

export function summarizePoints(points: readonly PointDCRecommendation[], perspective: Perspective) {
  const recommended = recommendedPoints(points, perspective)
  return {
    points: recommended,
    count: recommended.length,
    saving: recommended.reduce((sum, point) => sum + point.costs_by_perspective[perspective].saving_wan_yr, 0),
  }
}

export function pointInvestmentAdvice(point: PointDCRecommendation) {
  const { social_total_wan_yr: social, utility_with_rel_wan_yr: utility } = point.costs_by_perspective
  if (!social.recommended) return '当前条件下建议保留常规 10/0.4kV 交流台区供电。'
  if (utility.recommended) return '投资界面建议：全社会与电网侧双赢，电网或用户投资均可形成经济闭环。'
  return '投资界面建议：全社会净省、电网侧单算不划算，建议划归用户红线内专变或综合能源投资，电网仅负责 10kV 交流电源接入。'
}

export function penetrationColor(value: number | null) {
  if (value === null || !Number.isFinite(value)) return noDataColor
  for (let i = penetrationBuckets.length - 1; i > 0; i--) {
    if (value >= penetrationBuckets[i].min) return penetrationColors[i]
  }
  return penetrationColors[0]
}
export function parityReduction(current: number, parity: number | null | undefined) {
  return parity == null || current <= 0 ? null : Math.max(0, 1 - parity / current)
}
export function recommendedPlan(period: Period, perspective: Perspective) {
  return planRanking(period, perspective)[0]?.plan ?? null
}
const hasDc = (plan: NetworkPlan) => Object.values(plan.zone_sequence_map ?? {}).some(id => !id.startsWith('AC_'))

export function planRanking(period: Period, perspective: Perspective) {
  const partitioned = period.best_partitioned[perspective]
  const combined = period.point_dc_combined_plan?.[perspective]
  const unified = period.unified_rankings_by_perspective?.[perspective] ?? period.unified_rankings
  const rows = unified.map(plan => ({ id: 'unified:' + plan.sequence_id, plan }))
  if (partitioned) rows.push({ id: 'partitioned', plan: partitioned })
  if (combined) rows.push({ id: 'point-dc', plan: combined })
  return rows.sort((left, right) => left.plan.costs[perspective] - right.plan.costs[perspective]
    || Number(hasDc(left.plan)) - Number(hasDc(right.plan)))
}
export function planTitle(plan: NetworkPlan, name: (id: string | null) => string) {
  if (plan.sequence_id === 'AC_WITH_POINT_DC') return '交流主网 + 点状直流直供（' + plan.point_dc_count + ' 处）'
  return plan.sequence_id ? '全域统一 · ' + name(plan.sequence_id) : '分区差异化 · 最优组合'
}

export function planModeLabel(plan: NetworkPlan | null) {
  if (!plan) return '无可行方案'
  if (plan.sequence_id === 'AC_WITH_POINT_DC') return '交流主网 + 点状直供'
  if (plan.sequence_id) return '全域统一'
  return hasDc(plan) ? '分区差异化（含直流）' : '分区差异化（纯交流）'
}

export function ledgerRows(costs: Costs, perspective: Perspective, plan?: NetworkPlan) {
  const current = costs[ledgerKey[perspective]]
  const core = current.breakdown_6d
  return [
    ['站点设备年化', plan?.static_station_investment_wan ?? null, core.substation_capex_wan_yr],
    ['线路设施年化', plan?.static_line_investment_wan ?? null, core.line_capex_wan_yr],
    ['运行维护', null, core.annual_om_wan_yr],
    ['网损与可靠性', null, core.loss_and_reliability_wan_yr],
    ['接口、联络与改造（含光储节余）', plan?.static_interzone_investment_wan ?? null, core.interface_and_interzone_wan_yr],
    ['多标准共存', null, core.mix_penalty_wan_yr],
    ['↳ 光储自消纳降损', undefined, current.pv_loss_wan_yr],
    ['↳ 光伏逆变器年费差', undefined, current.pv_inverter_wan_yr],
    ['合计', plan?.static_total_investment_wan ?? null, current.total_wan_yr],
  ] as const
}
