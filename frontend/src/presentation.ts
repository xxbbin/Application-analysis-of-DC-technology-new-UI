import type { Costs, Decision, Horizon, NetworkPlan, Period, Perspective, Tier } from './types'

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
  T0: { label: '纯交流', color: '#416ba4' },
  T1: { label: '低压直柔', color: '#14857c' },
  T2: { label: '中压混联分供', color: '#a76516' },
  T3: { label: '全直流', color: '#984c86' },
}
export const noDataColor = '#81909f'
export const penetrationColors = ['#d7e8f3', '#9cc5dd', '#65accb', '#3287ae', '#175480']
export const loadSources: Record<string, string> = {
  manual: '人工覆写', platform_load: '平台总负荷', platform_density: '平台负荷密度',
  catalog_density: '用地库密度', excluded: '不计入负荷', zone_mean: '片区均值', mixed: '多种来源',
}

export const num = (value: number | null | undefined, digits = 2) =>
  value == null || !Number.isFinite(value) ? '—' : value.toLocaleString('zh-CN', { maximumFractionDigits: digits })
export const pct = (fraction: number | null | undefined, digits = 1) => fraction == null ? '—' : num(fraction * 100, digits) + '%'
export const signedPct = (percent: number | null | undefined) => percent == null ? '—' : (percent > 0 ? '+' : '') + num(percent, 2) + '%'
export const tierColor = (decision?: Decision) => decision?.tier ? tiers[decision.tier].color : noDataColor
export const tierText = (decision?: Decision) => decision?.tier ? decision.tier + ' ' + tiers[decision.tier].label : '待研判'
export const thresholdHint = (decision: Decision | undefined, threshold: number) =>
  decision?.industry_threshold_conflict ? pct(threshold, 0) + ' 经验门槛冲突 · ' + decision.reasons.map(r => r.message).join(' ') : ''

export function penetrationColor(value: number | null) {
  if (value === null) return noDataColor
  return penetrationColors[Math.min(4, Math.max(0, Math.floor(value * 5)))]
}
export function parityReduction(current: number, parity: number | null | undefined) {
  return parity == null || current <= 0 ? null : Math.max(0, 1 - parity / current)
}
export function recommendedPlan(period: Period, perspective: Perspective) {
  const mode = period.recommended_mode[perspective]
  if (!mode) return null
  return (mode === 'partitioned' ? period.best_partitioned : period.best_unified)[perspective]
}
export function planRanking(period: Period, perspective: Perspective) {
  const partitioned = period.best_partitioned[perspective]
  const unified = period.unified_rankings_by_perspective?.[perspective] ?? period.unified_rankings
  const rows = unified.map(plan => ({ id: 'unified:' + plan.sequence_id, plan }))
  if (partitioned) rows.push({ id: 'partitioned', plan: partitioned })
  const hasDc = (plan: NetworkPlan) => Object.values(plan.zone_sequence_map).some(id => !id.startsWith('AC_'))
  return rows.sort((left, right) => left.plan.costs[perspective] - right.plan.costs[perspective]
    || Number(hasDc(left.plan)) - Number(hasDc(right.plan)))
}
export function planTitle(plan: NetworkPlan, name: (id: string | null) => string) {
  return plan.sequence_id ? '全域统一 · ' + name(plan.sequence_id) : '分区差异化 · 最优组合'
}

export function ledgerRows(costs: Costs, perspective: Perspective) {
  const current = costs[ledgerKey[perspective]]
  const core = current.breakdown_6d
  return [
    ['站点设备年化', core.substation_capex_wan_yr],
    ['线路设施年化', core.line_capex_wan_yr],
    ['运行维护', core.annual_om_wan_yr],
    ['网损与可靠性', core.loss_and_reliability_wan_yr],
    ['接口、联络与改造（含光储节余）', core.interface_and_interzone_wan_yr],
    ['多标准共存', core.mix_penalty_wan_yr],
    ['↳ 光储自消纳降损', current.pv_loss_wan_yr],
    ['↳ 光伏逆变器年费差', current.pv_inverter_wan_yr],
    ['总年费用', current.total_wan_yr],
  ] as const
}
