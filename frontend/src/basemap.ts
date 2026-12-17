import type BaseLayer from 'ol/layer/Base.js'
import Graticule from 'ol/layer/Graticule.js'
import TileLayer from 'ol/layer/Tile.js'
import { addCoordinateTransforms, addEquivalentProjections, get, transform } from 'ol/proj.js'
import Projection from 'ol/proj/Projection.js'
import TileWMS from 'ol/source/TileWMS.js'
import WMTS from 'ol/source/WMTS.js'
import XYZ from 'ol/source/XYZ.js'
import Stroke from 'ol/style/Stroke.js'
import Fill from 'ol/style/Fill.js'
import Text from 'ol/style/Text.js'
import WMTSTileGrid from 'ol/tilegrid/WMTS.js'
import { getTopLeft, getWidth } from 'ol/extent.js'
import type { Basemap } from './types'

export const DATA_CRS = 'EPSG:4490'
export const VIEW_CRS = 'EPSG:3857'
const wgs84 = get('EPSG:4326')!
const cgcs = new Projection({ code: DATA_CRS, units: 'degrees', extent: [-180, -90, 180, 90],
  worldExtent: [-180, -90, 180, 90], axisOrientation: 'neu', global: true })
addEquivalentProjections([wgs84, cgcs])
addCoordinateTransforms(cgcs, VIEW_CRS, point => transform(point, wgs84, VIEW_CRS),
  point => transform(point, VIEW_CRS, wgs84))

export const defaultBasemap: Basemap = {
  mode: 'offline', tk: '', imagery: false, url: '', layer: '', matrixSet: '', projection: VIEW_CRS,
  wmtsStyle: 'default', wmtsFormat: 'image/png', wmtsEncoding: 'KVP', matrixIds: '', resolutions: '', origin: '',
}

function offline() {
  const label = {
    font: '500 12px system-ui', fill: new Fill({ color: '#526c87' }),
    stroke: new Stroke({ color: '#f1f7ff', width: 3 }),
  }
  return new Graticule({
    lonLabelPosition: 1, latLabelPosition: 0,
    lonLabelStyle: new Text({ ...label, textBaseline: 'top', offsetY: 9 }),
    latLabelStyle: new Text({ ...label, textAlign: 'start', offsetX: 8 }),
    showLabels: true, wrapX: false, targetSize: 118,
    intervals: [90, 45, 20, 10, 5, 1, .5, .1, .05, .02, .01, .005, .002, .001, .0005],
    strokeStyle: new Stroke({ color: '#c7ddf7', width: 1 }),
    lonLabelFormatter: value => Math.abs(value).toFixed(3) + '° ' + (value < 0 ? 'W' : 'E'),
    latLabelFormatter: value => Math.abs(value).toFixed(3) + '° ' + (value < 0 ? 'S' : 'N'),
  })
}

export function tiandituTemplate(mode: 'proxy' | 'direct', layer: string, key: string) {
  const tk = encodeURIComponent(key.trim())
  return mode === 'proxy'
    ? '/api/tianditu/tile/' + layer + '/{z}/{x}/{y}?tk=' + tk
    : 'https://t0.tianditu.gov.cn/DataServer?T=' + layer + '_w&X={x}&Y={y}&L={z}&tk=' + tk
}

const csv = (value: string) => value.trim().split(/[\s,，]+/).filter(Boolean)
export function createBasemap(config: Basemap): BaseLayer[] {
  const { mode, projection, url, layer } = config
  if (mode === 'offline') return [offline()]
  if (mode === 'proxy' || mode === 'direct') {
    if (!config.tk.trim()) throw new Error('请输入天地图密钥。')
    const layers = config.imagery ? ['img', 'cia'] : ['vec', 'cva']
    return layers.map(id => new TileLayer({ source: new XYZ({
      url: tiandituTemplate(mode, id, config.tk), projection: VIEW_CRS, minZoom: 1, maxZoom: 18,
    }) }))
  }
  if (!url.trim() || !/^(https?:\/\/|\/(?!\/))/i.test(url)) throw new Error('请填写 HTTP(S) 或同源相对路径的 GIS 服务地址。')
  const proj = get(projection)
  if (!proj) throw new Error('请选择 GIS 服务坐标系。')
  const shared = { projection: proj, url: url.trim(), crossOrigin: 'anonymous', wrapX: false } as const
  if (mode === 'xyz') {
    if (!['{x}', '{z}'].every(token => url.includes(token)) || !(url.includes('{y}') || url.includes('{-y}')))
      throw new Error('XYZ 地址须包含 {z}、{x} 与 {y} 或 {-y}。')
    return [new TileLayer({ source: new XYZ({ ...shared, maxZoom: 22, tileSize: 256 }) })]
  }
  if (!layer.trim()) throw new Error('请填写图层名称。')
  if (mode === 'wms') return [new TileLayer({ source: new TileWMS({ ...shared, params: { LAYERS: layer.trim() } }) })]
  if (!config.matrixSet.trim()) throw new Error('请填写 WMTS 矩阵集。')
  const extent = proj.getExtent()
  const base = getWidth(extent) / (projection === VIEW_CRS ? 256 : 512)
  const resolutions = config.resolutions.trim() ? csv(config.resolutions).map(Number)
    : Array.from({ length: 19 }, (_, index) => base / 2 ** index)
  const matrixIds = config.matrixIds.trim() ? csv(config.matrixIds) : resolutions.map((_, index) => String(index))
  const origin = config.origin.trim() ? csv(config.origin).map(Number) : getTopLeft(extent)
  if (matrixIds.length !== resolutions.length || origin.length !== 2 || origin.some(x => !Number.isFinite(x)) ||
    resolutions.some((x, i) => !Number.isFinite(x) || x <= 0 || (i > 0 && x >= resolutions[i - 1]))) {
    throw new Error('WMTS 矩阵编号与分辨率须等长，分辨率须严格递减，原点须为两个数值。')
  }
  return [new TileLayer({ source: new WMTS({
    ...shared, layer: layer.trim(), matrixSet: config.matrixSet.trim(), style: config.wmtsStyle,
    format: config.wmtsFormat, requestEncoding: config.wmtsEncoding,
    tileGrid: new WMTSTileGrid({ origin, resolutions, matrixIds, tileSize: 256 }),
  }) })]
}
