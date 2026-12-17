import polygonClipping from 'polygon-clipping'
import Polygon from 'ol/geom/Polygon.js'
import type { Area, ControlPoint, Overlay, Parcel, Period, Preflight, RasterMapping, Registration, SkeletonMatch, XY } from './types'

const { intersection, union } = polygonClipping
type Multi = XY[][][]
export const polygons = (area: Area): Multi => area.type === 'Polygon' ? [area.coordinates] : area.coordinates

function ringArea(ring: XY[]) {
  const [ox, oy] = ring[0] ?? [0, 0]
  let sum = 0
  for (let i = 1; i < ring.length; i++) {
    const [ax, ay] = ring[i - 1]
    const [bx, by] = ring[i]
    sum += (ax - ox) * (by - oy) - (bx - ox) * (ay - oy)
  }
  return Math.abs(sum) / 2
}

function polygonArea([outer, ...holes]: XY[][]) {
  return outer ? Math.max(0, ringArea(outer) - holes.reduce((sum, hole) => sum + ringArea(hole), 0)) : 0
}

function midpointOfRingExtent(ring: XY[]) {
  const extent = ring.reduce(([west, south, east, north], [x, y]) =>
    [Math.min(west, x), Math.min(south, y), Math.max(east, x), Math.max(north, y)],
  [Infinity, Infinity, -Infinity, -Infinity])
  return extent
}

const squaredDistance = (a: XY, b: XY) => (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2
const interpolate = (a: XY, b: XY, t: number): XY => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]

function simplifyLine(points: XY[], tolerance: number) {
  const keep = new Set([0, points.length - 1])
  const stack = [[0, points.length - 1]]
  while (stack.length) {
    const [first, last] = stack.pop()!
    const a = points[first], b = points[last]
    const length = squaredDistance(a, b)
    let max = tolerance ** 2, split = first
    for (let i = first + 1; i < last; i++) {
      const p = points[i]
      const t = length ? ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / length : 0
      const distance = squaredDistance(p, interpolate(a, b, Math.max(0, Math.min(1, t))))
      if (distance > max) { max = distance; split = i }
    }
    if (split !== first) {
      keep.add(split)
      stack.push([first, split], [split, last])
    }
  }
  return points.filter((_, index) => keep.has(index))
}

function smoothOuterRing(outer: XY[]) {
  const [west, south, east, north] = midpointOfRingExtent(outer)
  const span = Math.max(east - west, north - south)
  if (!(span > 0)) return []
  const epsilon2 = Math.max(1e-12, span * 1e-9) ** 2
  let points: XY[] = []
  for (const p of outer) {
    if (!points.length || squaredDistance(p, points.at(-1)!) > epsilon2) points.push([...p])
  }
  if (points.length > 1 && squaredDistance(points[0], points.at(-1)!) <= epsilon2) points.pop()
  if (points.length < 3) return []
  const closed = () => [...points, points[0]]
  if (points.length <= 4) return closed()

  const lengths = points.map((p, i) => Math.sqrt(squaredDistance(p, points[(i + 1) % points.length])))
  const median = lengths.slice().sort((a, b) => a - b)[Math.floor(lengths.length / 2)]
  const tolerance = Math.min(span * .015, median * .8)
  const opposite = points.reduce((best, p, i) => squaredDistance(p, points[0]) > squaredDistance(points[best], points[0]) ? i : best, 0)
  const simplified = [...simplifyLine(points.slice(0, opposite + 1), tolerance).slice(0, -1),
    ...simplifyLine([...points.slice(opposite), points[0]], tolerance).slice(0, -1)]
  if (simplified.length < 3) return closed()
  points = simplified
  if (points.length <= 4) return closed()

  // Preserve established corners. Each cut is limited to a few raster steps even on a long edge.
  for (let pass = 0; pass < 2; pass++) {
    points = points.flatMap((p, i, ring) => {
      const prev = ring[(i + ring.length - 1) % ring.length], next = ring[(i + 1) % ring.length]
      const a = Math.sqrt(squaredDistance(p, prev)), b = Math.sqrt(squaredDistance(p, next))
      if (Math.min(a, b) > 4 * median) return [p]
      return [interpolate(p, prev, Math.min(.22, tolerance / a)), interpolate(p, next, Math.min(.22, tolerance / b))]
    })
  }
  return closed()
}

export function smoothZoneOutline(area: Area): Area {
  const parts = polygons(area).flatMap(([outer]) => {
    if (!outer?.length) return []
    const ring = smoothOuterRing(outer)
    return ring.length >= 4 && ringArea(ring) > 0 ? [[ring]] : []
  })
  return area.type === 'Polygon' ? { type: 'Polygon', coordinates: parts[0] ?? [] }
    : { type: 'MultiPolygon', coordinates: parts }
}

function insideRing([x, y]: XY, ring: XY[]) {
  let inside = false
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [ax, ay] = ring[i]
    const [bx, by] = ring[j]
    if ((ay > y) !== (by > y) && x < (bx - ax) * (y - ay) / (by - ay) + ax) inside = !inside
  }
  return inside
}

export function insidePolygon(point: XY, [outer, ...holes]: XY[][]) {
  return insideRing(point, outer) && !holes.some(hole => insideRing(point, hole))
}

function lattice(polygon: XY[][], spacing: number) {
  const [west, south, east, north] = midpointOfRingExtent(polygon[0])
  // Longitude spacing compensates for meridian convergence so the lattice is near-square in metres.
  const widthScale = Math.max(0.001, Math.cos((south + north) * Math.PI / 360))
  const nx = Math.max(1, Math.min(32, Math.ceil((east - west) * widthScale / spacing)))
  const ny = Math.max(1, Math.min(32, Math.ceil((north - south) / spacing)))
  const points: XY[] = []
  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      const center: XY = [west + (i + .5) * (east - west) / nx, south + (j + .5) * (north - south) / ny]
      if (insidePolygon(center, polygon)) points.push(center)
    }
  }
  if (!points.length) {
    const [x, y] = new Polygon(polygon).getInteriorPoint().getCoordinates()
    points.push([x, y])
  }
  return points
}

function localArea(polygon: XY[][]) {
  const [, south, , north] = midpointOfRingExtent(polygon[0])
  return polygonArea(polygon) * Math.max(0.001, Math.cos((south + north) * Math.PI / 360))
}

export function sampleParcel(area: Area, dcMw: number, target = 49) {
  const parts = polygons(area).map(polygon => ({ polygon, area: localArea(polygon) })).filter(part => part.area > 0)
  const total = parts.reduce((sum, part) => sum + part.area, 0)
  if (!total || !(dcMw > 0)) return []
  const spacing = Math.sqrt(total / Math.max(1, target))
  const samples = parts.flatMap(part => {
    const points = lattice(part.polygon, spacing)
    const weight = dcMw * (part.area / total) / points.length
    return points.map(coordinate => ({ coordinate, weight }))
  })
  const last = samples.at(-1)!
  last.weight = dcMw - samples.slice(0, -1).reduce((sum, point) => sum + point.weight, 0)
  return samples
}

export type Allocation = { parcel: Parcel; zoneId: string | null }
export function allocations(period: Period): Allocation[] {
  return [
    ...Object.entries(period.zones).flatMap(([zoneId, zone]) => (zone.zone.parcels ?? []).map(parcel => ({ parcel, zoneId }))),
    ...period.unassigned_parcels.map(parcel => ({ parcel, zoneId: null })),
  ]
}

export function summarizeArea(selection: Area, rows: Allocation[]) {
  let total = 0
  let dc = 0
  const ids = new Set<string>()
  const [x1, y1, x2, y2] = areaExtent(selection)
  for (const { parcel } of rows) {
    if (!parcel.geometry) continue
    const [a1, b1, a2, b2] = areaExtent(parcel.geometry)
    if (a2 <= x1 || a1 >= x2 || b2 <= y1 || b1 >= y2) continue
    const source = polygons(parcel.geometry)
    const area = source.reduce((sum, part) => sum + polygonArea(part), 0)
    if (!area) continue
    const overlap = intersection(source, polygons(selection)).reduce((sum, part) => sum + polygonArea(part), 0)
    if (overlap <= area * 1e-12) continue
    const share = Math.min(1, overlap / area)
    total += parcel.total_load_mw * share
    dc += parcel.dc_load_mw * share
    ids.add(parcel.id)
  }
  return { count: ids.size, total, dc, penetration: total > 0 ? dc / total : null }
}

export function areaExtent(area: Area) {
  return polygons(area).reduce(([west, south, east, north], [outer]) => {
    const [x1, y1, x2, y2] = midpointOfRingExtent(outer)
    return [Math.min(west, x1), Math.min(south, y1), Math.max(east, x2), Math.max(north, y2)]
  }, [Infinity, Infinity, -Infinity, -Infinity])
}

export function footprint(parcels: Parcel[]): Area | null {
  const shapes = parcels.flatMap(parcel => parcel.geometry ? [polygons(parcel.geometry)] : [])
  if (!shapes.length) return null
  return { type: 'MultiPolygon', coordinates: union(shapes[0], ...shapes.slice(1)) }
}

const radians = Math.PI / 180
const eccentricitySquared = 1 - (1 - 1 / 298.257222101) ** 2
const equatorialRadius = 6378137

// Match backend/ingest/geo_transform.py at the latitude of the drawing's center.
function metresPerDegree(latitude: number): XY {
  const phi = latitude * radians
  const q = 1 - eccentricitySquared * Math.sin(phi) ** 2
  return [radians * equatorialRadius * Math.cos(phi) / Math.sqrt(q),
    radians * equatorialRadius * (1 - eccentricitySquared) / q ** 1.5]
}

export function overlayAxes([a, b, c, d]: XY[]) {
  // Average opposing edges, as in the backend's least-squares fit of four corners.
  const axis = (i: number) => [(a[i] + b[i] + c[i] + d[i]) / 4,
    ((b[i] - a[i]) + (c[i] - d[i])) / 2, ((d[i] - a[i]) + (c[i] - b[i])) / 2]
  const [lon, ux, vx] = axis(0)
  const [lat, uy, vy] = axis(1)
  return { center: [lon, lat] as XY, horizontal: [ux, uy] as XY, vertical: [vx, vy] as XY }
}

function validLonLat([lon, lat]: XY) {
  return Math.abs(lon) <= 180 && Math.abs(lat) < 90
}

export function previewOverlay(plan: Preflight, registration: Registration, anchor: XY): Overlay | null {
  const src = 'data:image/png;base64,' + plan.preview_base64
  const w = plan.width_px
  const h = plan.height_px
  const base = { src, opacity: registration.opacity, width: w, height: h }
  const points = registration.control_points
  if (points?.length) {
    const solve = registration.transform_mode === 'tps' ? solveThinPlateSpline : solveHomography
    const mapping = solve(points.map(point => point.pixel), points.map(point => point.geo), w, h)
    return { ...base, corners: mapping.corners, mapping }
  }
  if (registration.corners) {
    const mapping = registration.transform_mode === 'homography'
      ? solveHomography(imageCorners(w, h), registration.corners, w, h) : undefined
    return { ...base, corners: mapping?.corners ?? registration.corners, mapping }
  }
  const mpp = registration.m_per_pixel ?? (registration.width_m == null && registration.height_m == null ? plan.scale.m_per_pixel : null)
  const widthScale = registration.width_m != null ? registration.width_m / w : mpp
  const sy = registration.height_m != null ? registration.height_m / h : widthScale
  const sx = widthScale ?? sy
  if (!(Number(sx) > 0 && Number(sy) > 0)) return null
  const lon = registration.center_lon ?? anchor[0]
  const lat = registration.center_lat ?? anchor[1]
  if (!validLonLat([lon, lat])) return null
  const [dx, dy] = metresPerDegree(lat)
  const angle = (registration.rotation_deg ?? 0) * radians
  const corners: XY[] = [[-w / 2, -h / 2], [w / 2, -h / 2], [w / 2, h / 2], [-w / 2, h / 2]]
  return {
    ...base,
    corners: corners.map(([a, b]) => {
      const x = a * Number(sx)
      const y = b * Number(sy)
      return [lon + (x * Math.cos(angle) - y * Math.sin(angle)) / dx,
        lat + (-x * Math.sin(angle) - y * Math.cos(angle)) / dy]
    }),
  }
}

export type RegistrationPosition = Required<Pick<Registration, 'center_lon' | 'center_lat' | 'm_per_pixel' | 'rotation_deg'>>
export type RegistrationMode = 'uniform' | 'free-transform'
export type RegistrationMethod = 'control-4' | 'control-6' | 'skeleton'
export type MapViewport = { center: XY; widthMetres: number }
export type RegistrationPreview = {
  current: Registration; pairs: ControlPoint[]; pendingPixel?: XY; picking: boolean; pointLimit: number
  skeleton?: SkeletonMatch
}

function imageAxes(overlay: Overlay) {
  const { center, horizontal: [ux, uy], vertical: [vx, vy] } = overlayAxes(overlay.corners)
  const determinant = ux * vy - uy * vx
  if (!(Math.abs(determinant) > Math.hypot(ux, uy) * Math.hypot(vx, vy) * 1e-10)) {
    throw new Error('图纸边界无法配准，请检查比例尺或四角控制点。')
  }
  return { center, ux, uy, vx, vy, determinant }
}

// Returns image fractions from the center, with positive axes right and down.
export function overlayImageOffset(overlay: Overlay, [lon, lat]: XY): XY {
  const { center, ux, uy, vx, vy, determinant } = imageAxes(overlay)
  const x = lon - center[0]
  const y = lat - center[1]
  return [(x * vy - y * vx) / determinant, (ux * y - uy * x) / determinant]
}

export function registrationPosition(plan: Preflight, overlay: Overlay): RegistrationPosition {
  const { center, ux, uy, determinant } = imageAxes(overlay)
  const [dx, dy] = metresPerDegree(center[1])
  return {
    center_lon: center[0], center_lat: center[1],
    m_per_pixel: Math.sqrt(Math.abs(determinant) * dx * dy / (plan.width_px * plan.height_px)),
    rotation_deg: -Math.atan2(uy * dy, ux * dx) / radians,
  }
}

function checkedPosition(plan: Preflight, position: RegistrationPosition) {
  const overlay = previewOverlay(plan, { ...position, opacity: 1 }, [0, 0])
  if (!(position.m_per_pixel > 1e-5) || !overlay?.corners.every(validLonLat)) {
    throw new Error('配准后的比例尺或经纬度超出有效范围。')
  }
  return position
}

export function moveRegistration(plan: Preflight, position: RegistrationPosition,
  { offset = [0, 0], metres = [0, 0], scale = 1, rotation = 0 }: { offset?: XY; metres?: XY; scale?: number; rotation?: number }) {
  const [dx, dy] = metresPerDegree(position.center_lat)
  return checkedPosition(plan, {
    center_lon: position.center_lon + offset[0] + metres[0] / dx,
    center_lat: position.center_lat + offset[1] + metres[1] / dy,
    m_per_pixel: position.m_per_pixel * scale,
    rotation_deg: position.rotation_deg + rotation,
  })
}

export function localOffset(center: XY, point: XY): XY {
  const [dx, dy] = metresPerDegree(center[1])
  return [(point[0] - center[0]) * dx, (point[1] - center[1]) * dy]
}

export const imageCorners = (width: number, height: number): XY[] => [[0, 0], [width, 0], [width, height], [0, height]]

function centroid(points: XY[]): XY {
  return [0, 1].map(axis => points.reduce((sum, point) => sum + point[axis], 0) / points.length) as XY
}

function linearSolve(matrix: number[][], values: number[][]) {
  const system = matrix.map((row, i) => [...row, ...values[i]])
  const n = matrix.length
  for (let column = 0; column < n; column++) {
    let pivot = column
    for (let i = column + 1; i < n; i++) {
      if (Math.abs(system[i][column]) > Math.abs(system[pivot][column])) pivot = i
    }
    ;[system[column], system[pivot]] = [system[pivot], system[column]]
    const row = system[column]
    const divisor = row[column]
    if (!(Math.abs(divisor) > 1e-12)) throw new Error('控制点重合或共线，请选取分布更广的地标。')
    for (let j = column; j < row.length; j++) row[j] /= divisor
    for (let i = 0; i < n; i++) {
      if (i === column) continue
      const factor = system[i][column]
      for (let j = column; j < row.length; j++) system[i][j] -= factor * row[j]
    }
  }
  return system.map(row => row.slice(n))
}

function hasCollinearTriple(points: XY[]) {
  return points.some(([x, y], i) => points.slice(i + 1).some(([u, v], j) =>
    points.slice(i + j + 2).some(([a, b]) =>
      Math.abs((u - x) * (b - y) - (v - y) * (a - x)) <= 1e-10 * Math.hypot(u - x, v - y) * Math.hypot(a - x, b - y))))
}

function registrationFrame(srcPx: XY[], dstGeo: XY[], width: number, height: number, min: number) {
  if (srcPx.length !== dstGeo.length || srcPx.length < min || (min === 4 && srcPx.length !== 4)) {
    throw new Error(min === 4 ? '透视配准需要 4 组控制点。' : '薄板样条配准至少需要 6 组控制点。')
  }
  if (!(width > 0 && height > 0) || !srcPx.every(([x, y]) => x >= 0 && x <= width && y >= 0 && y <= height)) {
    throw new Error('图上控制点须位于图纸范围内。')
  }
  if (!dstGeo.every(validLonLat)) throw new Error('实地控制点的经纬度超出有效范围。')
  const unique = (points: XY[]) => new Set(points.map(point => point.join(','))).size === points.length
  if (!unique(srcPx) || !unique(dstGeo)) throw new Error('控制点重合，请重新选点。')
  const center = centroid(dstGeo)
  const units = metresPerDegree(center[1])
  const toGeo = ([x, y]: XY): XY => [center[0] + x / units[0], center[1] + y / units[1]]
  const toMetric = ([x, y]: XY): XY => [(x - center[0]) * units[0], (y - center[1]) * units[1]]
  const targets = dstGeo.map(toMetric)
  const columns = srcPx.map(([x, y]) => [x / width, y / height, 1])
  const transpose = [0, 1, 2].map(j => columns.map(row => row[j]))
  const dot = (a: number[], b: number[]) => a.reduce((sum, value, i) => sum + value * b[i], 0)
  const fit = linearSolve(transpose.map(col => transpose.map(other => dot(col, other))),
    transpose.map(col => [dot(col, targets.map(p => p[0])), dot(col, targets.map(p => p[1]))]))
  const residual = columns.reduce((sum, row, i) =>
    sum + squaredDistance([dot(row, fit.map(p => p[0])), dot(row, fit.map(p => p[1]))], targets[i]), 0)
  return { toGeo, toMetric, targets, rmseMetres: Math.sqrt(residual / srcPx.length) }
}

type MapCoordinate = (point: XY) => XY
function jacobian(forward: MapCoordinate, [x, y]: XY) {
  const delta = .01
  const left = forward([x - delta, y]), right = forward([x + delta, y])
  const top = forward([x, y - delta]), bottom = forward([x, y + delta])
  const a = (right[0] - left[0]) / (2 * delta), b = (bottom[0] - top[0]) / (2 * delta)
  const c = (right[1] - left[1]) / (2 * delta), d = (bottom[1] - top[1]) / (2 * delta)
  return { a, b, c, d, det: a * d - b * c }
}

function rasterMapping(width: number, height: number, forward: MapCoordinate, inverse: MapCoordinate,
  frame: ReturnType<typeof registrationFrame>, extraChecks: XY[] = []): RasterMapping {
  const corners = imageCorners(width, height)
  const center: XY = [width / 2, height / 2]
  const mapPixelToGeo = (px: XY) => frame.toGeo(forward(px))
  for (const point of [center, ...corners, ...extraChecks]) {
    if (!(jacobian(forward, point).det < 0) || !validLonLat(mapPixelToGeo(point))) {
      throw new Error('配准发生折叠、反转或越界，请检查控制点。')
    }
  }
  return { mapPixelToGeo, mapGeoToPixel: geo => inverse(frame.toMetric(geo)), corners: corners.map(mapPixelToGeo),
    rmseMetres: frame.rmseMetres, mPerPixel: Math.sqrt(-jacobian(forward, center).det) }
}

export function solveHomography(srcPx: XY[], dstGeo: XY[], width: number, height: number): RasterMapping {
  const frame = registrationFrame(srcPx, dstGeo, width, height, 4)
  if (hasCollinearTriple(srcPx) || hasCollinearTriple(frame.targets)) {
    throw new Error('透视配准的任意三组图上或实地控制点不得共线。')
  }
  const system = srcPx.flatMap(([px, py], i) => {
    const x = px / width, y = py / height
    const [u, v] = frame.targets[i]
    return [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
  })
  const [a, b, c, d, e, f, g, h] = linearSolve(system, frame.targets.flatMap(([u, v]) => [[u], [v]])).flat()
  const w = ([x, y]: XY) => 1 + g * x / width + h * y / height
  if (imageCorners(width, height).some(point => w(point) <= 1e-9)) throw new Error('透视变换发生折叠或反转。')
  return rasterMapping(width, height, ([x, y]) => {
    const z = w([x, y])
    return [(a * x / width + b * y / height + c) / z, (d * x / width + e * y / height + f) / z]
  }, ([u, v]) => {
    const aa = a - u * g, bb = b - u * h, cc = d - v * g, dd = e - v * h
    const determinant = aa * dd - bb * cc
    return [width * ((u - c) * dd - bb * (v - f)) / determinant,
      height * (aa * (v - f) - cc * (u - c)) / determinant]
  }, frame)
}

function spline(source: XY[], target: XY[]): MapCoordinate {
  const origin = centroid(source)
  const scale = Math.max(...source.map(point => Math.sqrt(squaredDistance(point, origin))))
  const tail = ([x, y]: XY) => [1, (x - origin[0]) / scale, (y - origin[1]) / scale]
  const radial = (a: XY, b: XY) => {
    const r2 = squaredDistance(a, b)
    return r2 ? .5 * r2 * Math.log(r2) : 0
  }
  const polynomial = source.map(tail)
  const matrix = source.map((p, i) => [...source.map((q, j) => radial(p, q) + (i === j ? 1e-6 : 0)), ...polynomial[i]])
  for (let term = 0; term < 3; term++) matrix.push([...polynomial.map(row => row[term]), 0, 0, 0])
  const coefficients = linearSolve(matrix, [...target, [0, 0], [0, 0], [0, 0]])
  return point => {
    const basis = [...source.map(p => radial(p, point)), ...tail(point)]
    return coefficients.reduce<XY>((sum, [x, y], i) => [sum[0] + x * basis[i], sum[1] + y * basis[i]], [0, 0])
  }
}

export function solveThinPlateSpline(srcPx: XY[], dstGeo: XY[], width: number, height: number): RasterMapping {
  const frame = registrationFrame(srcPx, dstGeo, width, height, 6)
  const forward = spline(srcPx, frame.targets)
  const estimateInverse = spline(frame.targets, srcPx)
  const checks = [...srcPx]
  for (let x = 0; x <= 8; x++) for (let y = 0; y <= 8; y++) checks.push([width * x / 8, height * y / 8])
  return rasterMapping(width, height, forward, point => {
    let pixel = estimateInverse(point)
    for (let i = 0; i < 7; i++) {
      const [u, v] = forward(pixel)
      const dx = point[0] - u, dy = point[1] - v
      const { a, b, c, d, det } = jacobian(forward, pixel)
      if (Math.hypot(dx, dy) < 1e-6 || !(det < 0)) break
      pixel = [pixel[0] + (d * dx - b * dy) / det, pixel[1] + (a * dy - c * dx) / det]
    }
    return pixel
  }, frame, checks)
}

export function overlayPixelToGeo(overlay: Overlay, px: XY): XY {
  if (overlay.mapping) return overlay.mapping.mapPixelToGeo(px)
  const { center, horizontal, vertical } = overlayAxes(overlay.corners)
  const u = px[0] / (overlay.width ?? 1) - .5, v = px[1] / (overlay.height ?? 1) - .5
  return [center[0] + u * horizontal[0] + v * vertical[0], center[1] + u * horizontal[1] + v * vertical[1]]
}

export function overlayGeoToPixel(overlay: Overlay, geo: XY): XY {
  if (overlay.mapping) return overlay.mapping.mapGeoToPixel(geo)
  const [u, v] = overlayImageOffset(overlay, geo)
  return [(u + .5) * (overlay.width ?? 1), (v + .5) * (overlay.height ?? 1)]
}

export function sampleOverlayGrid(overlay: Overlay, cols = 8, rows = 8) {
  return Array.from({ length: rows + 1 }, (_, y) => Array.from({ length: cols + 1 }, (_, x) =>
    overlayPixelToGeo(overlay, [x / cols * (overlay.width ?? 1), y / rows * (overlay.height ?? 1)])))
}

export function transformRegistration(overlay: Overlay, current: Registration,
  { offset = [0, 0], metres = [0, 0], scale = 1, rotation = 0 }: { offset?: XY; metres?: XY; scale?: number; rotation?: number }) {
  const center = overlayPixelToGeo(overlay, [(overlay.width ?? 1) / 2, (overlay.height ?? 1) / 2])
  const [dx, dy] = metresPerDegree(center[1])
  const a = Math.cos(rotation * radians) * scale, b = Math.sin(rotation * radians) * scale
  const move = (geo: XY): XY => {
    const [x, y] = localOffset(center, geo)
    return [center[0] + offset[0] + (x * a + y * b + metres[0]) / dx,
      center[1] + offset[1] + (-x * b + y * a + metres[1]) / dy]
  }
  return { opacity: current.opacity, transform_mode: current.transform_mode, corners: overlay.corners.map(move),
    control_points: current.control_points?.map(point => ({ pixel: point.pixel, geo: move(point.geo) })) }
}
