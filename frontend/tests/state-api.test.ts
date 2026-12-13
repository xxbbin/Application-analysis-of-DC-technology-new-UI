import { afterEach, describe, expect, it, vi } from 'vitest'
import canonical from '../../spec/canonical_spec.json'
import { api, downloadName, fileBody, send } from '../src/api'
import { createWorkbench, manualValue, overrideParcel, removeZone, snapshot, withNature } from '../src/state'
import type { Evaluation, Period, PlanningRequest } from '../src/types'

const benchmark = canonical.benchmark as PlanningRequest
const httpJson = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })
afterEach(() => vi.unstubAllGlobals())

describe('规划状态', () => {
  it('同时保留水平年覆写，删除片区时清理联络边', () => {
    const draft = snapshot(benchmark)
    const zone = draft.zones![0]
    zone.horizons = { near: { peak_load_mw: 0, dc_penetration: 0 }, far: { dc_penetration: .6 } }
    expect(manualValue(zone, 'near', 'dc_penetration')).toBe(0)
    expect(manualValue(zone, 'far', 'peak_load_mw')).toBe(zone.peak_load_mw)
    removeZone(draft, zone.zone_id)
    expect(draft.zone_links).toHaveLength(1)
    expect(benchmark.zones).toHaveLength(3)
  })

  it('保留原始平台负荷并仅覆写指定地块，存量切换支持隐式网格', () => {
    const request = { parcels: [
      { id: 'a', land_code: 'R2', zone_id: 'east', total_load_kw: 12 },
      { id: 'b', land_code: 'B2', zone_id: 'west', total_load_kw: 34 },
    ] }
    const updated = overrideParcel(request, 'a', 0, { near: .3 })
    expect(updated.parcels?.[0]).toEqual({ ...request.parcels[0], custom_total_load_kw: 0, custom_dc_penetration: { near: .3 } })
    expect(updated.parcels?.[1]).toEqual(request.parcels[1])
    expect(withNature(updated, 'existing').grids).toEqual([
      { zone_id: 'east', planning_nature: 'existing' }, { zone_id: 'west', planning_nature: 'existing' },
    ])
  })

  it('过期评估无法覆盖最新请求，失败保留上一份可导出结果', async () => {
    const result = (name: string): Evaluation => {
      const period = { zones: {} } as Period
      return { project_name: name, near: period, far: period, perspective: 'social_total_wan_yr' }
    }
    let settleOld!: (value: Evaluation) => void
    const input = snapshot(benchmark)
    const evaluate = vi.fn<(request: PlanningRequest) => Promise<Evaluation>>()
      .mockImplementationOnce(() => new Promise(resolve => { settleOld = resolve }))
      .mockResolvedValueOnce(result('新请求')).mockRejectedValueOnce(new Error('输入有误'))
    const state = createWorkbench(evaluate)
    const first = state.run(input)
    const second = state.run({ ...input, project_name: '新请求' })
    input.zones![0].peak_load_mw = 0
    expect(await second).toBe(true)
    settleOld(result('旧请求'))
    expect(await first).toBe(false)
    expect(state.analysis.value?.request.zones?.[0].peak_load_mw).toBe(benchmark.zones?.[0].peak_load_mw)
    await expect(state.run(input)).rejects.toThrow('输入有误')
    expect(state.analysis.value?.result.project_name).toBe('新请求')
    expect(state.pending.value).toBe(false)
  })
})

describe('API 契约适配', () => {
  it('同事平台与研判分开发送，采用后端标准化 planning_request', async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(httpJson({ planning_request: benchmark })).mockResolvedValueOnce(httpJson({}))
    vi.stubGlobal('fetch', fetcher)
    const bundle = { crs: 'EPSG:4490', parcels: [] }
    const preview = await api.platform(bundle)
    await api.evaluate(preview.planning_request)
    expect(fetcher.mock.calls.map(call => call[0])).toEqual(['/api/ingest/platform', '/api/evaluate'])
    expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual(bundle)
    expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual(benchmark)
  })

  it('文件以 multipart 转发，视觉凭据仅随显式模型请求上传', async () => {
    const file = new File(['drawing'], 'planning.dxf')
    const options = { anchor: [113.515, 22.13] }
    const fetcher = vi.fn().mockImplementation(() => Promise.resolve(httpJson({})))
    vi.stubGlobal('fetch', fetcher)
    await api.platform(new File(['{}'], 'plan.json'))
    await api.preflight(file, options)
    await api.analyze('dxf', file, options)
    await api.analyze('analyze-llm', file, {}, { base_url: 'https://example.test/v1', model: 'vision', api_key: 'test-only' })
    expect(fetcher.mock.calls.map(call => call[0])).toEqual([
      '/api/ingest/platform', '/api/ingest/plan/preflight', '/api/ingest/plan/dxf', '/api/ingest/plan/analyze-llm',
    ])
    const form = fetcher.mock.calls[1][1].body
    expect(form.get('file')).toBe(file)
    expect(form.get('options')).toBe(JSON.stringify(options))
    expect(form.has('llm')).toBe(false)
    expect(JSON.parse(fetcher.mock.calls[3][1].body.get('llm')).model).toBe('vision')
    expect(fileBody(file).headers).toBeUndefined()
  })

  it('展示 Pydantic 字段错误，并解析导出的中文附件名', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(httpJson({
      detail: [{ loc: ['body', 'zone_id'], msg: '片区不存在' }],
    }, 422)))
    await expect(send('/api/sensitivity')).rejects.toThrow('body.zone_id · 片区不存在')
    expect(downloadName("attachment; filename=fallback.xlsx; filename*=UTF-8''%E5%8F%B0%E8%B4%A6.xlsx", 'default')).toBe('台账.xlsx')
  })
})
