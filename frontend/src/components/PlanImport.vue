<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { api, stored, storeLocal, type AnalyzeMode } from '../api'
import { num, pct, planningText } from '../presentation'
import { overlayGeoToPixel, previewOverlay, transformRegistration,
  type MapViewport, type RegistrationMethod, type RegistrationMode, type RegistrationPreview } from '../spatial'
import type { Basemap, ControlPoint, Overlay, PlanResult, Preflight, Registration, SkeletonMatch, Spec, Vision, XY } from '../types'

const props = defineProps<{ spec: Spec; docked: boolean; registrationMode: RegistrationMode
  basemap: Pick<Basemap, 'mode' | 'tk'>; getViewport: () => MapViewport | undefined }>()
const emit = defineEmits<{
  overlay: [Overlay | null]; ready: [PlanResult]; dock: [fit: boolean]; fit: []
  registration: [RegistrationPreview | null]; 'update:registrationMode': [RegistrationMode]
}>()
const key = 'dc-planning.vision-key'
const file = ref<File>()
const preview = ref<Preflight>()
const registration = ref<Registration>({ opacity: props.spec.plan_defaults.opacity })
const overrides = ref<Record<string, string>>({})
let initialPosition: Registration | undefined
let controlBase: Registration | undefined
const method = ref<RegistrationMethod | null>(null)
const controlMethod = computed(() => method.value === 'control-4' || method.value === 'control-6')
const pairs = ref<ControlPoint[]>([])
const pendingPixel = ref<XY>()
const picking = ref(false)
const pointLimit = computed(() => method.value === 'control-4' ? 4 : 6)
const reference = ref<object>()
const match = ref<SkeletonMatch>()
const showSkeleton = ref(true)
let beforeMatch: Registration | undefined
const epsg = ref<number>()
const vision = ref<Vision>({ base_url: '', model: '', api_key: stored(key) })
const error = ref('')
const message = ref('')
const busy = ref(false)
const probing = ref(false)
const storageError = ref(false)
const isDxf = computed(() => /\.dxf$/i.test(file.value?.name ?? ''))
const anchor = props.spec.plan_defaults.anchor
const visionReady = computed(() => Object.values(vision.value).every(value => value.trim()))
const placeholderAnchor = computed(() => [String(anchor[0]), String(anchor[1])])
watch(() => vision.value.api_key, value => { storageError.value = !storeLocal(key, value) })

const overlay = computed(() => {
  if (!preview.value) return null
  if (isDxf.value) return preview.value.registration ? {
    src: 'data:image/png;base64,' + preview.value.preview_base64,
    corners: preview.value.registration.corners, opacity: registration.value.opacity,
  } : null
  try { return previewOverlay(preview.value, registration.value, anchor) }
  catch { return null }
})
watch(overlay, value => emit('overlay', value))
const registrationPreview = computed<RegistrationPreview | null>(() => props.docked && overlay.value && !isDxf.value && !busy.value
  ? { current: registration.value, pairs: controlMethod.value ? pairs.value : [], pendingPixel: pendingPixel.value,
      picking: picking.value, pointLimit: pointLimit.value,
      skeleton: method.value === 'skeleton' && showSkeleton.value ? match.value : undefined } : null)
watch(registrationPreview, value => emit('registration', value))
onBeforeUnmount(() => { emit('overlay', null); emit('registration', null) })

function applyRegistration(position: Registration, fromControl = false) {
  if (!preview.value) return false
  try {
    const next = { ...position, opacity: registration.value.opacity }
    const mapped = previewOverlay(preview.value, next, anchor)
    if (!mapped || !mapped.corners.every(([x, y]) => Math.abs(x) <= 180 && Math.abs(y) < 90)) {
      throw new Error('配准后的比例尺或经纬度超出有效范围。')
    }
    registration.value = next
    if (!fromControl) {
      match.value = undefined
      beforeMatch = undefined
      if (controlMethod.value && position.control_points && position.control_points.length === pointLimit.value) pairs.value = position.control_points
      else { pairs.value = []; controlBase = undefined }
    }
    error.value = ''
    return true
  } catch (e) {
    error.value = (e as Error).message
    return false
  }
}

function resetPosition() {
  if (!initialPosition) return
  stopPicking()
  emit('update:registrationMode', 'uniform')
  applyRegistration(initialPosition)
  emit('fit')
}

function selectMethod(value: RegistrationMethod) {
  stopPicking()
  method.value = method.value === value ? null : value
  const active = registration.value.control_points
  pairs.value = controlMethod.value && active?.length === pointLimit.value ? active : []
  error.value = ''
}
function stopPicking() {
  picking.value = false
  pendingPixel.value = undefined
}
function togglePicking() {
  if (picking.value) stopPicking()
  else {
    if (!pairs.value.length) controlBase = registration.value
    picking.value = true
    error.value = ''
  }
}
function setPairs(next: ControlPoint[]) {
  if (next.length === pointLimit.value && !applyRegistration({
    opacity: registration.value.opacity, transform_mode: method.value === 'control-6' ? 'tps' : 'homography', control_points: next,
  }, true)) return false
  if (next.length === pointLimit.value) {
    match.value = undefined
    beforeMatch = undefined
  }
  pairs.value = next
  return true
}
function pickControl(geo: XY) {
  if (!picking.value || !overlay.value || !preview.value) return
  if (pendingPixel.value) {
    if (setPairs([...pairs.value, { pixel: pendingPixel.value, geo }])) {
      pendingPixel.value = undefined
      if (pairs.value.length === pointLimit.value) stopPicking()
    }
    return
  }
  try {
    const [x, y] = overlayGeoToPixel(overlay.value, geo)
    const { width_px: width, height_px: height } = preview.value
    if (!(x >= -1e-6 && x <= width + 1e-6 && y >= -1e-6 && y <= height + 1e-6)) {
      throw new Error('请在控规图的虚线边界内选取地标。')
    }
    pendingPixel.value = [Math.min(width, Math.max(0, x)), Math.min(height, Math.max(0, y))]
    error.value = ''
  } catch (e) { error.value = (e as Error).message }
}
function dragControl(index: number, key: keyof ControlPoint, value: XY) {
  setPairs(pairs.value.map((pair, i) => i === index ? { ...pair, [key]: value } : pair))
}
function changePoints(all: boolean) {
  if (pendingPixel.value && !all) { pendingPixel.value = undefined; error.value = ''; return }
  const wasApplied = pairs.value.length === pointLimit.value
  pendingPixel.value = undefined
  pairs.value = all ? [] : pairs.value.slice(0, -1)
  if (wasApplied && overlay.value) {
    applyRegistration(controlBase ?? { opacity: registration.value.opacity,
      transform_mode: 'homography', corners: overlay.value.corners }, true)
  }
  error.value = ''
}

const tiandituKey = computed(() => props.basemap.tk.trim())
const matchReady = computed(() => !!(reference.value || tiandituKey.value))
async function readReference(event: Event) {
  const input = event.target as HTMLInputElement
  reference.value = undefined
  error.value = ''
  const selected = input.files?.[0]
  if (!selected) return
  try {
    const geojson = JSON.parse(await selected.text())
    if (!geojson || typeof geojson !== 'object' || !geojson.type) throw new Error()
    reference.value = geojson
  } catch {
    error.value = '无法读取参考路网 GeoJSON，请核对文件格式。'
    input.value = ''
  }
}
async function matchSkeleton() {
  if (!file.value || !overlay.value || !matchReady.value) return
  const previous = registration.value
  const corners = overlay.value.corners
  busy.value = true
  error.value = ''
  try {
    const result = await api.skeletonMatch(file.value, { initial_corners: corners,
      ...(reference.value ? { reference_geojson: reference.value } : { tianditu_tk: tiandituKey.value }) })
    if (applyRegistration({ ...result.registration, opacity: previous.opacity }, true)) {
      beforeMatch = previous
      match.value = result
      showSkeleton.value = true
      pairs.value = []
      controlBase = undefined
    }
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
function undoMatch() {
  if (beforeMatch) applyRegistration(beforeMatch)
}

function nudgeStep(fine = false) {
  if (fine) return 5
  const mpp = registration.value.m_per_pixel ?? preview.value?.scale.m_per_pixel ?? 5
  return Math.max(10, Math.round(mpp * 5))
}
function adjust(change: Parameters<typeof transformRegistration>[2]) {
  if (overlay.value) applyRegistration(transformRegistration(overlay.value, registration.value, change))
}
const adjustments = computed(() => {
  const step = nudgeStep()
  return [
    { text: '←', label: `向西微移 ${step} 米（按住 Shift 移 5 米）`, dir: [-1, 0] as const },
    { text: '↑', label: `向北微移 ${step} 米（按住 Shift 移 5 米）`, dir: [0, 1] as const },
    { text: '↓', label: `向南微移 ${step} 米（按住 Shift 移 5 米）`, dir: [0, -1] as const },
    { text: '→', label: `向东微移 ${step} 米（按住 Shift 移 5 米）`, dir: [1, 0] as const },
    { text: '缩小', label: '缩小 1%', change: { scale: .99 } },
    { text: '放大', label: '放大 1%', change: { scale: 1.01 } },
    { text: '左旋 0.5°', change: { rotation: -.5 } },
    { text: '右旋 0.5°', change: { rotation: .5 } },
  ]
})
function clickAdjust(item: (typeof adjustments.value)[number], event: MouseEvent) {
  if ('dir' in item && item.dir) {
    const step = nudgeStep(event.shiftKey)
    adjust({ metres: [item.dir[0] * step, item.dir[1] * step] })
  } else if ('change' in item && item.change) {
    adjust(item.change)
  }
}
const methods = [
  { id: 'control-4', label: '4 控制点' }, { id: 'control-6', label: '6 控制点' }, { id: 'skeleton', label: '道路骨架匹配' },
] as const
defineExpose({ applyRegistration, pickControl, dragControl, stopPicking })

function dxfOptions() {
  const { center_lon, center_lat } = registration.value
  return { anchor: [Number.isFinite(center_lon) ? center_lon : anchor[0], Number.isFinite(center_lat) ? center_lat : anchor[1]],
    epsg: Number(epsg.value) || undefined }
}

async function loadPreview() {
  if (!file.value) return
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    preview.value = await api.preflight(file.value, isDxf.value ? dxfOptions() : undefined)
    overrides.value = {}
    if (!isDxf.value) {
      const viewport = props.getViewport()
      const [center_lon, center_lat] = viewport?.center ?? anchor
      const m_per_pixel = preview.value.scale.m_per_pixel ?? (viewport?.widthMetres ?? 6000) * .6 / preview.value.width_px
      const position = { center_lon, center_lat, m_per_pixel, opacity: registration.value.opacity }
      const placed = previewOverlay(preview.value, position, anchor)
      if (!placed) throw new Error('无法将图纸放置在当前地图范围。')
      initialPosition = { corners: placed.corners, opacity: position.opacity, transform_mode: 'affine' }
      applyRegistration(initialPosition)
      emit('update:registrationMode', 'uniform')
      if (!props.docked) emit('dock', false)
    }
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
function selectFile(event: Event) {
  file.value = (event.target as HTMLInputElement).files?.[0]
  method.value = null
  preview.value = undefined
  initialPosition = undefined
  controlBase = undefined
  beforeMatch = undefined
  match.value = undefined
  pairs.value = []
  stopPicking()
  registration.value = { opacity: registration.value.opacity }
  overrides.value = {}
  void loadPreview()
}

async function analyze(useLlm: boolean) {
  if (!file.value || !preview.value) return
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const mode: AnalyzeMode = isDxf.value ? 'dxf' : useLlm ? 'analyze-llm' : 'analyze'
    const options = isDxf.value ? dxfOptions() : {
      registration: registration.value,
      overrides: Object.fromEntries(Object.entries(overrides.value).filter(([, code]) => code)),
    }
    const result = await api.analyze(mode, file.value, options, useLlm ? vision.value : undefined)
    emit('ready', result)
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
async function probe() {
  probing.value = true
  error.value = ''
  message.value = ''
  try {
    const response = await api.visionTest(vision.value)
    if (!response.ok) throw new Error(response.message || '模型连通性测试失败。')
    message.value = response.message || '模型连通性测试通过。'
  } catch (e) { error.value = (e as Error).message }
  finally { probing.value = false }
}
const sources: Record<string, string> = {
  cad_coordinates: 'CAD 坐标', manual_affine: '手工配准', scale_bar_labels: '图示比例尺',
}
</script>

<template>
  <section class="plan-panel">
    <form class="panel-content stack" @submit.prevent="analyze(false)">
      <div v-if="docked && overlay && !isDxf" class="registration-actions">
        <div class="row-actions" role="group" aria-label="地图操作">
          <button type="button" :aria-pressed="registrationMode === 'free-transform'" :disabled="busy"
            @click="stopPicking(); emit('update:registrationMode', registrationMode === 'free-transform' ? 'uniform' : 'free-transform')">自由变形</button>
          <button type="button" :disabled="busy" @click="resetPosition">重置位置</button>
        </div>
        <div class="registration-opacity">
          <label>透明度 {{ num(registration.opacity * 100, 0) }}%
            <input v-model.number="registration.opacity" type="range" min="0" max="1" step=".05" /></label>
          <button type="button" @click="emit('fit')">定位图纸</button>
        </div>
        <div class="adjustments" role="group" aria-label="图纸位置微调">
          <div class="d-pad">
            <button v-for="item in adjustments.slice(0, 4)" :key="item.text" type="button" :aria-label="item.label"
              :title="item.label" :disabled="busy || picking" @click="clickAdjust(item, $event)">{{ item.text }}</button>
            <span aria-hidden="true"></span>
          </div>
          <div class="adjust-transform">
            <button v-for="item in adjustments.slice(4)" :key="item.text" type="button" :aria-label="item.label"
              :title="item.label" :disabled="busy || picking" @click="clickAdjust(item, $event)">{{ item.text }}</button>
          </div>
        </div>
        <small class="muted">点按微移，按住 Shift 每次 5 m；图外 / 空格+左键 / 中键拖底图</small>
        <div class="row-actions registration-methods" role="group" aria-label="图纸配准方法">
          <button v-for="item in methods" :key="item.id" type="button" :aria-pressed="method === item.id"
            :disabled="busy" @click="selectMethod(item.id)">{{ item.label }}</button>
        </div>
        <div v-if="method === 'control-4' || method === 'control-6'" class="stack" :key="method">
          <div class="row-actions">
            <button v-if="pairs.length < pointLimit" type="button" :disabled="busy" :aria-pressed="picking"
              @click="togglePicking">{{ picking ? '退出采点' : pairs.length ? '继续采点' : '开始采点' }} ({{ pairs.length }}/{{ pointLimit }})</button>
            <button type="button" :disabled="busy || (!pairs.length && !pendingPixel)" @click="changePoints(false)">撤销上一点</button>
            <button type="button" :disabled="busy || (!pairs.length && !pendingPixel)" @click="changePoints(true)">清空点位</button>
          </div>
          <p v-if="pairs.length === pointLimit && overlay.mapping" class="registration-status" role="status">
            {{ method === 'control-4' ? '单应透视已生效 · 对照残差' : '薄板样条纠偏已生效 · 局部变形残差' }}
            {{ num(overlay.mapping.rmseMetres, 1) }} m
          </p>
        </div>
        <div v-else-if="method === 'skeleton'" class="stack">
          <p class="muted">先在地图上将图纸大致拖放到目标片区附近，再点击自动匹配。</p>
          <span v-if="tiandituKey && !reference" class="count-chip">当前天地图矢量底图</span>
          <p v-if="!matchReady" class="muted">请先在「底图定位」配置天地图密钥，或上传参考路网 GeoJSON。</p>
          <label class="registration-reference">上传参考路网 GeoJSON
            <input type="file" accept=".geojson,.json" :disabled="busy" @change="readReference" /></label>
          <div class="row-actions">
            <button type="button" :disabled="busy || !matchReady" @click="matchSkeleton">开始道路骨架匹配</button>
          </div>
          <template v-if="match">
            <p class="registration-status" role="status">重合度 {{ pct(match.initial_overlap_score) }} → {{ pct(match.overlap_score) }}
              <template v-if="match.mean_error_m != null"> · 平均偏差 {{ num(match.mean_error_m, 1) }} m</template></p>
            <div class="row-actions">
              <button type="button" :disabled="busy" :aria-pressed="showSkeleton" @click="showSkeleton = !showSkeleton">显隐双骨架</button>
              <button type="button" :disabled="busy" @click="undoMatch">撤销匹配</button>
            </div>
          </template>
        </div>
      </div>
      <label>选择图纸<input type="file" accept=".pdf,.jpg,.jpeg,.png,.dxf" :disabled="busy" @change="selectFile" /></label>
      <datalist id="landuse-options"><option v-for="(land, code) in spec.landuses" :key="code" :value="code">{{ land.name }}</option></datalist>
      <div v-if="isDxf" class="form-grid">
        <label>CAD 锚点经度<input v-model.number="registration.center_lon" type="number" min="-180" max="180" step="any" :placeholder="placeholderAnchor[0]" /></label>
        <label>CAD 锚点纬度<input v-model.number="registration.center_lat" type="number" min="-89.9999" max="89.9999" step="any" :placeholder="placeholderAnchor[1]" /></label>
        <label>坐标系 EPSG<input v-model.number="epsg" type="number" min="1" step="1" placeholder="自动 / 本地米制" /></label>
        <button type="button" :disabled="busy" @click="loadPreview">重新预检</button>
      </div>
      <div v-if="preview" class="stack">
        <div v-if="!docked || isDxf" class="inline-form">
          <label v-if="isDxf">配准透明度 {{ num(registration.opacity * 100, 0) }}%
            <input v-model.number="registration.opacity" type="range" min="0" max="1" step=".05" /></label>
          <button type="button" :disabled="!overlay" @click="docked ? emit('fit') : emit('dock', isDxf)">
            {{ docked ? '定位图纸' : '配准预览' }}
          </button>
        </div>
        <img class="plan-preview" :src="'data:image/png;base64,' + preview.preview_base64" alt="图纸预检缩略图" />
        <p class="muted">{{ preview.width_px }} × {{ preview.height_px }} px ·
          {{ preview.scale.m_per_pixel == null ? '比例尺待确认' : num(preview.scale.m_per_pixel, 4) + ' m/px' }}
          · 图例 {{ preview.legend_stats.classified }} / {{ preview.legend_stats.total }} 已识别
          <span v-if="preview.coordinate_system"> · {{ preview.coordinate_system }}</span>
          <span v-else-if="sources[preview.scale.source]"> · {{ sources[preview.scale.source] }}</span></p>
        <p v-if="!isDxf && preview.scale.needs_scale_confirm" class="notice">图纸未识别到比例尺，分析前请核对地图上的位置和大小。</p>
        <details v-if="preview.legend.length" class="inner-details">
          <summary>核对图例定类</summary>
          <div class="swatches">
            <label v-for="(swatch, index) in preview.legend" :key="swatch.id ?? index">
              <span><i v-if="swatch.colors?.[0]" :style="{ background: 'rgb(' + swatch.colors[0].join(',') + ')' }"></i>
                {{ swatch.label || swatch.land_name || swatch.land_code || '待定类' }}</span>
              <input v-if="swatch.id" v-model.trim="overrides[swatch.id]" list="landuse-options"
                :placeholder="swatch.land_code || '覆写编码'" :aria-label="'图例覆写 ' + (swatch.label || index)" />
              <span v-else>{{ swatch.parcel_count }} 地块</span>
            </label>
          </div>
        </details>
        <p v-if="preview.warnings.length" class="notice">{{ planningText(preview.warnings.join(' ')) }}</p>
      </div>
      <details v-if="!isDxf" class="inner-details">
        <summary>OpenAI 兼容视觉模型（可选）</summary>
        <label>API Base URL<input v-model.trim="vision.base_url" type="url" placeholder="https://服务地址/v1" /></label>
        <label>视觉模型名称<input v-model.trim="vision.model" /></label>
        <label>API Key（浏览器本地保存）<input v-model="vision.api_key" type="password" autocomplete="off" /></label>
        <p v-if="storageError" class="muted">当前浏览器禁止本地存储，密钥仅在此面板可用。</p>
        <div class="row-actions">
          <button type="button" :disabled="!visionReady || probing || busy" @click="probe">{{ probing ? '检测中…' : '测试连通性' }}</button>
          <button type="button" :disabled="!visionReady || !preview || !overlay || busy || probing" @click="analyze(true)">视觉辅助分析</button>
        </div>
      </details>
      <p v-if="error" class="notice error" role="alert">{{ planningText(error) }}</p>
      <p v-if="message" class="notice" role="status">{{ planningText(message) }}</p>
      <button class="primary" :disabled="busy || !preview || (!isDxf && !overlay)">{{ busy ? '正在处理图纸…' : '解析图纸并研判' }}</button>
    </form>
  </section>
</template>

<style scoped>
.registration-actions { display: grid; gap: 7px; }
.registration-actions .row-actions { justify-content: flex-start; gap: 5px; }
.registration-actions button { min-height: 28px; padding: 3px 7px; font-size: .78rem; }
.registration-actions button[aria-pressed="true"] { background: #185a80; color: white; }
.adjustments, .d-pad, .adjust-transform { display: grid; gap: 3px; min-width: 0; }
.adjustments { grid-template-columns: minmax(0, 40%) minmax(0, 1fr); align-items: center; gap: 6px; }
.adjustments button { min-width: 0; white-space: normal; padding: 2px 0; font-size: .75rem; }
.d-pad { grid-template-columns: repeat(3, minmax(0, 1fr)); max-width: 96px; justify-self: center; width: 100%; }
.d-pad button:nth-child(1) { grid-area: 2 / 1; }
.d-pad button:nth-child(2) { grid-area: 1 / 2; }
.d-pad button:nth-child(3) { grid-area: 3 / 2; }
.d-pad button:nth-child(4) { grid-area: 2 / 3; }
.d-pad span { grid-area: 2 / 2; place-self: center; width: 5px; height: 5px; border-radius: 50%; background: var(--muted); }
.adjust-transform { grid-template-columns: repeat(2, minmax(0, 1fr)); grid-auto-rows: 1fr; }
</style>
