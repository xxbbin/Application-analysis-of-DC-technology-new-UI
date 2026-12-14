<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch, watchPostEffect } from 'vue'
import Feature from 'ol/Feature.js'
import Map from 'ol/Map.js'
import View from 'ol/View.js'
import { defaults as controls } from 'ol/control/defaults.js'
import ScaleLine from 'ol/control/ScaleLine.js'
import { primaryAction } from 'ol/events/condition.js'
import { createEmpty, extend, getCenter, isEmpty } from 'ol/extent.js'
import GeoJSON from 'ol/format/GeoJSON.js'
import Geometry from 'ol/geom/Geometry.js'
import LineString from 'ol/geom/LineString.js'
import Point from 'ol/geom/Point.js'
import Draw from 'ol/interaction/Draw.js'
import PointerInteraction from 'ol/interaction/Pointer.js'
import Heatmap from 'ol/layer/Heatmap.js'
import ImageLayer from 'ol/layer/Image.js'
import LayerGroup from 'ol/layer/Group.js'
import VectorLayer from 'ol/layer/Vector.js'
import { getArea } from 'ol/sphere.js'
import { transform, transformExtent } from 'ol/proj.js'
import ImageCanvas from 'ol/source/ImageCanvas.js'
import VectorSource from 'ol/source/Vector.js'
import Circle from 'ol/style/Circle.js'
import Fill from 'ol/style/Fill.js'
import Stroke from 'ol/style/Stroke.js'
import Style from 'ol/style/Style.js'
import Text from 'ol/style/Text.js'
import { createBasemap, DATA_CRS, VIEW_CRS } from '../basemap'
import { noDataColor, num, pct, penetrationBuckets, penetrationColor, recommendedPoints, tierColor, tierText, tiers } from '../presentation'
import { allocations, footprint, localOffset, moveRegistration, overlayAxes, overlayImageOffset, registrationPosition,
  sampleParcel, solveTwoPointRegistration, summarizeArea, type Allocation, type RegistrationMode, type RegistrationPosition,
  type RegistrationPreview } from '../spatial'
import type { Area, Basemap, Overlay, Parcel, Period, Perspective, PointDCRecommendation, SearchItem, ViewMode, XY } from '../types'

const props = defineProps<{
  period?: Period; perspective: Perspective; mode: ViewMode; basemap: Basemap; zoneId: string
  anchor: XY; overlay?: Overlay | null; previewing: boolean; grayFraction: number; project: string
  registration?: RegistrationPreview | null; registrationMode: RegistrationMode
  hasRegisteredOverlay: boolean; showRegisteredOverlay: boolean; registeredOpacity: number
}>()
const emit = defineEmits<{
  parcel: [Allocation]; point: [PointDCRecommendation]; zone: [string]; economy: []
  'registration-change': [RegistrationPosition]; 'update:registrationMode': [RegistrationMode]
  'update:showRegisteredOverlay': [boolean]; 'update:registeredOpacity': [number]
}>()
const frame = ref<HTMLElement>()
const target = ref<HTMLElement>()
const tooltip = ref<HTMLElement>()
const hover = shallowRef<{ pixel: number[]; parcel: Parcel | PointDCRecommendation; point?: PointDCRecommendation }>()
const radius = ref(17)
const blur = ref(23)
const drawing = ref(false)
const tileWarning = ref(false)
const fallbackHeat = ref(false)
const selection = ref<Area>()
const selectionError = ref('')
const selectionArea = computed(() => selection.value ? getArea(format.readGeometry(selection.value), { projection: 'EPSG:4326' }) : 0)
const rows = computed(() => props.period ? allocations(props.period) : [])
const summary = computed(() => {
  if (!selection.value) return null
  try { return summarizeArea(selection.value, rows.value) }
  catch { return null }
})
const zoneGeometries = computed(() => Object.entries(props.period?.zones ?? {}).map(([zoneId, result]) =>
  ({ zoneId, geometry: result.zone.geometry ?? footprint(result.zone.parcels ?? []) })))
const recommendations = computed(() => props.period ? recommendedPoints(props.period.point_dc_recommendations, props.perspective) : [])
const pointKey = (id: string, zone: string | null) => JSON.stringify([id, zone])
const pointsByParcel = computed(() => new globalThis.Map(recommendations.value.map(point =>
  [pointKey(point.parcel_id, point.zone_id), point])))
const hasGeography = computed(() => rows.value.some(row => row.parcel.geometry) ||
  zoneGeometries.value.some(zone => zone.geometry) || recommendations.value.some(point => point.center_lonlat || point.geometry))
const hybridByZone = computed(() => Object.fromEntries(Object.entries(props.period?.zones ?? {}).map(([id, zone]) =>
  [id, zone.candidates_by_perspective[props.perspective].HYBRID_AC_DC?.hybrid_split])))
const coresByZone = computed(() => Object.fromEntries(Object.entries(hybridByZone.value).map(([id, split]) =>
  [id, new Set(split?.dc_parcel_ids)])))

const orientation = { dataProjection: DATA_CRS, featureProjection: VIEW_CRS }
const format = new GeoJSON()
const parcels = new VectorSource<Feature<Geometry>>()
const zones = new VectorSource<Feature<Geometry>>()
const paths = new VectorSource<Feature<Geometry>>()
const points = new VectorSource<Feature<Point>>()
const directSupply = new VectorSource<Feature<Geometry>>()
const focused = new VectorSource<Feature<Geometry>>()
const drawn = new VectorSource()
const located = new VectorSource()
const base = new LayerGroup()
const delineation = new Style({ stroke: new Stroke({ color: '#215380', width: 2, lineDash: [6, 4] }),
  fill: new Fill({ color: '#4e97cb24' }), image: new Circle({ radius: 6, fill: new Fill({ color: '#174c79' }) }) })
let map: Map | undefined
let draw: Draw | undefined
let heat: Heatmap | undefined
let loadedImage: HTMLImageElement | undefined
let raster: HTMLImageElement | undefined
let imageUrl = ''
let normalizer = 1
let lastProject = ''
let hoveredPoint: PointDCRecommendation | undefined
let focusTimer: number | undefined

const areaFeature = (shape: Area) => new Feature(format.readGeometry(shape, orientation))
const project = (coord: XY) => transform(coord, DATA_CRS, VIEW_CRS)
const withAlpha = (hex: string, alpha: string) => hex + alpha
const styles = new globalThis.Map<string, Style>()
function cachedStyle(key: string, make: () => Style) {
  let style = styles.get(key)
  if (!style) { style = make(); styles.set(key, style) }
  return style
}

function hatchFill(color: string) {
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = 9
  const ctx = canvas.getContext('2d')!
  ctx.fillStyle = withAlpha(color, '45')
  ctx.fillRect(0, 0, 9, 9)
  ctx.strokeStyle = '#4f5d70a0'
  ctx.beginPath()
  ctx.moveTo(-2, 2); ctx.lineTo(2, -2)
  ctx.moveTo(0, 9); ctx.lineTo(9, 0)
  ctx.moveTo(7, 11); ctx.lineTo(11, 7)
  ctx.stroke()
  return ctx.createPattern(canvas, 'repeat') ?? color
}

const parcelLayer = new VectorLayer({
  source: parcels,
  style: feature => {
    const { parcel, zoneId } = feature.get('row') as Allocation
    const core = props.mode === 'recommendation' && coresByZone.value[zoneId ?? '']?.has(parcel.id)
    if (props.mode === 'recommendation' && !core) return undefined
    const hasLoad = parcel.dc_penetration != null && parcel.total_load_mw > 0
    const color = core ? '#008a88' : penetrationColor(hasLoad ? parcel.dc_penetration : null)
    const fill = props.mode === 'heat' ? '00' : core ? '55' : hasLoad ? 'dc' : '66'
    return cachedStyle('p' + color + fill + Boolean(core), () => new Style({
      fill: new Fill({ color: withAlpha(color, fill) }),
      stroke: new Stroke({ color: core ? '#006b65' : props.mode === 'heat' ? '#63819873' : hasLoad ? '#fffffff0' : '#ffffff80',
        width: core ? 2 : 1 }),
    }))
  },
})
const zoneLayer = new VectorLayer({
  source: zones, declutter: 'zones',
  style: (feature, resolution) => {
    const id = feature.getId() as string
    const zone = props.period?.zones[id]
    const decision = zone?.decisions[props.perspective]
    const tiered = props.mode === 'recommendation'
    const gray = tiered && decision?.is_gray_zone
    const selected = props.zoneId === id
    const color = tiered ? tierColor(decision) : '#517596'
    const label = (tiered || resolution < 54) ? (zone?.zone.zone_name || id) + (tiered ? '\n' + tierText(decision).split(' ')[0] : '') : ''
    return new Style({
      fill: new Fill({ color: gray ? cachedStyle('h' + color, () => new Style({ fill: new Fill({ color: hatchFill(color) }) })).getFill()!.getColor() : tiered ? withAlpha(color, '55') : '#567c9e08' }),
      stroke: new Stroke({ color, width: selected ? 2.5 : 1.25, lineDash: gray ? [6, 4] : undefined }),
      text: label ? new Text({ text: label, font: '600 12px system-ui', fill: new Fill({ color: '#1f3f60' }),
        stroke: new Stroke({ color: '#fff', width: 4 }), overflow: true, offsetY: tiered ? 0 : 12 }) : undefined,
    })
  },
})
const pathLayer = new VectorLayer({ source: paths, declutter: 'trunk' })
const pointLayer = new VectorLayer({
  source: directSupply, declutter: 'direct-supply',
  style: feature => {
    const point = feature.get('point') as PointDCRecommendation
    const active = point === hoveredPoint
    if (!(feature.getGeometry() instanceof Point)) return cachedStyle(active ? 'point-outline-hover' : 'point-outline', () => new Style({
      stroke: new Stroke({ color: '#c58a14', width: active ? 3 : 2 }), fill: new Fill({ color: '#ffcf4c34' }),
    }))
    return [
      cachedStyle(active ? 'point-hover' : 'point-badge', () => new Style({
        image: new Circle({ radius: active ? 10 : 7, fill: new Fill({ color: '#076e67' }),
          stroke: new Stroke({ color: '#ffcf55', width: active ? 4 : 3 }), declutterMode: 'none' }),
        zIndex: 1,
      })),
      new Style({ zIndex: 2, text: new Text({
        text: point.name || point.parcel_id, offsetY: -16, font: '600 11px system-ui',
        fill: new Fill({ color: '#114841' }), stroke: new Stroke({ color: '#ffffff', width: 4 }),
      }) }),
    ]
  },
})
const focusLayer = new VectorLayer({
  source: focused, style: new Style({
    fill: new Fill({ color: '#ffe07930' }), stroke: new Stroke({ color: '#0c5e72', width: 4 }),
    image: new Circle({ radius: 14, fill: new Fill({ color: '#00746a35' }), stroke: new Stroke({ color: '#f1b627', width: 3 }) }),
  }),
})
const selectionLayer = new VectorLayer({ source: drawn, style: delineation })
const searchLayer = new VectorLayer({ source: located, style: delineation })

const registrationActive = computed(() => Boolean(props.previewing && props.overlay && props.registration))
const aligning = computed(() => registrationActive.value && props.registrationMode === 'two-point')
const alignmentPoints = shallowRef<XY[]>([])
const alignmentLabels = ['图A', '实A', '图B', '实B']
const alignmentSteps = [
  '在控规图上点击第 1 个地标（图A）', '在天地图底图上点击该地标真实位置（实A）',
  '在控规图上点击第 2 个较远地标（图B）', '在天地图底图上点击该地标真实位置（实B）',
]
const pickingMapTarget = computed(() => aligning.value && alignmentPoints.value.length % 2 === 1)
const registrationError = ref('')
const registrationNotice = ref('')
const controlsSource = new VectorSource<Feature<Geometry>>({ wrapX: false })
const alignmentSource = new VectorSource<Feature<Geometry>>({ wrapX: false })
const controlsLayer = new VectorLayer({ source: controlsSource, zIndex: 3 })
const alignmentLayer = new VectorLayer({ source: alignmentSource, zIndex: 4 })
let paperDrag: { kind: 'move' | 'scale' | 'rotate'; plan: RegistrationPreview['plan']
  position: RegistrationPosition; start: XY } | undefined
let markerTimer: number | undefined

const controlLine = [
  new Style({ stroke: new Stroke({ color: '#fff', width: 3 }) }),
  new Style({ stroke: new Stroke({ color: '#174c79', width: 2, lineDash: [6, 4] }) }),
]
const scaleHandle = new Style({ zIndex: 1, image: new Circle({ radius: 6,
  fill: new Fill({ color: '#fff' }), stroke: new Stroke({ color: '#174c79', width: 2 }) }) })
const rotateHandle = new Style({ zIndex: 1, image: new Circle({ radius: 7,
  fill: new Fill({ color: '#174c79' }), stroke: new Stroke({ color: '#fff', width: 2 }) }) })
const alignmentLine = new Style({ stroke: new Stroke({ color: '#17616f', width: 2.5, lineDash: [6, 4] }) })

function imageSource(render: NonNullable<ConstructorParameters<typeof ImageCanvas>[0]>['canvasFunction']) {
  return new ImageCanvas({ projection: VIEW_CRS, ratio: 1, canvasFunction: render })
}
const overlaySource = imageSource((extent, resolution, pixelRatio, size) => {
  const canvas = document.createElement('canvas')
  canvas.width = size[0]; canvas.height = size[1]
  if (!raster || !props.overlay) return canvas
  const ctx = canvas.getContext('2d')!
  drawRegistrationRaster(ctx, raster, props.overlay, extent, pixelRatio / resolution)
  return canvas
})
const overlayLayer = new ImageLayer({ source: overlaySource, visible: false, className: 'ol-layer registration-layer' })

let geographicRaster: HTMLCanvasElement | undefined
const unproject = (coordinate: number[]): XY => transform(coordinate, VIEW_CRS, DATA_CRS) as XY

function drawRegistrationRaster(ctx: CanvasRenderingContext2D, image: HTMLImageElement, overlay: Overlay,
  extent: number[], pixelsPerMetre: number) {
  const { width, height } = ctx.canvas
  if (!width || !height) return
  const [west, north] = unproject([extent[0], extent[3]])
  const south = unproject([extent[0], extent[3] - height / pixelsPerMetre])[1]
  const { center, horizontal, vertical } = overlayAxes(overlay.corners)
  const xScale = pixelsPerMetre * project([1, 0])[0]
  const yScale = height / (south - north)
  const origin = center.map((value, i) => value - (horizontal[i] + vertical[i]) / 2)
  geographicRaster ??= document.createElement('canvas')
  geographicRaster.width = width
  geographicRaster.height = height
  const geographic = geographicRaster.getContext('2d')!
  geographic.setTransform(horizontal[0] * xScale / image.width, horizontal[1] * yScale / image.width,
    vertical[0] * xScale / image.height, vertical[1] * yScale / image.height,
    (origin[0] - west) * xScale, (origin[1] - north) * yScale)
  geographic.drawImage(image, 0, 0)

  // Mercator is linear in longitude. Warp only the latitude axis so clicks can
  // invert the same geographic affine transform used by the backend.
  let sourceY = 0
  for (let y = 0; y < height; y += 16) {
    const end = Math.min(y + 16, height)
    const nextY = end === height ? height : (unproject([extent[0], extent[3] - end / pixelsPerMetre])[1] - north) * yScale
    ctx.drawImage(geographicRaster, 0, sourceY, width, nextY - sourceY, 0, y, width, end - y)
    sourceY = nextY
  }
}

const heatCanvasSource = imageSource((extent, resolution, pixelRatio, size) => {
  const canvas = document.createElement('canvas')
  canvas.width = size[0]; canvas.height = size[1]
  const ctx = canvas.getContext('2d')!
  const r = (radius.value + blur.value) * pixelRatio
  ctx.globalCompositeOperation = 'lighter'
  for (const feature of points.getFeatures()) {
    const [x, y] = feature.getGeometry()!.getCoordinates()
    const px = (x - extent[0]) * pixelRatio / resolution
    const py = (extent[3] - y) * pixelRatio / resolution
    if (px < -r || py < -r || px > size[0] + r || py > size[1] + r) continue
    const alpha = feature.get('intensity') as number
    const gradient = ctx.createRadialGradient(px, py, 0, px, py, r)
    gradient.addColorStop(0, 'rgba(233, 77, 42,' + alpha + ')')
    gradient.addColorStop(radius.value / (radius.value + blur.value), 'rgba(238, 156, 35,' + alpha * .4 + ')')
    gradient.addColorStop(1, '#ffffff00')
    ctx.fillStyle = gradient
    ctx.fillRect(px - r, py - r, r * 2, r * 2)
  }
  return canvas
})
const heatCanvas = new ImageLayer({ source: heatCanvasSource, visible: false })

function syncOverlay() {
  overlayLayer.setVisible(Boolean(props.overlay))
  overlayLayer.setZIndex(props.previewing ? 1 : 0)
  const src = props.overlay?.src ?? ''
  if (imageUrl !== src) {
    imageUrl = src
    raster = undefined
    if (src) {
      const image = new Image()
      loadedImage = image
      image.onload = () => {
        if (loadedImage !== image || imageUrl !== src) return
        raster = image
        overlaySource.changed()
      }
      image.src = src
    }
  }
  overlaySource.changed()
}

function syncOverlayOpacity() {
  const opacity = props.overlay?.opacity ?? 0
  overlayLayer.setOpacity(aligning.value ? (pickingMapTarget.value ? Math.min(opacity, .22) : Math.max(opacity, .35)) : opacity)
}

function registrationHandles() {
  const resolution = map?.getView().getResolution()
  if (!registrationActive.value || props.registrationMode === 'map' || !props.overlay || !resolution) return
  const { center, horizontal, vertical } = overlayAxes(props.overlay.corners)
  const onImage = (u: number, v: number) => project([
    center[0] + u * horizontal[0] + v * vertical[0], center[1] + u * horizontal[1] + v * vertical[1],
  ])
  const corners = [[-.5, -.5], [.5, -.5], [.5, .5], [-.5, .5]]
  const top = onImage(0, -.5)
  const middle = project(center)
  const dx = top[0] - middle[0]
  const dy = top[1] - middle[1]
  const length = Math.hypot(dx, dy)
  if (!length) return
  const stem = 28 * resolution / length
  return {
    corners: corners.map(([u, v]) => onImage(u, v)),
    outline: () => corners.flatMap(([u, v], i) => {
      const [nextU, nextV] = corners[(i + 1) % corners.length]
      return Array.from({ length: 8 }, (_, step) => onImage(u + (nextU - u) * step / 8, v + (nextV - v) * step / 8))
    }),
    top, rotation: [top[0] + dx * stem, top[1] + dy * stem],
  }
}

function syncRegistrationHandles() {
  controlsSource.clear()
  const handles = registrationHandles()
  if (!handles) return
  const vertices = handles.outline()
  const outline = new Feature<Geometry>(new LineString([...vertices, vertices[0]]))
  outline.setStyle(controlLine)
  controlsSource.addFeature(outline)
  if (aligning.value) return
  const stem = new Feature<Geometry>(new LineString([handles.top, handles.rotation]))
  stem.setStyle(controlLine)
  const rotation = new Feature<Geometry>(new Point(handles.rotation))
  rotation.setStyle(rotateHandle)
  controlsSource.addFeatures([stem, rotation, ...handles.corners.map(coordinate => {
    const corner = new Feature<Geometry>(new Point(coordinate))
    corner.setStyle(scaleHandle)
    return corner
  })])
}

function insideOverlay(coordinate: XY) {
  if (!props.overlay) return false
  try { return overlayImageOffset(props.overlay, coordinate).every(fraction => Math.abs(fraction) <= .5 + 1e-9) }
  catch { return false }
}

function paperHandle(pixel: number[], coordinate: XY): 'move' | 'scale' | 'rotate' | undefined {
  if (props.registrationMode !== 'paper') return
  const handles = registrationHandles()
  if (!handles) return
  const near = (position: number[]) => {
    const hit = map?.getPixelFromCoordinate(position)
    return hit && Math.hypot(hit[0] - pixel[0], hit[1] - pixel[1]) <= 11
  }
  if (near(handles.rotation)) return 'rotate'
  if (handles.corners.some(near)) return 'scale'
  if (insideOverlay(coordinate)) return 'move'
}

const paperInteraction = new PointerInteraction({
  handleDownEvent(event) {
    if (!primaryAction(event) || drawing.value || !props.overlay || !props.registration) return false
    const start = unproject(event.coordinate)
    const kind = paperHandle(event.pixel, start)
    if (!kind) return false
    try {
      const { plan } = props.registration
      paperDrag = { kind, plan, position: registrationPosition(plan, props.overlay), start }
      clearAlignment()
      if (target.value) target.value.style.cursor = 'grabbing'
      return true
    } catch (e) { registrationError.value = (e as Error).message; return false }
  },
  handleDragEvent(event) {
    if (!paperDrag || !registrationActive.value || props.registrationMode !== 'paper') return
    const { kind, plan, position, start } = paperDrag
    const point = unproject(event.coordinate)
    try {
      if (kind === 'move') {
        emit('registration-change', moveRegistration(plan, position, { offset: [point[0] - start[0], point[1] - start[1]] }))
      } else {
        const center: XY = [position.center_lon, position.center_lat]
        const [x0, y0] = localOffset(center, start)
        const [x, y] = localOffset(center, point)
        const radius = Math.hypot(x, y)
        if (Math.hypot(x0, y0) < .001 || radius < .001) return
        const rotation = (Math.atan2(y0 * x - x0 * y, x0 * x + y0 * y)) * 180 / Math.PI
        emit('registration-change', moveRegistration(plan, position,
          kind === 'scale' ? { scale: radius / Math.hypot(x0, y0) } : { rotation }))
      }
      registrationError.value = ''
    } catch (e) { registrationError.value = (e as Error).message }
  },
  handleUpEvent() {
    paperDrag = undefined
    if (target.value) target.value.style.cursor = ''
    return false
  },
})

function clearAlignment() {
  window.clearTimeout(markerTimer)
  alignmentPoints.value = []
  registrationError.value = ''
  registrationNotice.value = ''
}

function cancelAlignment() {
  clearAlignment()
  emit('update:registrationMode', 'paper')
}

function undoAlignment() {
  alignmentPoints.value = alignmentPoints.value.slice(0, -1)
  registrationError.value = ''
}

function pickAlignment(point: XY) {
  if (!aligning.value || !props.registration) return
  if (!pickingMapTarget.value && !insideOverlay(point)) {
    registrationError.value = '请在控规图的虚线边界内选取地标。'
    return
  }
  const next = [...alignmentPoints.value, point]
  registrationError.value = ''
  if (next.length < 4) { alignmentPoints.value = next; return }
  const [imageA, targetA, imageB, targetB] = next
  const { plan, current } = props.registration
  try {
    const position = solveTwoPointRegistration(plan, current, props.anchor, imageA, targetA, imageB, targetB)
    alignmentPoints.value = next
    registrationNotice.value = '两点已对齐，配准参数已更新。'
    emit('registration-change', position)
    emit('update:registrationMode', 'paper')
    markerTimer = window.setTimeout(() => {
      alignmentPoints.value = []
      registrationNotice.value = ''
    }, 3600)
  } catch (e) { registrationError.value = (e as Error).message }
}

function syncAlignmentMarkers() {
  alignmentSource.clear()
  const markers = alignmentPoints.value.map(project)
  for (let i = 0; i < markers.length; i++) {
    const mapPoint = i % 2 === 1
    const color = mapPoint ? '#087063' : '#185a80'
    const marker = new Feature<Geometry>(new Point(markers[i]))
    marker.setStyle(new Style({ zIndex: 1,
      image: new Circle({ radius: 5.5, fill: new Fill({ color }), stroke: new Stroke({ color: '#fff', width: 2 }) }),
      text: new Text({ text: alignmentLabels[i], font: '700 12px system-ui', offsetY: mapPoint ? 14 : -14,
        fill: new Fill({ color }), stroke: new Stroke({ color: '#fff', width: 4 }) }),
    }))
    alignmentSource.addFeature(marker)
    if (mapPoint) {
      const link = new Feature<Geometry>(new LineString([markers[i - 1], markers[i]]))
      link.setStyle(alignmentLine)
      alignmentSource.addFeature(link)
    }
  }
}

function onEscape(event: KeyboardEvent) {
  if (event.key !== 'Escape' || !aligning.value) return
  event.preventDefault()
  event.stopPropagation()
  cancelAlignment()
}

function updateLayers() {
  if (!map) return
  zoneLayer.setVisible(hasGeography.value)
  pathLayer.setVisible(props.mode === 'recommendation')
  pointLayer.setVisible(props.mode === 'recommendation')
  if (props.mode === 'heat' && !heat && !fallbackHeat.value) {
    const probe = document.createElement('canvas').getContext('webgl2')
    if (probe) {
      probe.getExtension('WEBGL_lose_context')?.loseContext()
      heat = new Heatmap({ source: points, radius: radius.value, blur: blur.value, weight: 'intensity',
        gradient: ['#518dbd', '#30b2a0', '#f3d34b', '#f28732', '#bc3135'] })
      map.getLayers().insertAt(4, heat)
    } else fallbackHeat.value = true
  }
  heat?.setVisible(props.mode === 'heat')
  heatCanvas.setVisible(props.mode === 'heat' && fallbackHeat.value)
  parcelLayer.changed(); zoneLayer.changed()
}

function refreshGeography() {
  parcels.clear(); zones.clear()
  parcels.addFeatures(rows.value.flatMap(row => {
    if (!row.parcel.geometry) return []
    const feature = areaFeature(row.parcel.geometry)
    feature.set('row', row)
    return [feature]
  }))
  zones.addFeatures(zoneGeometries.value.flatMap(zone => {
    if (!zone.geometry) return []
    const feature = areaFeature(zone.geometry)
    feature.setId(zone.zoneId)
    return [feature]
  }))
  refreshHeat()
  refreshPaths()
  refreshPoints()
  clearFocus()
  updateLayers()
  if (lastProject !== props.project) {
    lastProject = props.project
    clearDrawing()
    fit()
  }
}

let sampledPeriod: Period | undefined
function refreshHeat() {
  if (props.mode !== 'heat' || sampledPeriod === props.period) return
  sampledPeriod = props.period
  const samples = rows.value.flatMap(({ parcel }) => parcel.geometry ? sampleParcel(parcel.geometry, parcel.dc_load_mw) : [])
  normalizer = samples.reduce((maximum, sample) => Math.max(maximum, sample.weight), 0) || 1
  points.clear()
  points.addFeatures(samples.map(sample => new Feature({
    geometry: new Point(project(sample.coordinate)), weight_mw: sample.weight, intensity: sample.weight / normalizer,
  })))
  heatCanvasSource.changed()
}

function refreshPaths() {
  paths.clear()
  if (props.mode !== 'recommendation') return
  for (const [id, hybrid] of Object.entries(hybridByZone.value)) {
    if (!hybrid) continue
    const section = hybrid.trunk.section_mm2
    const edges = [...hybrid.mst_edges, ...(hybrid.lead_edge ? [hybrid.lead_edge] : [])]
    const distance = edges.reduce((sum, edge) => sum + (edge.kind === 'mst' ? edge.distance_m : 0), 0)
    for (const edge of edges) {
      const length = edge.kind === 'lead' ? hybrid.l_lead_km : distance ? hybrid.l_mst_km * edge.distance_m / distance : 0
      if (!edge.distance_m) continue
      const line = new LineString(edge.coordinates_lonlat.map(project))
      const feature = new Feature(line)
      const lead = edge.kind === 'lead'
      feature.set('zone', id)
      feature.setStyle([
        new Style({ stroke: new Stroke({ color: lead ? '#96540d' : '#005d79', width: 3, lineDash: lead ? [7, 4] : undefined }) }),
        new Style({
          geometry: new Point(line.getCoordinateAt(.5)),
          text: new Text({ text: (lead ? '接入 ' : '干线 ') + num(length, 3) + ' km'
            + (section ? ' · ' + section + ' mm² × ' + hybrid.trunk.circuits + ' 回' : ''),
          offsetY: lead ? 0 : -9, overflow: true, font: '600 11px system-ui',
          fill: new Fill({ color: lead ? '#7b490f' : '#203847' }), stroke: new Stroke({ color: '#fff', width: 4 }) }),
        }),
      ])
      paths.addFeature(feature)
    }
    const site = new Feature(new Point(project(hybrid.hub_coordinates_lonlat)))
    site.set('zone', id)
    site.setStyle(new Style({ image: new Circle({ radius: 5, fill: new Fill({ color: '#244a68' }),
      stroke: new Stroke({ color: '#fff', width: 2 }) }),
      text: new Text({ text: '换流站', offsetY: 13, fill: new Fill({ color: '#173b50' }), stroke: new Stroke({ color: '#fff', width: 3 }) }),
    }))
    paths.addFeature(site)
  }
}

function refreshPoints() {
  clearHover()
  directSupply.clear()
  if (props.mode !== 'recommendation') return
  for (const point of recommendations.value) {
    const outline = point.geometry ? areaFeature(point.geometry) : undefined
    if (outline) {
      outline.set('point', point)
      directSupply.addFeature(outline)
    }
    const center = point.center_lonlat ? project(point.center_lonlat) : outline && getCenter(outline.getGeometry()!.getExtent())
    if (center) directSupply.addFeature(new Feature({ geometry: new Point(center), point }))
  }
}

function clearFocus() {
  window.clearInterval(focusTimer)
  focusLayer.setOpacity(1)
  focused.clear()
}

function flash(geometries: Geometry[]) {
  clearFocus()
  focused.addFeatures(geometries.map(geometry => new Feature(geometry)))
  let pulses = 0
  focusTimer = window.setInterval(() => {
    focusLayer.setOpacity(++pulses % 2 ? .28 : 1)
    if (pulses >= 6) window.clearInterval(focusTimer)
  }, 130)
}

function focusZone(id: string) {
  const geometry = zones.getFeatureById(id)?.getGeometry()
  if (!map || !geometry) return
  flash([geometry])
  map.getView().cancelAnimations()
  map.getView().fit(geometry.getExtent(), { padding: [58, 52, 52, 52], maxZoom: 17, duration: 360 })
}

function focusPoint(lonlat: XY | null, parcelId: string, zoneId?: string | null) {
  if (!map) return
  const feature = parcels.getFeatures().find(item => {
    const row = item.get('row') as Allocation
    return row.parcel.id === parcelId && (zoneId === undefined || row.zoneId === zoneId)
  })
  const geometry = feature?.getGeometry()
  const center = lonlat ? project(lonlat) : geometry && getCenter(geometry.getExtent())
  if (!center) return
  const pin = new Point(center)
  flash(geometry ? [geometry, pin] : [pin])
  map.getView().cancelAnimations()
  map.getView().animate({ center, zoom: Math.max(16, Math.min(19, map.getView().getZoom() ?? 16)), duration: 360 })
}

function syncBasemap() {
  tileWarning.value = false
  const layers = createBasemap(props.basemap)
  for (const layer of layers) {
    if ('getSource' in layer) {
      const source = (layer as import('ol/layer/Tile.js').default).getSource()
      source?.on('tileloaderror', () => { tileWarning.value = true })
    }
  }
  base.getLayers().clear()
  base.getLayers().extend(layers)
}

function fit() {
  if (!map) return
  map.updateSize()
  const extent = createEmpty()
  extend(extent, parcels.getExtent())
  extend(extent, zones.getExtent())
  extend(extent, directSupply.getExtent())
  if (props.overlay) {
    for (const corner of props.overlay.corners) {
      const [x, y] = project(corner)
      extend(extent, [x, y, x, y])
    }
  }
  if (!isEmpty(extent)) map.getView().fit(extent, { padding: [46, 45, 46, 45], maxZoom: 18, duration: 180 })
  else {
    map.getView().setCenter(project(props.anchor))
    map.getView().setZoom(12)
  }
}

function fitOverlay() {
  if (!map || !props.overlay) return
  const extent = createEmpty()
  for (const corner of props.overlay.corners) {
    const [x, y] = project(corner)
    extend(extent, [x, y, x, y])
  }
  map.updateSize()
  map.getView().fit(extent, { padding: [42, 35, 42, 35], maxZoom: 19, duration: 240 })
}

function cancelDrawing() {
  if (draw) map?.removeInteraction(draw)
  draw = undefined
  drawing.value = false
}
function clearDrawing() {
  cancelDrawing()
  drawn.clear()
  selection.value = undefined
  selectionError.value = ''
}
function startDrawing() {
  if (drawing.value) { cancelDrawing(); return }
  clearDrawing()
  clearHover()
  drawing.value = true
  draw = new Draw({ type: 'Polygon', stopClick: true, source: drawn, style: delineation })
  draw.on('drawend', event => {
    const geometry = event.feature.getGeometry()
    if (geometry) {
      selection.value = format.writeGeometryObject(geometry, orientation) as Area
      if (!summary.value) selectionError.value = '圈选多边形无效，请重新绘制。'
    }
    cancelDrawing()
  })
  map?.addInteraction(draw)
}

function locate(item: SearchItem) {
  if (!map) return
  located.clear()
  if (item.boundary) {
    located.addFeature(areaFeature(item.boundary))
    map.getView().fit(located.getExtent(), { duration: 250, padding: [45, 45, 45, 45], maxZoom: 18 })
  } else if (item.coordinate) {
    const center = project(item.coordinate)
    located.addFeature(new Feature(new Point(center)))
    map.getView().animate({ center, zoom: Math.max(15, map.getView().getZoom() ?? 15), duration: 250 })
  }
}

function searchExtent() {
  return map ? transformExtent(map.getView().calculateExtent(map.getSize()), VIEW_CRS, DATA_CRS)
    .map((value, i) => Math.max(i % 2 ? -89 : -180, Math.min(i % 2 ? 89 : 180, value)).toFixed(6)).join(',') : undefined
}

function exportPng(): Promise<Blob> {
  if (!map || !target.value) return Promise.reject(new Error('请先打开专题地图。'))
  map.renderSync()
  const [width, height] = map.getSize() ?? [0, 0]
  if (!width || !height) return Promise.reject(new Error('地图尚未就绪。'))
  const canvas = document.createElement('canvas')
  canvas.width = width; canvas.height = height
  const ctx = canvas.getContext('2d')!
  ctx.fillStyle = '#e6eff6'
  ctx.fillRect(0, 0, width, height)
  for (const layer of target.value.querySelectorAll<HTMLCanvasElement>('.ol-layer canvas, canvas.ol-layer')) {
    if (!layer.width || !layer.height || layer.parentElement?.style.display === 'none') continue
    const matrix = layer.style.transform
    const opacity = layer.parentElement?.style.opacity || layer.style.opacity || '1'
    ctx.globalAlpha = Number(opacity)
    ctx.setTransform(matrix && matrix !== 'none' ? new DOMMatrix(matrix) : new DOMMatrix([
      (Number.parseFloat(layer.style.width) || layer.width) / layer.width, 0, 0,
      (Number.parseFloat(layer.style.height) || layer.height) / layer.height, 0, 0,
    ]))
    ctx.drawImage(layer, 0, 0)
  }
  return new Promise((resolve, reject) => {
    try { canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error('无法生成地图 PNG。')), 'image/png') }
    catch { reject(new Error('当前底图服务未授权跨源图片导出。请切换到同源代理或离线底图后重试。')) }
  })
}

function highlightPoint(point?: PointDCRecommendation) {
  if (hoveredPoint === point) return
  hoveredPoint = point
  pointLayer.changed()
}
function clearHover() {
  hover.value = undefined
  highlightPoint()
  if (target.value && !paperDrag) target.value.style.cursor = ''
}
function focusForRegistration() {
  // OpenLayers' default pan and wheel interactions require focus on a tabbable map.
  if (registrationActive.value) target.value?.focus({ preventScroll: true })
}
function hoverAt(pixel: number[], coordinate: number[]) {
  if (drawing.value || paperDrag || aligning.value) return
  const handle = registrationActive.value && paperHandle(pixel, unproject(coordinate))
  if (handle) {
    clearHover()
    if (target.value) target.value.style.cursor = handle === 'move' ? 'move' : handle === 'scale' ? 'nwse-resize' : 'grab'
    return
  }
  const point = map?.forEachFeatureAtPixel(pixel, feature => feature.get('point') as PointDCRecommendation,
    { layerFilter: layer => layer === pointLayer, hitTolerance: 4 })
  const row = point ? undefined : map?.forEachFeatureAtPixel(pixel, feature => feature.get('row') as Allocation,
    { layerFilter: layer => layer === parcelLayer })
    ?? (parcels.getFeaturesAtCoordinate(coordinate)[0]?.get('row') as Allocation | undefined)
  const parcel = point ?? row?.parcel
  if (!parcel) { clearHover(); return }
  highlightPoint(point)
  hover.value = { pixel, parcel, point: point ?? (row && pointsByParcel.value.get(pointKey(row.parcel.id, row.zoneId))) }
  if (target.value) target.value.style.cursor = point || props.mode !== 'recommendation' ? 'pointer' : ''
}

watchPostEffect(() => {
  if (!hover.value || !tooltip.value || !frame.value) return
  const [x, y] = hover.value.pixel
  const { offsetWidth: width, offsetHeight: height, style } = tooltip.value
  const margin = 8
  const gap = 13
  const place = (p: number, size: number, limit: number) =>
    Math.max(margin, Math.min(p + gap + size <= limit - margin ? p + gap : p - gap - size, limit - size - margin))
  style.transform = 'translate(' + place(x, width, frame.value.clientWidth) + 'px, ' +
    place(y, height, frame.value.clientHeight) + 'px)'
})

onMounted(() => {
  map = new Map({
    target: target.value, view: new View({ projection: VIEW_CRS, center: project(props.anchor), zoom: 12, maxZoom: 22 }),
    controls: controls({ zoom: false, rotate: false, attributionOptions: { collapsible: false } }).extend([new ScaleLine()]),
    layers: [base, overlayLayer, zoneLayer, heatCanvas, parcelLayer, pathLayer, focusLayer, pointLayer, searchLayer, selectionLayer,
      controlsLayer, alignmentLayer],
  })
  map.addInteraction(paperInteraction)
  map.getView().on('change:resolution', syncRegistrationHandles)
  map.on('click', event => { if (aligning.value) pickAlignment(unproject(event.coordinate)) })
  map.on('dblclick', () => aligning.value ? false : undefined)
  map.on('singleclick', event => {
    if (drawing.value || registrationActive.value) return
    const hit = map?.forEachFeatureAtPixel(event.pixel, (feature, layer) => {
      if (layer === pointLayer || layer === pathLayer || layer === parcelLayer || layer === zoneLayer) return { feature, layer }
    }, { hitTolerance: 4 })
    if (hit?.layer === pointLayer) emit('point', hit.feature.get('point'))
    else if (hit?.layer === parcelLayer) emit('parcel', hit.feature.get('row'))
    else if (hit?.layer === pathLayer) emit('zone', hit.feature.get('zone'))
    else if (hit?.layer === zoneLayer) emit('zone', String(hit.feature.getId()))
  })
  map.on('pointermove', event => {
    if (event.dragging) clearHover()
    else hoverAt(event.pixel, event.coordinate)
  })
  map.on(['pointerdrag', 'movestart', 'change:size'], clearHover)
  window.addEventListener('keydown', onEscape, true)
  syncBasemap(); syncOverlay(); syncOverlayOpacity(); syncRegistrationHandles(); refreshGeography()
  if (props.overlay && !hasGeography.value) fit()
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onEscape, true)
  window.clearTimeout(markerTimer)
  map?.getView().un('change:resolution', syncRegistrationHandles)
  clearFocus(); cancelDrawing(); map?.dispose(); heat?.dispose()
})
watch(() => props.basemap, syncBasemap)
watch(() => [props.overlay, props.previewing], syncOverlay)
watch(() => [props.overlay?.opacity, aligning.value, pickingMapTarget.value], syncOverlayOpacity)
watch(() => [props.overlay, registrationActive.value, props.registrationMode], syncRegistrationHandles)
watch(registrationActive, active => {
  if (active) cancelDrawing()
  else { paperDrag = undefined; clearAlignment() }
  clearHover()
})
watch(() => props.registrationMode, mode => {
  clearHover()
  if (mode !== 'paper' || alignmentPoints.value.length !== 4) clearAlignment()
})
watch(() => props.overlay?.corners.flat().join(','), () => {
  if (aligning.value && alignmentPoints.value.length) {
    clearAlignment()
    registrationError.value = '图纸位置已变更，请重新选取地标。'
  }
})
watch(alignmentPoints, syncAlignmentMarkers)
watch(() => [props.period, props.project], refreshGeography)
watch(() => [props.mode, props.perspective], () => { refreshHeat(); refreshPaths(); refreshPoints(); updateLayers() })
watch(() => props.zoneId, () => zoneLayer.changed())
watch([radius, blur], () => { heat?.setRadius(radius.value); heat?.setBlur(blur.value); heatCanvasSource.changed() })
defineExpose({ exportPng, searchExtent, locate, fit, fitOverlay, focusZone, focusPoint })
</script>

<template>
  <section class="map-section" aria-label="专题地图">
    <div ref="frame" class="map-frame">
      <div ref="target" class="map-viewport" :class="{ 'picking-landmark': aligning }" tabindex="0"
        aria-label="使用方向键平移地图，正负键缩放" @keydown.esc="cancelDrawing"
        @pointerdown.capture="clearHover(); focusForRegistration()" @wheel.capture="focusForRegistration" @pointerleave="clearHover" />
      <div class="map-actions">
        <button :disabled="registrationActive || !rows.some(row => row.parcel.geometry)" :aria-pressed="drawing"
          @click="startDrawing">{{ drawing ? '取消圈选' : '自由圈选' }}</button>
        <button @click="clearFocus(); fit()">全图</button>
        <div v-if="hasRegisteredOverlay && !previewing" class="registered-overlay-actions">
          <button :aria-pressed="showRegisteredOverlay" @click="emit('update:showRegisteredOverlay', !showRegisteredOverlay)">原控规图</button>
          <input v-if="showRegisteredOverlay" :value="registeredOpacity" type="range" min="0" max="1" step=".05"
            aria-label="原控规图透明度" :aria-valuetext="num(registeredOpacity * 100, 0) + '%'"
            @input="emit('update:registeredOpacity', ($event.target as HTMLInputElement).valueAsNumber)" />
        </div>
      </div>
      <p v-if="tileWarning" class="tile-status notice error" role="status">瓦片加载失败，请检查底图定位设置。</p>
      <div v-if="aligning" class="alignment-guide">
        <p role="status"><strong>第 {{ Math.min(4, alignmentPoints.length + 1) }}/4 步</strong>
          {{ alignmentSteps[alignmentPoints.length] }}</p>
        <p v-if="registrationError" class="alignment-error" role="alert">{{ registrationError }}</p>
        <div class="row-actions">
          <button :disabled="alignmentPoints.length === 0" @click="undoAlignment">撤销上一步</button>
          <button @click="cancelAlignment">取消</button>
        </div>
      </div>
      <p v-else-if="registrationNotice || registrationError" class="alignment-guide alignment-feedback"
        :class="{ 'alignment-error': registrationError }" role="status">{{ registrationError || registrationNotice }}</p>
      <div v-if="drawing" class="map-status">点击添加顶点，双击结束，Esc 取消</div>
      <div v-else-if="period && !hasGeography && !overlay" class="map-empty">
        <h2>当前片区没有地理边界</h2>
        <p>已按录入的面积、峰荷与直流占比计算。</p>
        <button @click="emit('economy')">查看经济对比 →</button>
      </div>
      <div v-if="summary && !previewing" class="map-summary" :class="{ 'summary-above-legend': mode === 'parcels' }" aria-live="polite">
        <div class="card-line"><strong>圈选统计</strong><button @click="clearDrawing">清除</button></div>
        <p>{{ summary.count }} 地块 · 圈选面积 {{ num(selectionArea, 0) }} m²</p>
        <p>总负荷 {{ num(summary.total, 3) }} MW · 直流负荷 {{ num(summary.dc, 3) }} MW · 直流占比 {{ pct(summary.penetration) }}</p>
        <small>按相交面积分摊地块负荷</small>
      </div>
      <div v-if="selectionError" class="map-status notice error">{{ selectionError }}</div>
      <div class="map-crs">{{ basemap.mode === 'offline' ? 'CGCS2000 离线格网' : '数据坐标 EPSG:4490' }}</div>
      <div v-if="mode === 'parcels'" class="penetration-legend" aria-label="地块直流渗透率图例">
        <strong>地块直流渗透率</strong>
        <ul>
          <li v-for="bucket in penetrationBuckets" :key="bucket.min"><i :style="{ background: bucket.color }"></i>{{ bucket.label }}</li>
          <li class="no-load-key"><i :style="{ background: noDataColor }"></i>无负荷 / 水域绿地</li>
        </ul>
      </div>
      <div v-if="hover" ref="tooltip" class="parcel-tooltip" role="tooltip">
        <div class="parcel-tooltip-title">
          <span class="land-code">{{ hover.parcel.code }}</span><strong>{{ hover.parcel.name }}</strong>
        </div>
        <div>直流渗透率 <b>{{ hover.parcel.total_load_mw > 0 && hover.parcel.dc_penetration != null ? pct(hover.parcel.dc_penetration) : '无负荷' }}</b></div>
        <div>直流负荷 / 总负荷 <b>{{ num(hover.parcel.dc_load_mw, 3) }} / {{ num(hover.parcel.total_load_mw, 3) }} MW</b></div>
        <div v-if="hover.point" class="point-saving">推荐单点直流直供 · 年省 {{ num(hover.point.costs_by_perspective[perspective].saving_wan_yr) }} 万元</div>
      </div>
    </div>
    <div v-if="mode !== 'parcels'" class="legend map-legend">
      <template v-if="mode === 'recommendation'">
        <span v-for="(tier, id) in tiers" :key="id"><i :style="{ background: tier.color }"></i>{{ id }} {{ tier.label }}</span>
        <span><i class="hatch"></i>±{{ num(grayFraction * 100) }}% 临界灰区</span>
        <span><i class="point-key"></i>点状直流直供推荐</span>
        <span><i class="core-key"></i>直流分供核心区</span>
        <span><i class="line-key"></i>中压混联干线</span>
      </template>
      <template v-else>
        <span><i class="heat-key"></i>低 → 高 · 地块直流负荷 {{ num(rows.reduce((sum, row) => sum + (row.parcel.geometry ? row.parcel.dc_load_mw : 0), 0)) }} MW<span v-if="fallbackHeat"> · 兼容渲染</span></span>
        <details class="heat-adjust">
          <summary>热力微调</summary>
          <div class="map-adjustments">
            <label>半径 {{ radius }} px <input v-model.number="radius" type="range" min="4" max="50" /></label>
            <label>模糊 {{ blur }} px <input v-model.number="blur" type="range" min="2" max="60" /></label>
          </div>
        </details>
      </template>
    </div>
  </section>
</template>

<style scoped>
.picking-landmark { cursor: crosshair; }
.registered-overlay-actions { display: flex; align-items: center; gap: 4px; }
.registered-overlay-actions input {
  width: 70px; min-width: 0; margin: 0; padding: 2px 4px; border-radius: 4px; background: #fffffff3; accent-color: #185a80;
}
.alignment-guide {
  position: absolute; z-index: 2; top: 48px; left: 10px; right: 10px; width: fit-content;
  max-width: calc(100% - 20px); margin: 0 auto; padding: 8px 10px; border: 1px solid #a8c5d7;
  border-radius: 6px; background: #fffffff5; color: #173f5d; box-shadow: 0 2px 10px #18395029;
  font-size: .81rem;
}
.alignment-guide p { margin: 0 0 5px; }
.alignment-guide strong { margin-right: 4px; }
.alignment-guide button { min-height: 25px; padding: 2px 7px; font-size: .76rem; }
.alignment-feedback { top: auto; bottom: 38px; left: auto; margin: 0; pointer-events: none; color: #087063; }
.alignment-error { color: #982524; }
.summary-above-legend { top: 48px; right: 10px; bottom: auto; left: auto; }
.penetration-legend, .parcel-tooltip {
  position: absolute; z-index: 1; pointer-events: none; border: 1px solid #9fb6c880;
  border-radius: 6px; background: #ffffffed; color: #203f56; box-shadow: 0 2px 10px #1839502b;
  font-size: .77rem; line-height: 1.4;
}
.penetration-legend { left: 10px; bottom: 38px; padding: 6px 8px; max-width: calc(100% - 20px); }
.penetration-legend ul {
  list-style: none; display: grid; grid-template-columns: repeat(2, max-content); gap: 3px 8px; padding: 0; margin: 4px 0 0;
}
.penetration-legend li { display: flex; align-items: center; gap: 5px; }
.penetration-legend i {
  width: 13px; height: 11px; flex: none; border: 1px solid #36506755; border-radius: 2px;
}
.no-load-key { grid-column: 1 / -1; }
.parcel-tooltip {
  top: 0; left: 0; z-index: 3; max-width: min(260px, calc(100% - 16px)); max-height: calc(100% - 16px);
  padding: 7px 9px; overflow: hidden; overflow-wrap: anywhere; background: #fffffff7;
}
.parcel-tooltip-title { display: flex; align-items: baseline; gap: 6px; margin-bottom: 4px; }
.land-code { padding: 1px 4px; border-radius: 3px; background: #e6eff7; color: #194963; font-weight: 700; }
.point-saving { margin-top: 3px; color: #087063; font-weight: 700; }
</style>
