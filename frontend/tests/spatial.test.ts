import { describe, expect, it } from 'vitest'
import { insidePolygon, polygons, previewOverlay, sampleParcel, summarizeArea } from '../src/spatial'
import type { Area, Parcel, Preflight } from '../src/types'

const rectangle = (a: number, b: number, c: number, d: number): Area & { type: 'Polygon' } => ({
  type: 'Polygon', coordinates: [[[a, b], [c, b], [c, d], [a, d], [a, b]]],
})
const holed = rectangle(113, 22, 113.004, 22.004)
holed.coordinates.push(rectangle(113.001, 22.001, 113.003, 22.003).coordinates[0])

describe('均匀点阵采样', () => {
  it('支持孔洞和分散极核，权重守恒且点位在几何内', () => {
    const geometry: Area = { type: 'MultiPolygon', coordinates: [
      holed.coordinates, rectangle(113.02, 22.01, 113.021, 22.011).coordinates,
    ] }
    const samples = sampleParcel(geometry, 7.268)
    expect(samples.length).toBeGreaterThan(28)
    expect(samples.some(sample => sample.coordinate[0] > 113.02)).toBe(true)
    expect(samples.every(sample => polygons(geometry).some(polygon => insidePolygon(sample.coordinate, polygon)))).toBe(true)
    expect(samples.every(sample => sample.weight > 0)).toBe(true)
    expect(samples.reduce((sum, sample) => sum + sample.weight, 0)).toBeCloseTo(7.268, 14)
    expect(sampleParcel(geometry, 0)).toEqual([])
  })
})

describe('自由圈选', () => {
  const parcel = (id: string, geometry: Area, total: number, dc: number) =>
    ({ id, geometry, total_load_mw: total, dc_load_mw: dc }) as Parcel
  it('按实际相交面积分摊，跨网格分片只计一次地块 ID', () => {
    const first = parcel('same', rectangle(113, 22, 113.002, 22.002), 8, 4)
    const second = parcel('same', rectangle(113.002, 22, 113.004, 22.002), 6, 2)
    const selection = rectangle(113.001, 22, 113.003, 22.002)
    const summary = summarizeArea(selection, [{ parcel: first, zoneId: 'a' }, { parcel: second, zoneId: 'b' }])
    expect(summary.count).toBe(1)
    expect(summary.total).toBeCloseTo(7, 8)
    expect(summary.dc).toBeCloseTo(3, 8)
    expect(summary.penetration).toBeCloseTo(3 / 7, 8)
  })
  it('圈落在孔洞内或只有边线接触时不计入', () => {
    const rows = [{ parcel: parcel('holed', holed, 8, 6), zoneId: null }]
    for (const area of [rectangle(113.0012, 22.0012, 113.002, 22.002), rectangle(113.004, 22, 113.005, 22.004)]) {
      expect(summarizeArea(area, rows)).toEqual({ count: 0, total: 0, dc: 0, penetration: null })
    }
  })
})

it('配准仅设置图幅高度也可生成半透明北向图层', () => {
  const plan = { width_px: 1000, height_px: 500, scale: { m_per_pixel: null }, preview_base64: 'AA==' } as Preflight
  const overlay = previewOverlay(plan, { height_m: 500, opacity: .4 }, [113, 22])!
  expect(overlay.opacity).toBe(.4)
  expect(overlay.corners[0][0]).toBeLessThan(113)
  expect(overlay.corners[0][1]).toBeGreaterThan(22)
  expect((overlay.corners[3][1] + overlay.corners[0][1]) / 2).toBeCloseTo(22, 12)
})
