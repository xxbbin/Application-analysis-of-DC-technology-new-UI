<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { api, stored, storeLocal, type AnalyzeMode } from '../api'
import { num } from '../presentation'
import { previewOverlay } from '../spatial'
import type { Overlay, PlanResult, Preflight, Registration, Spec, Vision, XY } from '../types'

const props = defineProps<{ spec: Spec }>()
const emit = defineEmits<{ overlay: [Overlay | null]; ready: [PlanResult]; close: []; fit: [] }>()
const key = 'dc-planning.vision-key'
const file = ref<File>()
const preview = ref<Preflight>()
const registration = ref<Registration>({ opacity: props.spec.plan_defaults.opacity })
const overrides = ref<Record<string, string>>({})
const cornerText = ref('')
const epsg = ref<number>()
const manualColors = ref<{ color: string; code: string; tolerance: number }[]>([])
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

function userCorners() {
  if (!cornerText.value.trim()) return undefined
  const rows = cornerText.value.trim().split(/[\n;；]+/).map(line => line.trim().split(/[,，\s]+/).map(Number))
  if (rows.length !== 4 || rows.some(row => row.length !== 2 || row.some(value => !Number.isFinite(value)) ||
    Math.abs(row[0]) > 180 || Math.abs(row[1]) >= 90)) throw new Error('请逐行输入左上、右上、右下、左下四角经纬度。')
  return rows as XY[]
}

function numericRegistration(): Registration {
  const parsed = Object.fromEntries(Object.entries(registration.value).filter(([, value]) =>
    typeof value === 'number' && Number.isFinite(value)))
  return { ...parsed, opacity: registration.value.opacity, corners: userCorners() }
}

const overlay = computed(() => {
  if (!preview.value) return null
  if (isDxf.value) return preview.value.registration ? {
    src: 'data:image/png;base64,' + preview.value.preview_base64,
    corners: preview.value.registration.corners, opacity: registration.value.opacity,
  } : null
  try { return previewOverlay(preview.value, numericRegistration(), anchor) }
  catch { return null }
})
watch(overlay, value => emit('overlay', value))
onBeforeUnmount(() => emit('overlay', null))

function dxfOptions() {
  const { center_lon, center_lat } = numericRegistration()
  return { anchor: [center_lon ?? anchor[0], center_lat ?? anchor[1]], epsg: Number(epsg.value) || undefined }
}

async function loadPreview() {
  if (!file.value) return
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    preview.value = await api.preflight(file.value, isDxf.value ? dxfOptions() : undefined)
    overrides.value = {}
    if (overlay.value) emit('fit')
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
function selectFile(event: Event) {
  file.value = (event.target as HTMLInputElement).files?.[0]
  preview.value = undefined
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
      registration: numericRegistration(),
      overrides: Object.fromEntries(Object.entries(overrides.value).filter(([, code]) => code)),
      color_rules: manualColors.value.map(rule => ({
        rgb: [1, 3, 5].map(index => Number.parseInt(rule.color.slice(index, index + 2), 16)),
        land_code: rule.code, tolerance: rule.tolerance,
      })),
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
  <section class="panel plan-panel">
    <header class="panel-heading"><div><h2>控规图纸预检与配准</h2><p>PDF 首页、JPG、PNG 或 DXF</p></div><button @click="emit('close')">关闭</button></header>
    <form class="panel-content stack" @submit.prevent="analyze(false)">
      <label>选择图纸<input type="file" accept=".pdf,.jpg,.jpeg,.png,.dxf" :disabled="busy" @change="selectFile" /></label>
      <datalist id="landuse-options"><option v-for="(land, code) in spec.landuses" :key="code" :value="code">{{ land.name }}</option></datalist>
      <div v-if="file" class="form-grid">
        <label>{{ isDxf ? 'CAD 锚点' : '图心' }}经度<input v-model.number="registration.center_lon" type="number" min="-180" max="180" step="any" :placeholder="placeholderAnchor[0]" /></label>
        <label>{{ isDxf ? 'CAD 锚点' : '图心' }}纬度<input v-model.number="registration.center_lat" type="number" min="-89.9999" max="89.9999" step="any" :placeholder="placeholderAnchor[1]" /></label>
        <template v-if="isDxf">
          <label>坐标系 EPSG<input v-model.number="epsg" type="number" min="1" step="1" placeholder="自动 / 本地米制" /></label>
          <button type="button" :disabled="busy" @click="loadPreview">重新预检</button>
        </template>
        <template v-else>
          <label>比例尺 m/px<input v-model.number="registration.m_per_pixel" type="number" min=".000001" step="any" :placeholder="String(preview?.scale.m_per_pixel ?? '待确认')" /></label>
          <label>顺时针旋转 °<input v-model.number="registration.rotation_deg" type="number" step="any" placeholder="0" /></label>
          <label>实际图幅宽 m<input v-model.number="registration.width_m" type="number" min=".000001" step="any" placeholder="可选" /></label>
          <label>实际图幅高 m<input v-model.number="registration.height_m" type="number" min=".000001" step="any" placeholder="可选" /></label>
        </template>
      </div>
      <details v-if="preview && !isDxf" class="inner-details">
        <summary>四角控制点与手工颜色规则</summary>
        <label>左上、右上、右下、左下（经度,纬度；每行一组）
          <textarea v-model="cornerText" rows="4" placeholder="可选，须形成仿射平行四边形" /></label>
        <div v-for="(rule, index) in manualColors" :key="index" class="color-rule">
          <label>颜色<input v-model="rule.color" type="color" /></label>
          <label>用地编码<input v-model.trim="rule.code" list="landuse-options" required /></label>
          <label>色差容限<input v-model.number="rule.tolerance" type="number" min=".1" max="100" step="any" required /></label>
          <button type="button" @click="manualColors.splice(index, 1)">删除</button>
        </div>
        <button type="button" @click="manualColors.push({ color: '#aabbcc', code: '', tolerance: 10 })">添加颜色规则</button>
      </details>
      <div v-if="preview" class="stack">
        <div class="inline-form">
          <label>配准透明度 {{ num(registration.opacity * 100, 0) }}%
            <input v-model.number="registration.opacity" type="range" min="0" max="1" step=".05" /></label>
          <button type="button" :disabled="!overlay" @click="emit('fit')">定位图纸</button>
        </div>
        <img class="plan-preview" :src="'data:image/png;base64,' + preview.preview_base64" alt="图纸预检缩略图" />
        <p class="muted">{{ preview.width_px }} × {{ preview.height_px }} px ·
          {{ preview.scale.m_per_pixel == null ? '比例尺待确认' : num(preview.scale.m_per_pixel, 4) + ' m/px' }}
          · 图例 {{ preview.legend_stats.classified }} / {{ preview.legend_stats.total }} 已识别
          <span v-if="preview.coordinate_system"> · {{ preview.coordinate_system }}</span>
          <span v-else-if="sources[preview.scale.source]"> · {{ sources[preview.scale.source] }}</span></p>
        <p v-if="preview.scale.needs_scale_confirm && !overlay" class="notice">请录入比例尺、实际图幅或四角控制点后再分析。</p>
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
        <p v-if="preview.warnings.length" class="notice">{{ preview.warnings.join(' ') }}</p>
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
      <p v-if="error" class="notice error" role="alert">{{ error }}</p>
      <p v-if="message" class="notice" role="status">{{ message }}</p>
      <button class="primary" :disabled="busy || !preview || (!isDxf && !overlay)">{{ busy ? '正在处理图纸…' : '解析图纸并研判' }}</button>
    </form>
  </section>
</template>
