import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
import canonical from '../../spec/canonical_spec.json'
import ConclusionPanel from '../src/components/ConclusionPanel.vue'
import SettingsDrawer from '../src/components/SettingsDrawer.vue'
import { hybridModeLabel, planningText, perspectives, pointInvestmentAdvice, recommendedPoints, summarizePoints } from '../src/presentation'
import { pearlRiverDeltaSequenceIds, planningNature, settingsChanged, settingsValues } from '../src/state'
import type { Evaluation, Period, Perspective, PlanningRequest, PointDCRecommendation } from '../src/types'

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
  it('按全社会与电网侧综合推荐结果提示投资界面', () => {
    expect(pointInvestmentAdvice(point('A', [2, -5, -5])))
      .toBe('投资界面建议：全社会净省、电网侧单算不划算，建议划归用户红线内专变或综合能源投资，电网仅负责 10kV 交流电源接入。')
    expect(pointInvestmentAdvice(point('B', [4, 3, 3])))
      .toBe('投资界面建议：全社会与电网侧双赢，电网或用户投资均可形成经济闭环。')
    expect(pointInvestmentAdvice(point('C', [0, -1, -1])))
      .toBe('当前条件下建议保留常规 10/0.4kV 交流台区供电。')
  })

  it('点状直流直供推荐默认折叠，在摘要显示处数和年省', () => {
    const period = { zones: {}, decisions: {}, best_partitioned: {}, unified_rankings: [],
      point_dc_recommendations: input } as unknown as Period
    const host = document.createElement('div')
    const app = createApp(ConclusionPanel, { period, result: { near: period, far: period } as Evaluation,
      perspective: social, zoneId: '', threshold: .3, name: () => '', importInfo: '' })
    app.mount(host)
    try {
      const details = host.querySelector<HTMLDetailsElement>('.point-details')!
      expect(details.open).toBe(false)
      expect(details.querySelector('summary')?.textContent).toContain('3 处')
      expect(details.querySelector('summary')?.textContent).toContain('年省 7 万元/年')
      expect(details.querySelectorAll('.point-card')).toHaveLength(3)
    } finally { app.unmount() }
  })
})

it('中文显示两种 110kV 混联方式，并转换服务端归因与公式中的内部术语', () => {
  expect(hybridModeLabel('shared_110kv')).toBe('站内合建直降换流 (110kV/±10kV)')
  expect(hybridModeLabel('dedicated_110kv')).toBe('独立换流站 (110kV/±10kV)')
  expect(planningText('M1-a · M1-b · M1 · γ_pv · Ω_DC · Ω_AC · λ · v8_high_intensity · gb50293_ev_adjusted · gb50293_raw · V8'))
    .toBe('站内合建直降换流 (110kV/±10kV) · 独立换流站 (110kV/±10kV) · 中压混联分供 · 本地光储直流自消纳比例 · 直流分供核心区 · 常规交流供电区 · 直流占比 · 高强度远景密度 · 国标充换电修正密度 · 国标历史回归密度 · 三片区基准算例')
})

const spec = {
  benchmark: canonical.benchmark as PlanningRequest,
  macro_defaults: canonical.macro_defaults,
  sequence_catalog: [...canonical.sequences, { sequence_id: 'HYBRID_AC_DC', name: '中压交直流混联分供', system_type: 'HYBRID' }],
}

it('参数标记用有效默认值比较，可识别存量片区和合法的零折现率', () => {
  expect(settingsChanged(spec, {})).toBe(false)
  expect(settingsChanged(spec, { discount_rate: 0 })).toBe(true)
  expect(settingsValues(spec, { discount_rate: 0 }).discount_rate).toBe(0)
  const request = { grids: [{ zone_id: 'east', planning_nature: 'existing' }, { zone_id: 'west' }] } as const
  const mixed = { grids: [...request.grids] }
  expect(planningNature(mixed)).toBe('source')
  expect(settingsChanged(spec, mixed)).toBe(true)
})

it('珠三角城网预设排除 35kV 并点亮参数标记，全部勾选与默认等价', () => {
  const all = spec.sequence_catalog.map(row => row.sequence_id)
  expect([...pearlRiverDeltaSequenceIds]).toEqual(all.filter(id => id !== 'AC_35_10_04'))
  const request = { candidate_sequence_ids: [...pearlRiverDeltaSequenceIds] }
  expect(settingsValues(spec, request).candidate_sequence_ids).toEqual(request.candidate_sequence_ids)
  expect(settingsChanged(spec, request)).toBe(true)
  expect(settingsChanged(spec, { candidate_sequence_ids: ['HYBRID_AC_DC'] })).toBe(true)
  expect(settingsValues(spec, { candidate_sequence_ids: [...all].reverse() }).candidate_sequence_ids).toBeNull()
  expect(settingsChanged(spec, { candidate_sequence_ids: all })).toBe(false)
  expect(settingsChanged(spec, { candidate_sequence_ids: null })).toBe(false)
})

it('参数抽屉支持预设切换，并锁定最后一项候选序列', async () => {
  const host = document.createElement('div')
  document.body.append(host)
  const original = HTMLDialogElement.prototype.showModal
  HTMLDialogElement.prototype.showModal = vi.fn()
  const apply = vi.fn()
  const app = createApp(SettingsDrawer, { request: {}, spec, pending: false, error: '', onApply: apply })
  try {
    app.mount(host)
    const presets = [...host.querySelectorAll<HTMLButtonElement>('.sequence-settings button')]
    const checkboxes = [...host.querySelectorAll<HTMLInputElement>('.sequence-settings input')]
    expect(checkboxes).toHaveLength(6)
    expect(host.querySelector('.sequence-settings')?.textContent).not.toMatch(/AC_110_10_04|HYBRID_AC_DC/)
    presets[0].click()
    await nextTick()
    expect(checkboxes.filter(input => input.checked).map(input => input.value)).toEqual([...pearlRiverDeltaSequenceIds])
    presets[1].click()
    await nextTick()
    host.querySelector('form')?.dispatchEvent(new Event('submit', { cancelable: true }))
    expect(apply.mock.lastCall?.[0].candidate_sequence_ids).toBeNull()
    for (const input of checkboxes.slice(1)) {
      input.click()
      await nextTick()
    }
    expect(checkboxes[0].checked).toBe(true)
    expect(checkboxes[0].disabled).toBe(true)
    expect(host.textContent).toContain('至少保留 1 条候选序列。')
    host.querySelector('form')?.dispatchEvent(new Event('submit', { cancelable: true }))
    expect(apply.mock.lastCall?.[0].candidate_sequence_ids).toEqual([checkboxes[0].value])
  } finally {
    app.unmount()
    host.remove()
    HTMLDialogElement.prototype.showModal = original
  }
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

it('片区列表纵向滚动，片区卡片保留完整行高', () => {
  const css = readFileSync(join(process.cwd(), 'src', 'styles.css'), 'utf8')
  const list = css.match(/\.zone-list\s*\{([^}]+)\}/)?.[1] ?? ''
  const card = css.match(/(?:^|\n)\.zone-card\s*\{([^}]+)\}/)?.[1] ?? ''
  expect(list).toMatch(/display\s*:\s*flex\s*;/)
  expect(list).toMatch(/flex-direction\s*:\s*column\s*;/)
  expect(list).toMatch(/max-height\s*:\s*280px\s*;/)
  expect(list).toMatch(/overflow-y\s*:\s*auto\s*;/)
  expect(card).toMatch(/flex\s*:\s*0\s+0\s+auto\s*;/)
  expect(card).toMatch(/min-height\s*:\s*auto\s*;/)
})

it('启动时只读取参数，算例可从数据输入中按需加载', () => {
  const root = join(process.cwd(), 'src')
  const app = readFileSync(join(root, 'App.vue'), 'utf8')
  const initialize = app.match(/async function initialize\(\) \{([\s\S]*?)\n\}/)?.[1] ?? ''
  expect(initialize).toContain('await api.spec()')
  expect(initialize).not.toMatch(/\bloadDemo\s*\(/)
  expect(app).toContain('未加载项目')
  expect(app).toContain('尚未导入研判数据')
  const input = readFileSync(join(root, 'components', 'DataInputDialog.vue'), 'utf8')
  expect(input).toContain('加载横琴演示')
  expect(input).toContain('加载三片区基准算例')
})
