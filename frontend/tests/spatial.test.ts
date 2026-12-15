import { describe, expect, it } from 'vitest'
import { insidePolygon, localOffset, moveRegistration, polygons, previewOverlay, registrationPosition,
  sampleOverlayGrid, sampleParcel, smoothZoneOutline, solveHomography, solveThinPlateSpline, summarizeArea } from '../src/spatial'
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
  it.each(starts)('$label可精确映射同一组四点', ({ current }) => {
    const before = previewOverlay(plan, current, anchor)!
    const pixels: XY[] = [[200, 150], [2000, 200], [2180, 1300], [250, 1450]]
    const targets = pixels.map(pixel => atPixel(before, pixel))
    const solved = solveHomography(pixels, targets, plan.width_px, plan.height_px)
    expect(solved.rmseMetres).toBeLessThan(1e-7)
    pixels.forEach((px, i) => {
      expect(solved.mapPixelToGeo(px)[0]).toBeCloseTo(targets[i][0], 12)
      expect(solved.mapPixelToGeo(px)[1]).toBeCloseTo(targets[i][1], 12)
      solved.mapGeoToPixel(targets[i]).forEach((value, axis) => expect(value).toBeCloseTo(px[axis], 7))
    })
  })

  it('恢复非平行四边形透视投影，并拒绝共线或折叠的点', () => {
    const source: XY[] = [[0, 0], [2400, 0], [2400, 1600], [0, 1600]]
    const target = ([x, y]: XY): XY => {
      const divisor = 1 + x * .0001 - y * .00006
      return [anchor[0] + (x + .05 * y) / divisor * 1e-5, anchor[1] + (.08 * x - y) / divisor * 1e-5]
    }
    const solved = solveHomography(source, source.map(target), 2400, 1600)
    const inner: XY = [1000, 1000]
    solved.mapPixelToGeo(inner).forEach((value, i) => expect(value).toBeCloseTo(target(inner)[i], 12))
    expect(solved.rmseMetres).toBeGreaterThan(1)
    expect(() => solveHomography([[0, 0], [10, 10], [20, 20], [0, 20]], source.map(target), 2400, 1600)).toThrow('共线')
    expect(() => solveHomography(source, source.map(target).reverse(), 2400, 1600)).toThrow(/折叠|反转/)
  })

  it('薄板样条精确拟合六点且给出连续的双向内部网格', () => {
    const source: XY[] = [[0, 0], [2400, 0], [2400, 1600], [0, 1600], [1200, 750], [600, 1100]]
    const dest = source.map(([x, y], i): XY => [anchor[0] + (x + (i === 4 ? 30 : 0)) * 1e-5,
      anchor[1] - (y + (i === 5 ? 45 : 0)) * 1e-5])
    const solved = solveThinPlateSpline(source, dest, 2400, 1600)
    source.forEach((px, i) => solved.mapPixelToGeo(px).forEach((value, axis) => expect(value).toBeCloseTo(dest[i][axis], 11)))
    const inner: XY = [800, 900]
    const projected = solved.mapPixelToGeo(inner)
    expect(projected[0]).toBeGreaterThan(anchor[0] + .008)
    solved.mapGeoToPixel(projected).forEach((value, i) => expect(value).toBeCloseTo(inner[i], 6))
    const overlay = previewOverlay(plan, { opacity: .55, transform_mode: 'tps',
      control_points: source.map((pixel, i) => ({ pixel, geo: dest[i] })) }, anchor)!
    const grid = sampleOverlayGrid(overlay, 3, 16)
    expect(grid).toHaveLength(17)
    expect(grid[9]).toHaveLength(4)
    expect(grid[9][1]).toEqual(projected)
    expect(() => solveThinPlateSpline(source.slice(1), dest.slice(1), 2400, 1600)).toThrow('6')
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

describe('供电片区显示轮廓', () => {
  it('闭合多部件外环并去掉孔洞和相邻重复点，原始几何保持完整', () => {
    const small = rectangle(113.02, 22.01, 113.021, 22.011).coordinates
    const area: Area = { type: 'MultiPolygon', coordinates: [holed.coordinates, small] }
    const original = structuredClone(area)
    const smoothed = polygons(smoothZoneOutline(area))
    expect(smoothed).toHaveLength(2)
    for (const [outer, ...holes] of smoothed) {
      expect(holes).toHaveLength(0)
      expect(outer.length).toBeGreaterThanOrEqual(4)
      expect(outer[0]).toEqual(outer.at(-1))
    }
    expect(area).toEqual(original)
    const ring: XY[] = [[0, 0], [1e-13, 0], [1, 0], [1, 1], [0, 1]]
    expect(polygons(smoothZoneOutline({ type: 'Polygon', coordinates: [ring] }))[0][0]).toEqual(rectangle(0, 0, 1, 1).coordinates[0])
  })

  it('相邻平台矩形保留精确四角和共同边界', () => {
    const left = rectangle(0, 0, 1, 1), right = rectangle(1, 0, 2, 1)
    expect(smoothZoneOutline(left)).toEqual(left)
    expect(smoothZoneOutline(right)).toEqual(right)
  })

  it('阶梯边去除像素抖动，仍位于原始外接矩形内', () => {
    const steps: XY[] = Array.from({ length: 100 }, (_, i): XY[] => [[i + 1, i], [i + 1, i + 1]]).flat()
    const ring: XY[] = [[0, 0], ...steps, [100, -10], [0, -10], [0, 0]]
    const [outer] = polygons(smoothZoneOutline({ type: 'Polygon', coordinates: [ring] }))[0]
    expect(outer.length).toBeLessThan(ring.length / 3)
    expect(outer[0]).toEqual(outer.at(-1))
    expect(outer.every(([x, y]) => x >= 0 && x <= 100 && y >= -10 && y <= 100)).toBe(true)
  })
})
