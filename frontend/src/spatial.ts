import polygonClipping from 'polygon-clipping'
import Polygon from 'ol/geom/Polygon.js'
import type { Area, Overlay, Parcel, Period, Preflight, Registration, XY } from './types'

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
  if (registration.corners) return { src, corners: registration.corners, opacity: registration.opacity }
  const mpp = registration.m_per_pixel ?? (registration.width_m == null && registration.height_m == null ? plan.scale.m_per_pixel : null)
  const w = plan.width_px
  const h = plan.height_px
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
    src, opacity: registration.opacity,
    corners: corners.map(([a, b]) => {
      const x = a * Number(sx)
      const y = b * Number(sy)
      return [lon + (x * Math.cos(angle) - y * Math.sin(angle)) / dx,
        lat + (-x * Math.sin(angle) - y * Math.cos(angle)) / dy]
    }),
  }
}

export type RegistrationPosition = Required<Pick<Registration, 'center_lon' | 'center_lat' | 'm_per_pixel' | 'rotation_deg'>>
export type RegistrationMode = 'paper' | 'map' | 'two-point'
export type RegistrationPreview = { plan: Preflight; current: Registration }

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

export function solveTwoPointRegistration(plan: Preflight, current: Registration, anchor: XY,
  imagePointA: XY, mapTargetA: XY, imagePointB: XY, mapTargetB: XY): RegistrationPosition {
  const overlay = previewOverlay(plan, current, anchor)
  if (!overlay) throw new Error('请先设置图纸比例尺或四角控制点。')
  const [uA, vA] = overlayImageOffset(overlay, imagePointA)
  const [uB, vB] = overlayImageOffset(overlay, imagePointB)
  // Use image pixels measured from the center, with positive y pointing north.
  const x = uA * plan.width_px
  const y = -vA * plan.height_px
  const u = (uB - uA) * plan.width_px
  const v = (vA - vB) * plan.height_px
  const distanceSquared = u * u + v * v
  if (!(distanceSquared > 1)) throw new Error('两个图上地标需相距超过 1 像素，请选取更远的地标。')
  if (![mapTargetA, mapTargetB].every(validLonLat)) throw new Error('底图地标的经纬度超出有效范围。')

  // The target vector's metric length depends on the new center latitude.
  // Recompute the similarity transform until its implied center is stable.
  let latitude = (mapTargetA[1] + mapTargetB[1]) / 2
  for (let i = 0; i < 32; i++) {
    const [dx, dy] = metresPerDegree(latitude)
    const east = (mapTargetB[0] - mapTargetA[0]) * dx
    const north = (mapTargetB[1] - mapTargetA[1]) * dy
    const a = (u * east + v * north) / distanceSquared
    const b = (u * north - v * east) / distanceSquared
    const center_lat = mapTargetA[1] - (b * x + a * y) / dy
    if (Math.abs(center_lat - latitude) < 1e-12) {
      if (!(Math.hypot(east, north) > 1)) throw new Error('两个底图地标需相距超过 1 米。')
      return checkedPosition(plan, {
        center_lon: mapTargetA[0] - (a * x - b * y) / dx, center_lat,
        m_per_pixel: Math.hypot(a, b), rotation_deg: -Math.atan2(b, a) / radians,
      })
    }
    if (!(Math.abs(center_lat) < 90)) break
    latitude = center_lat
  }
  throw new Error('无法求得有效的图心，请选取相距较远的图上地标并核对底图位置。')
}
