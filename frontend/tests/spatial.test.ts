import { describe, expect, it } from 'vitest'
import { insidePolygon, localOffset, moveRegistration, polygons, previewOverlay, registrationPosition,
  sampleParcel, solveTwoPointRegistration, summarizeArea } from '../src/spatial'
import type { Area, Overlay, Parcel, Preflight, Registration, XY } from '../src/types'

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

describe('控规图交互配准', () => {
  const anchor: XY = [113.515, 22.13]
  const plan = { width_px: 2400, height_px: 1600, scale: { m_per_pixel: 1.8 }, preview_base64: 'AA==' } as Preflight
  const atPixel = ({ corners: [a, b, , d] }: Overlay, [u, v]: XY): XY => [
    a[0] + u / plan.width_px * (b[0] - a[0]) + v / plan.height_px * (d[0] - a[0]),
    a[1] + u / plan.width_px * (b[1] - a[1]) + v / plan.height_px * (d[1] - a[1]),
  ]

  const starts: { label: string; current: Registration }[] = [
    { label: '由图示比例尺预览', current: { opacity: .51 } },
    { label: '已旋转且宽高比例不同', current: { center_lon: 113.4, rotation_deg: 38, width_m: 8400, height_m: 3600, opacity: .51 } },
    { label: '手填平行四边形', current: { opacity: .51, corners: [[113.4, 22.16], [113.46, 22.15], [113.47, 22.12], [113.41, 22.13]] } },
  ]
  it.each(starts)('$label精确往返，并生成可传入后端的相似变换', ({ current }) => {
    const before = previewOverlay(plan, current, anchor)!
    const expected = { center_lon: 114.32, center_lat: 52.08, m_per_pixel: 3.483, rotation_deg: -57.34 }
    const target = previewOverlay(plan, { ...expected, opacity: current.opacity }, anchor)!
    const pixelA: XY = [507.3, 220.6]
    const pixelB: XY = [1824.6, 1293.75]
    const targetA = atPixel(target, pixelA)
    const targetB = atPixel(target, pixelB)
    const solved = solveTwoPointRegistration(plan, current, anchor, atPixel(before, pixelA), targetA, atPixel(before, pixelB), targetB)
    expect(Object.keys(solved).sort()).toEqual(['center_lat', 'center_lon', 'm_per_pixel', 'rotation_deg'])
    for (const key of Object.keys(expected) as (keyof typeof expected)[]) {
      expect(solved[key]).toBeCloseTo(expected[key], 8)
    }
    const aligned = previewOverlay(plan, { ...solved, opacity: current.opacity }, anchor)!
    for (const [pixel, destination] of [[pixelA, targetA], [pixelB, targetB]]) {
      atPixel(aligned, pixel).forEach((value, i) => expect(Math.abs(value - destination[i])).toBeLessThan(1e-10))
    }
    const [a, b, c, d] = aligned.corners
    for (const i of [0, 1]) expect(a[i] + c[i]).toBeCloseTo(b[i] + d[i], 11)
  })

  it('拒绝不足 1 像素及不足 1 米的配准点', () => {
    const current = { opacity: .45 }
    const overlay = previewOverlay(plan, current, anchor)!
    const a = atPixel(overlay, [200, 200])
    const nearby = atPixel(overlay, [200.5, 200])
    const b = atPixel(overlay, [950, 725])
    expect(() => solveTwoPointRegistration(plan, current, anchor, a, anchor, nearby, [113.53, 22.14])).toThrow('1 像素')
    expect(() => solveTwoPointRegistration(plan, current, anchor, a, anchor, b, [113.515001, 22.13])).toThrow('1 米')
  })

  it('米制微调准确，等比缩放与旋转固定图心', () => {
    const overlay = previewOverlay(plan, { rotation_deg: 25, opacity: .4 }, anchor)!
    const start = registrationPosition(plan, overlay)
    const moved = moveRegistration(plan, start, { metres: [1, -1] })
    const [east, north] = localOffset(anchor, [moved.center_lon, moved.center_lat])
    expect(east).toBeCloseTo(1, 8)
    expect(north).toBeCloseTo(-1, 8)
    const adjusted = moveRegistration(plan, start, { scale: 1.01, rotation: -.5 })
    expect(adjusted.center_lon).toBe(start.center_lon)
    expect(adjusted.center_lat).toBe(start.center_lat)
    expect(adjusted.m_per_pixel).toBeCloseTo(1.818, 10)
    expect(adjusted.rotation_deg).toBeCloseTo(24.5, 10)
  })
})
