import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import canonical from '../../spec/canonical_spec.json'
import { hybridModeLabel, planningText, perspectives, recommendedPoints, summarizePoints } from '../src/presentation'
import { planningNature, settingsChanged, settingsValues } from '../src/state'
import type { Perspective, PlanningRequest, PointDCRecommendation } from '../src/types'

const [social, utility, financial] = perspectives
function point(id: string, savings: [number, number, number], zone = 'east'): PointDCRecommendation {
  const equipment = { unit_group_count: 1, units_per_group: 2, unit_capacity_mva: 1.5, installed_capacity_mva: 3 }
  const costs = Object.fromEntries(perspectives.map((key, i) => [key, {
    ac_cost_wan_yr: 10, point_dc_cost_wan_yr: 10 - savings[i], saving_wan_yr: savings[i],
    saving_pct: savings[i] * 10, recommended: savings[i] > 0, breakeven_dc_cost_scale: null,
  }])) as PointDCRecommendation['costs_by_perspective']
  return {
    parcel_id: id, zone_id: zone, code: 'B42', name: '充电站', area_m2: 1500,
    total_load_mw: 3, dc_load_mw: 2, dc_penetration: 2 / 3, geometry: null, center_lonlat: null,
    costs_by_perspective: costs, ac_equipment: equipment, point_dc_equipment: equipment, reason: '充电设施',
  }
}

describe('点状直流直供', () => {
  const input = [point('A', [2, -5, 1]), point('B', [4, -3, 0]), point('C', [1, -0.1, -1])]
  it('按当前口径筛选，按预计年省排序且不修改评价清单', () => {
    expect(recommendedPoints(input, social).map(row => row.parcel_id)).toEqual(['B', 'A', 'C'])
    expect(recommendedPoints(input, utility)).toEqual([])
    expect(recommendedPoints(input, financial).map(row => row.parcel_id)).toEqual(['A'])
    expect(input.map(row => row.parcel_id)).toEqual(['A', 'B', 'C'])
  })
  it('各口径仅汇总推荐项，跨片区分摊保留各自的年节余', () => {
    const rows = [...input, point('A', [2, -2, 0], 'west')]
    const counts = perspectives.map((key: Perspective) => {
      const { count, saving } = summarizePoints(rows, key)
      return [count, saving]
    })
    expect(counts).toEqual([[4, 9], [0, 0], [1, 1]])
    expect(summarizePoints(rows, social).points.filter(row => row.parcel_id === 'A').map(row => row.zone_id))
      .toEqual(['east', 'west'])
  })
})

it('中文显示两种 110kV 混联方式，并转换服务端归因与公式中的内部术语', () => {
  expect(hybridModeLabel('shared_110kv')).toBe('站内合建直降换流 (110kV/±10kV)')
  expect(hybridModeLabel('dedicated_110kv')).toBe('独立换流站 (110kV/±10kV)')
  expect(planningText('M1-a · M1-b · M1 · γ_pv · Ω_DC · Ω_AC · λ · v8_high_intensity · gb50293_ev_adjusted · gb50293_raw · V8'))
    .toBe('站内合建直降换流 (110kV/±10kV) · 独立换流站 (110kV/±10kV) · 中压混联分供 · 本地光储直流自消纳比例 · 直流分供核心区 · 常规交流供电区 · 直流占比 · 高强度远景密度 · 国标充换电修正密度 · 国标历史回归密度 · 三片区基准算例')
})

it('参数标记用有效默认值比较，可识别存量片区和合法的零折现率', () => {
  const spec = { benchmark: canonical.benchmark as PlanningRequest, macro_defaults: canonical.macro_defaults }
  expect(settingsChanged(spec, {})).toBe(false)
  expect(settingsChanged(spec, { discount_rate: 0 })).toBe(true)
  expect(settingsValues(spec, { discount_rate: 0 }).discount_rate).toBe(0)
  const request = { grids: [{ zone_id: 'east', planning_nature: 'existing' }, { zone_id: 'west' }] } as const
  const mixed = { grids: [...request.grids] }
  expect(planningNature(mixed)).toBe('source')
  expect(settingsChanged(spec, mixed)).toBe(true)
})

it('工作台和组件模板不含用户可见的内部术语', () => {
  const root = join(process.cwd(), 'src')
  const views = [join(root, 'App.vue'), ...readdirSync(join(root, 'components'))
    .filter(file => file.endsWith('.vue')).map(file => join(root, 'components', file))]
  const forbidden = /\b(?:M1(?:-[ab])?|V8|v8_high_intensity|gb50293_ev_adjusted|gb50293_raw|shared_110kv|dedicated_110kv)\b|γ(?:_pv|(?:\s*<[^>]+>\s*)+pv)|Ω(?:_(?:DC|AC)|(?:\s*<[^>]+>\s*)+(?:DC|AC))|λ/u
  for (const view of views) {
    const file = readFileSync(view, 'utf8')
    const template = file.slice(file.indexOf('<template>'))
    expect(template, view).toContain('<template>')
    expect(template, view).not.toMatch(forbidden)
  }
})

it('地图容器形成独立定位与裁剪上下文，绝不遮挡右侧结论工作区', () => {
  const css = readFileSync(join(process.cwd(), 'src', 'styles.css'), 'utf8')
  const mapFrameRule = css.match(/\.map-frame\s*\{([^}]+)\}/)?.[1] ?? ''
  expect(mapFrameRule).toMatch(/position\s*:\s*relative/)
  expect(mapFrameRule).toMatch(/overflow\s*:\s*hidden/)
  expect(mapFrameRule).toMatch(/isolation\s*:\s*isolate/)
})
