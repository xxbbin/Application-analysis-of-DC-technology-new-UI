<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import Feature from 'ol/Feature.js'
import Map from 'ol/Map.js'
import View from 'ol/View.js'
import { defaults as controls } from 'ol/control/defaults.js'
import ScaleLine from 'ol/control/ScaleLine.js'
import { createEmpty, extend, isEmpty } from 'ol/extent.js'
import GeoJSON from 'ol/format/GeoJSON.js'
import Geometry from 'ol/geom/Geometry.js'
import LineString from 'ol/geom/LineString.js'
import Point from 'ol/geom/Point.js'
import Draw from 'ol/interaction/Draw.js'
import Heatmap from 'ol/layer/Heatmap.js'
import ImageLayer from 'ol/layer/Image.js'
import LayerGroup from 'ol/layer/Group.js'
import VectorLayer from 'ol/layer/Vector.js'
import { transform, transformExtent } from 'ol/proj.js'
import ImageCanvas from 'ol/source/ImageCanvas.js'
import VectorSource from 'ol/source/Vector.js'
import Circle from 'ol/style/Circle.js'
import Fill from 'ol/style/Fill.js'
import Stroke from 'ol/style/Stroke.js'
import Style from 'ol/style/Style.js'
import Text from 'ol/style/Text.js'
import { createBasemap, DATA_CRS, VIEW_CRS } from '../basemap'
import { noDataColor, num, pct, penetrationColor, penetrationColors, tierColor, tierText, tiers } from '../presentation'
import { allocations, footprint, sampleParcel, summarizeArea, type Allocation } from '../spatial'
import type { Area, Basemap, Overlay, Period, Perspective, SearchItem, ViewMode, XY } from '../types'

const props = defineProps<{
  period?: Period; perspective: Perspective; mode: ViewMode; basemap: Basemap; zoneId: string
  anchor: XY; overlay?: Overlay | null; grayFraction: number; project: string
}>()
const emit = defineEmits<{ parcel: [Allocation]; zone: [string]; error: [string]; basemap: [] }>()
const target = ref<HTMLElement>()
const radius = ref(17)
const blur = ref(23)
const drawing = ref(false)
const tileWarning = ref(false)
const fallbackHeat = ref(false)
const selection = ref<Area>()
const selectionError = ref('')
const rows = computed(() => props.period ? allocations(props.period) : [])
const summary = computed(() => {
  if (!selection.value) return null
  try { return summarizeArea(selection.value, rows.value) }
  catch { return null }
})
const zoneGeometries = computed(() => Object.entries(props.period?.zones ?? {}).map(([zoneId, result]) =>
  ({ zoneId, geometry: result.zone.geometry ?? footprint(result.zone.parcels ?? []) })))
const hasGeography = computed(() => rows.value.some(row => row.parcel.geometry) || zoneGeometries.value.some(zone => zone.geometry))
const hasHybrid = computed(() => Object.values(props.period?.zones ?? {}).some(zone =>
  zone.candidates_by_perspective[props.perspective].HYBRID_AC_DC?.hybrid_split))

const orientation = { dataProjection: DATA_CRS, featureProjection: VIEW_CRS }
const format = new GeoJSON()
const parcels = new VectorSource<Feature<Geometry>>()
const zones = new VectorSource<Feature<Geometry>>()
const paths = new VectorSource<Feature<Geometry>>()
const points = new VectorSource<Feature<Point>>()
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
    const hybrid = props.period?.zones[zoneId ?? '']?.candidates_by_perspective[props.perspective]?.HYBRID_AC_DC?.hybrid_split
    const core = props.mode === 'hybrid' && hybrid?.dc_parcel_ids.includes(parcel.id)
    if (props.mode === 'tiers') return undefined
    const color = props.mode === 'hybrid' ? core ? '#008a88' : '#8a9baa' : penetrationColor(parcel.dc_penetration)
    const fill = props.mode === 'heat' ? '00' : props.mode === 'hybrid' && !core ? '37' : 'b0'
    return cachedStyle('p' + color + fill + Boolean(core), () => new Style({
      fill: new Fill({ color: withAlpha(color, fill) }),
      stroke: new Stroke({ color: core ? '#006b65' : props.mode === 'heat' ? '#63819873' : '#385a757e', width: core ? 2 : 1 }),
    }))
  },
})
const zoneLayer = new VectorLayer({
  source: zones, declutter: 'zones',
  style: (feature, resolution) => {
    const id = feature.getId() as string
    const zone = props.period?.zones[id]
    const decision = zone?.decisions[props.perspective]
    const tiered = props.mode === 'tiers'
    const gray = tiered && decision?.is_gray_zone
    const selected = props.zoneId === id
    const color = tiered ? tierColor(decision) : '#517596'
    const label = resolution < 54 ? (zone?.zone.zone_name || id) + (tiered ? '\n' + tierText(decision).split(' ')[0] : '') : ''
    return new Style({
      fill: new Fill({ color: gray ? cachedStyle('h' + color, () => new Style({ fill: new Fill({ color: hatchFill(color) }) })).getFill()!.getColor() : tiered ? withAlpha(color, '55') : '#567c9e08' }),
      stroke: new Stroke({ color, width: selected ? 2.5 : 1.25, lineDash: gray ? [6, 4] : undefined }),
      text: label ? new Text({ text: label, font: '600 12px system-ui', fill: new Fill({ color: '#1f3f60' }),
        stroke: new Stroke({ color: '#fff', width: 4 }), overflow: true, offsetY: tiered ? 0 : 12 }) : undefined,
    })
  },
})
const pathLayer = new VectorLayer({ source: paths, declutter: 'trunk' })
const selectionLayer = new VectorLayer({ source: drawn, style: delineation })
const searchLayer = new VectorLayer({ source: located, style: delineation })

function imageSource(render: NonNullable<ConstructorParameters<typeof ImageCanvas>[0]>['canvasFunction']) {
  return new ImageCanvas({ projection: VIEW_CRS, ratio: 1, canvasFunction: render })
}
const overlaySource = imageSource((extent, resolution, pixelRatio, size) => {
  const canvas = document.createElement('canvas')
  canvas.width = size[0]; canvas.height = size[1]
  if (!raster || !props.overlay) return canvas
  const ctx = canvas.getContext('2d')!
  const [a, b, , d] = props.overlay.corners.map(corner => {
    const [x, y] = project(corner)
    return [(x - extent[0]) / resolution * pixelRatio, (extent[3] - y) / resolution * pixelRatio]
  })
  ctx.setTransform((b[0] - a[0]) / raster.width, (b[1] - a[1]) / raster.width,
    (d[0] - a[0]) / raster.height, (d[1] - a[1]) / raster.height, a[0], a[1])
  ctx.drawImage(raster, 0, 0)
  return canvas
})
const overlayLayer = new ImageLayer({ source: overlaySource, visible: false })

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
  overlayLayer.setOpacity(props.overlay?.opacity ?? 0)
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

function updateLayers() {
  if (!map) return
  zoneLayer.setVisible(hasGeography.value)
  parcelLayer.setVisible(props.mode !== 'tiers')
  pathLayer.setVisible(props.mode === 'hybrid')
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
  if (props.mode !== 'hybrid') return
  for (const [id, result] of Object.entries(props.period?.zones ?? {})) {
    const hybrid = result.candidates_by_perspective[props.perspective]?.HYBRID_AC_DC?.hybrid_split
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
          text: new Text({ text: (lead ? '接入 ' : 'MST ') + num(length, 3) + ' km'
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
      stroke: new Stroke({ color: '#fff', width: 2 }) }) }))
    paths.addFeature(site)
  }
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
  const extent = createEmpty()
  extend(extent, parcels.getExtent())
  extend(extent, zones.getExtent())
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

onMounted(() => {
  map = new Map({
    target: target.value, view: new View({ projection: VIEW_CRS, center: project(props.anchor), zoom: 12, maxZoom: 22 }),
    controls: controls({ rotate: false, attributionOptions: { collapsible: false } }).extend([new ScaleLine()]),
    layers: [base, overlayLayer, zoneLayer, heatCanvas, parcelLayer, pathLayer, searchLayer, selectionLayer],
  })
  map.on('singleclick', event => {
    if (drawing.value) return
    const hit = map?.forEachFeatureAtPixel(event.pixel, (feature, layer) => {
      if (layer === pathLayer || layer === parcelLayer || layer === zoneLayer) return { feature, layer }
    }, { hitTolerance: 4 })
    if (hit?.layer === parcelLayer) emit('parcel', hit.feature.get('row'))
    else if (hit?.layer === pathLayer) emit('zone', hit.feature.get('zone'))
    else if (hit?.layer === zoneLayer) emit('zone', String(hit.feature.getId()))
  })
  syncBasemap(); syncOverlay(); refreshGeography()
  if (props.overlay && !hasGeography.value) fit()
})
onBeforeUnmount(() => { cancelDrawing(); map?.dispose(); heat?.dispose() })
watch(() => props.basemap, syncBasemap)
watch(() => props.overlay, syncOverlay)
watch(() => [props.period, props.project], refreshGeography)
watch(() => [props.mode, props.perspective, props.zoneId], () => { refreshHeat(); refreshPaths(); updateLayers() })
watch([radius, blur], () => { heat?.setRadius(radius.value); heat?.setBlur(blur.value); heatCanvasSource.changed() })
defineExpose({ exportPng, searchExtent, locate, fit })
</script>

<template>
  <section class="map-section" aria-label="专题地图">
    <div v-if="mode === 'heat'" class="map-adjustments">
      <label>半径 {{ radius }} px <input v-model.number="radius" type="range" min="4" max="50" /></label>
      <label>模糊 {{ blur }} px <input v-model.number="blur" type="range" min="2" max="60" /></label>
    </div>
    <div class="map-frame">
      <div ref="target" class="map-viewport" tabindex="0" aria-label="使用方向键平移地图，正负键缩放"
        @keydown.esc="cancelDrawing" />
      <div class="map-actions">
        <button @click="fit">适配范围</button>
        <button :disabled="!rows.some(row => row.parcel.geometry)" :aria-pressed="drawing" @click="startDrawing">{{ drawing ? '取消圈选' : '自由圈选' }}</button>
        <button v-if="selection" @click="clearDrawing">清除</button>
      </div>
      <button v-if="tileWarning" class="tile-status notice error" @click="emit('basemap')">瓦片加载失败 · 检查底图设置</button>
      <div v-if="drawing" class="map-status">点击添加顶点，双击结束，Esc 取消</div>
      <div v-else-if="!hasGeography && !overlay" class="map-status">当前片区为纯数值输入，可切换至灵敏度相图。</div>
      <div v-if="summary" class="map-summary" aria-live="polite">
        <strong>圈选统计</strong> {{ summary.count }} 地块 · 总负荷 {{ num(summary.total) }} MW · 直流 {{ num(summary.dc) }} MW · λ {{ pct(summary.penetration) }}
        <small>按相交面积分摊地块负荷</small>
      </div>
      <div v-if="selectionError" class="map-status notice error">{{ selectionError }}</div>
      <div class="map-crs">{{ basemap.mode === 'offline' ? 'CGCS2000 离线格网' : '数据坐标 EPSG:4490' }}</div>
    </div>
    <div class="legend map-legend">
      <template v-if="mode === 'parcels'">
        <span v-for="(color, index) in penetrationColors" :key="color"><i :style="{ background: color }"></i>{{ index * 20 }}–{{ (index + 1) * 20 }}%</span>
        <span><i :style="{ background: noDataColor }"></i>N/A</span>
      </template>
      <template v-if="mode === 'tiers'">
        <span v-for="(tier, id) in tiers" :key="id"><i :style="{ background: tier.color }"></i>{{ id }} {{ tier.label }}</span>
        <span><i class="hatch"></i>±{{ num(grayFraction * 100) }}% 灰区</span>
      </template>
      <template v-if="mode === 'hybrid'">
        <span><i style="background:#008a88"></i>Ω<sub>DC</sub> 直流极核</span>
        <span><i style="background:#a4b1bd"></i>Ω<sub>AC</sub> 交流地块</span>
        <span><i class="line-key"></i>MST 干线</span><span><i class="line-key dashed"></i>站址接入专线</span>
        <span v-if="!hasHybrid" class="muted">本水平年与口径暂无可行混联极核</span>
      </template>
      <span v-if="mode === 'heat'"><i class="heat-key"></i>低 → 高 · 地块采样权重 {{ num(rows.reduce((sum, row) => sum + (row.parcel.geometry ? row.parcel.dc_load_mw : 0), 0)) }} MW<span v-if="fallbackHeat"> · 兼容渲染</span></span>
    </div>
  </section>
</template>
