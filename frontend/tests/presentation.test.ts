import { describe, expect, it } from 'vitest'
import canonical from '../../spec/canonical_spec.json'
import { createBasemap, defaultBasemap, tiandituTemplate } from '../src/basemap'
import { densityCurve, phaseCaption, phaseCells } from '../src/charts'
import { ledgerRows, noDataColor, parityReduction, penetrationBuckets, penetrationColor, penetrationColors,
  planRanking, thresholdHint, tierColor, tierText } from '../src/presentation'
import type { Costs, CurvePoint, Decision, Ledger, NetworkPlan, Period, Phase, Tier } from '../src/types'

const perspective = 'social_total_wan_yr' as const

it('地块渗透率五档色带与图例一致，阈值计入较高一档，零值区别于无负荷', () => {
  const colors = ['#dbe9f6', '#fce588', '#f59e3d', '#e05a3a', '#9e1c28']
  expect(penetrationColors).toEqual(colors)
  expect(penetrationBuckets.map(bucket => bucket.label)).toEqual(['<15%', '15–30%', '30–45%', '45–60%', '≥60%'])
  expect([0, .15, .30, .45, .60].map(penetrationColor)).toEqual(colors)
  expect([.149999, .299999, .449999, .599999, 1].map(penetrationColor)).toEqual(colors)
  expect(penetrationColor(null)).toBe('#c8d2dc')
})
const decision = (tier: Tier): Decision => ({
  tier, best_sequence_id: 'AC_110_10_04', hybrid_mode: null, is_gray_zone: true,
  dc_advantage_pct: 4.2, industry_threshold_conflict: true,
  reasons: [{ code: 'load_density', message: '当前负荷密度已计入费用比较。' }],
})
const ledger = (station: number, loss: number, savings: number) => {
  const breakdown_6d = {
    substation_capex_wan_yr: station, line_capex_wan_yr: 2, annual_om_wan_yr: 3,
    loss_and_reliability_wan_yr: loss, interface_and_interzone_wan_yr: 5 + savings, mix_penalty_wan_yr: 7,
  }
  return { breakdown_6d, pv_loss_wan_yr: savings, pv_inverter_wan_yr: 0,
    total_wan_yr: Object.values(breakdown_6d).reduce((sum, cost) => sum + cost, 0) } as Ledger
}

describe('研判、投资口径和临界灰区', () => {
  it('显示四档差异颜色和中文门槛归因，区分 0% 与 N/A', () => {
    const labels = ['T0 纯交流', 'T1 低压直柔', 'T2 中压混联分供', 'T3 全直流']
    const tiers = ['T0', 'T1', 'T2', 'T3'] as const
    expect(tiers.map(tier => tierText(decision(tier)))).toEqual(labels)
    expect(new Set(tiers.map(tier => tierColor(decision(tier)))).size).toBe(4)
    expect(penetrationColor(null)).toBe(noDataColor)
    expect(penetrationColor(0)).not.toBe(noDataColor)
    expect(thresholdHint(decision('T1'), canonical.decision_defaults.experience_threshold)).toContain('30% 经验门槛冲突')
    expect(thresholdHint(decision('T1'), canonical.decision_defaults.experience_threshold)).toContain('当前负荷密度已计入费用比较')
    expect(parityReduction(.8, .6)).toBeCloseTo(.25)
    expect(parityReduction(.8, null)).toBeNull()
  })

  it('三账本读取各自费用与光储子项，六维求和只计一次', () => {
    const social = ledger(1, 4, -2)
    const utility_with_rel = ledger(1, 4, 0)
    const utility_financial = ledger(1, 2, 0)
    const costs = { social, utility_with_rel, utility_financial } as Costs
    for (const [key, selected] of [[perspective, social], ['utility_with_rel_wan_yr', utility_with_rel],
      ['utility_financial_wan_yr', utility_financial]] as const) {
      const rows = ledgerRows(costs, key)
      expect(rows.slice(0, 6).reduce((sum, [, value]) => sum + value, 0)).toBe(selected.total_wan_yr)
      expect(rows[6][1]).toBe(selected.pv_loss_wan_yr)
      expect(rows[8][1]).toBe(selected.total_wan_yr)
    }
  })

  it('改用所选口径重排全域方案并插入分区方案', () => {
    const singleCost = (total: number): Ledger => ({
      breakdown_6d: { substation_capex_wan_yr: total }, total_wan_yr: total, pv_loss_wan_yr: 0, pv_inverter_wan_yr: 0,
    })
    const plan = (id: string | null, social: number, financial: number): NetworkPlan => ({
      sequence_id: id, zone_sequence_map: { east: id ?? 'AC_test' }, link_results: [], mix_penalty: { total_wan_yr: 0, traces: [] },
      costs: {
        [perspective]: social, utility_with_rel_wan_yr: financial, utility_financial_wan_yr: financial,
        social: singleCost(social), utility_with_rel: singleCost(financial), utility_financial: singleCost(financial),
      },
    })
    const unified = [plan('AC_test', 9, 7), plan('DC_test', 8, 11)]
    const period = { unified_rankings: unified, unified_rankings_by_perspective: {
      [perspective]: unified, utility_with_rel_wan_yr: unified, utility_financial_wan_yr: [plan('AC_test', 9, 7), plan('DC_test', 7, 8)],
    }, best_partitioned: { [perspective]: plan(null, 5, 6), utility_financial_wan_yr: plan(null, 12, 10) } } as Period
    expect(planRanking(period, perspective).map(row => row.id)).toEqual(['partitioned', 'unified:DC_test', 'unified:AC_test'])
    expect(planRanking(period, 'utility_financial_wan_yr').map(row => row.id)).toEqual(['unified:AC_test', 'unified:DC_test', 'partitioned'])
  })
})

describe('SVG 图表几何', () => {
  it('将 λ 高值排在上方，只标注有数值的 ±5% 临界色块', () => {
    const phase: Phase = {
      load_densities: [2, 5, 18], dc_penetrations: [0, .5, 1],
      best_sequence_grid: [['AC', 'AC', null], ['DC', 'AC', 'AC'], ['DC', 'DC', 'AC']],
      best_system_grid: [['AC', 'AC', null], ['DC', 'AC', 'AC'], ['DC', 'DC', 'AC']],
      dc_advantage_pct_grid: [[-5, -9, null], [5, -2, -18], [6, 10, -8]],
    }
    const cells = phaseCells(phase, canonical.decision_defaults.gray_zone_fraction)
    expect(cells).toHaveLength(9)
    expect(cells[6].y).toBeLessThan(cells[0].y)
    expect(cells.map(cell => cell.gray)).toEqual([true, false, false, true, true, false, false, false, false])
    expect(phaseCaption(cells[3], '直流序列')).toContain('+5% · 临界灰区')
  })

  it('贯穿不等距密度坐标，可行性空值断开折线', () => {
    const data: CurvePoint[] = [[1, 4], [3, null], [10, 13]].map(([density, cost]) => ({
      load_density_mw_km2: density!, costs_by_sequence_wan_km2_yr: { AC: cost, M1: null }, best_sequence_id: cost == null ? null : 'AC',
    }))
    const curve = densityCurve(data)
    expect(curve.lines).toHaveLength(1)
    expect(curve.lines[0].path.match(/M/g)).toHaveLength(2)
    expect(curve.lines[0].path).not.toContain('L')
    expect(curve.points[1].x - curve.points[0].x).toBeLessThan(curve.points[2].x - curve.points[1].x)
  })
})

it('天地图直连不设置跨域凭据，代理瓦片按同源端点发送', () => {
  const sourceUrl = tiandituTemplate('proxy', 'vec', 'a+b')
  expect(sourceUrl).toBe('/api/tianditu/tile/vec/{z}/{x}/{y}?tk=a%2Bb')
  const [layer] = createBasemap({ ...defaultBasemap, mode: 'direct', tk: 'example' })
  const source = (layer as import('ol/layer/Tile.js').default<import('ol/source/XYZ.js').default>).getSource()!
  expect((source.getTile(1, 1, 0, 1, source.getProjection()!).getImage() as HTMLImageElement).crossOrigin).toBeNull()
})
