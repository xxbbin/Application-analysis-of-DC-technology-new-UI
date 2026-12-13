<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { api, downloadBlob, downloadName } from './api'
import { defaultBasemap } from './basemap'
import { horizons, num, pct, periodLabels, perspectiveLabels, perspectives, recommendedPlan, thresholdHint, tierColor, tierText } from './presentation'
import { allocations, type Allocation } from './spatial'
import { createWorkbench, overrideParcel, snapshot, withNature } from './state'
import type { Basemap, Horizon, Nature, Overlay, ParcelInput, Perspective, PlanningRequest, PlanResult, Preview, SearchItem, Sensitivity, Settings, Spec, ViewMode } from './types'
import AdvancedSettings from './components/AdvancedSettings.vue'
import AnalysisPanel from './components/AnalysisPanel.vue'
import BasemapDialog from './components/BasemapDialog.vue'
import EvolutionPanel from './components/EvolutionPanel.vue'
import Inspector from './components/Inspector.vue'
import ManualEditor from './components/ManualEditor.vue'
import MapWorkspace from './components/MapWorkspace.vue'
import PlanImport from './components/PlanImport.vue'
import PlatformImport from './components/PlatformImport.vue'
import SensitivityCharts from './components/SensitivityCharts.vue'

const { analysis, pending, horizon, perspective, zoneId, period, run } = createWorkbench(api.evaluate)
const spec = shallowRef<Spec>()
const dialog = ref<'platform' | 'manual' | 'basemap'>()
const showPlan = ref(false)
const busy = ref('')
const error = ref('')
const info = ref('')
const sourceLabel = ref('')
const compare = ref(false)
const mode = ref<ViewMode>('hybrid')
const basemap = ref<Basemap>({ ...defaultBasemap })
const selectedParcel = ref<{ id: string; zoneId: string | null }>()
const previewOverlay = shallowRef<Overlay | null>(null)
const registeredOverlay = shallowRef<Overlay | null>(null)
const mapView = ref<InstanceType<typeof MapWorkspace>>()
const inspector = ref<HTMLElement>()
const exportMenu = ref<HTMLDetailsElement>()
const dataRevision = ref(0)
const sensitive = shallowRef<Sensitivity>()
const sensitivityError = ref('')
const sensitivityLoading = ref(false)
const slice = ref<number>()
const refresh = ref(0)
const viewTabs: { key: ViewMode; label: string }[] = [
  { key: 'parcels', label: '地块渗透率' }, { key: 'heat', label: '直流负荷热力' },
  { key: 'tiers', label: '四档研判' }, { key: 'hybrid', label: 'M1 混联拆解' }, { key: 'charts', label: '灵敏度相图' },
]
const name = (id: string | null) => id ? spec.value?.sequence_catalog.find(row => row.sequence_id === id)?.name || id : '—'
const scale = computed(() => analysis.value?.request.dc_converter_cost_scale ?? spec.value?.macro_defaults.dc_converter_cost_scale_default ?? 1)
const geo = computed(() => !!period.value && (Object.values(period.value.zones).some(result =>
  result.zone.geometry || result.zone.parcels?.some(parcel => parcel.geometry)) ||
  period.value.unassigned_parcels.some(parcel => parcel.geometry)))
const decision = computed(() => period.value?.decisions[perspective.value])
const network = computed(() => period.value ? recommendedPlan(period.value, perspective.value) : null)
const selected = computed(() => selectedParcel.value && period.value ? allocations(period.value)
  .find(row => row.parcel.id === selectedParcel.value?.id && row.zoneId === selectedParcel.value?.zoneId) : undefined)
const original = computed(() => analysis.value?.request.parcels?.find(row => row.id === selected.value?.parcel.id))
const overlay = computed(() => showPlan.value ? previewOverlay.value : registeredOverlay.value)
const statusText = computed(() => busy.value || (pending.value ? '正在计算双水平年与三口径…' : ''))

watch([horizon, perspective, zoneId, analysis], () => { slice.value = undefined }, { flush: 'sync' })
watch([analysis, horizon, perspective, zoneId, slice, refresh], (_, __, onCleanup) => {
  const current = analysis.value
  sensitivityError.value = ''
  if (!current || !zoneId.value) {
    sensitive.value = undefined
    sensitivityLoading.value = false
    return
  }
  sensitivityLoading.value = true
  const abort = new AbortController()
  const timer = window.setTimeout(async () => {
    try {
      const result = await api.sensitivity({
        planning_request: current.request, zone_id: zoneId.value, horizon: horizon.value,
        perspective: perspective.value, dc_converter_cost_scale: scale.value, dc_penetration: slice.value,
      }, abort.signal)
      if (!abort.signal.aborted) sensitive.value = result
    } catch (e) {
      if (!abort.signal.aborted) { sensitivityError.value = (e as Error).message; sensitive.value = undefined }
    } finally {
      if (!abort.signal.aborted) sensitivityLoading.value = false
    }
  }, 100)
  onCleanup(() => { window.clearTimeout(timer); abort.abort() })
})
watch(period, value => {
  if (value && !Object.hasOwn(value.zones, zoneId.value)) zoneId.value = Object.keys(value.zones)[0] ?? ''
})

async function evaluateInput(input: PlanningRequest, options?: { label: string; preview?: Preview; overlay?: Overlay }) {
  error.value = ''
  try {
    const request = { ...input, perspective: perspective.value }
    if (!await run(request)) return false
    if (options) {
      sourceLabel.value = options.label
      selectedParcel.value = undefined
      registeredOverlay.value = options.overlay ?? null
      const preview = options.preview
      info.value = preview ? [
        '导入 ' + preview.stats.parcel_count + ' 地块 / ' + preview.stats.grid_count + ' 片区',
        preview.stats.area_coverage_ratio == null ? '' : '面积覆盖 ' + pct(preview.stats.area_coverage_ratio),
        ...new Set(preview.warnings),
      ].filter(Boolean).join(' · ') : ''
      dataRevision.value++
      const currentPeriod = period.value
      const hasSplit = Object.values(currentPeriod?.zones ?? {}).some(zone =>
        zone.candidates_by_perspective[perspective.value].HYBRID_AC_DC?.hybrid_split)
      mode.value = !geo.value ? 'charts' : hasSplit ? 'hybrid' : 'parcels'
      await fitMap()
    }
    return true
  } catch (e) { error.value = (e as Error).message; return false }
}

async function initialize() {
  error.value = ''
  busy.value = '正在读取权威参数…'
  try { spec.value = await api.spec() }
  catch (e) { error.value = (e as Error).message }
  finally { busy.value = '' }
  if (spec.value) await loadDemo()
}
async function loadDemo() {
  if (!spec.value) return
  busy.value = '正在导入横琴演示…'
  error.value = ''
  try {
    const preview = await api.platform(spec.value.platform_demo)
    busy.value = ''
    await importPreview(preview, '横琴集聚 / 弥散演示')
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = '' }
}
async function importPreview(preview: Preview, label = '平台 GeoJSON / JSON') {
  dialog.value = undefined
  if (await evaluateInput(preview.planning_request, { label, preview })) {
    showPlan.value = false
  }
}
async function importPlan(result: PlanResult) {
  const mapped = result.registration ? {
    src: 'data:image/png;base64,' + result.preview_base64, corners: result.registration.corners,
    opacity: result.registration.opacity ?? previewOverlay.value?.opacity ?? spec.value!.plan_defaults.opacity,
  } : undefined
  const label = result.coordinate_system ? 'DXF 控规图' : '控规图纸解析'
  if (result.llm) result.warnings = [...result.warnings,
    result.llm.ok ? '视觉模型定类 ' + result.llm.classified + ' 项' : '视觉模型调用失败，已采用离线识图。' + (result.llm.message ?? '')]
  if (await evaluateInput(result.planning_request, { label, preview: result, overlay: mapped })) {
    showPlan.value = false
    await fitMap()
  }
}
async function loadManual(request?: PlanningRequest) {
  if (!spec.value) return
  if (request) dialog.value = undefined
  if (await evaluateInput(snapshot(request ?? spec.value.benchmark), { label: request ? '手工片区' : '三片区基准算例' })) {
    dialog.value = undefined
    showPlan.value = false
  }
}
function openPlan() {
  if (mode.value === 'charts') mode.value = 'parcels'
  showPlan.value = true
}
async function fitMap() {
  await nextTick()
  mapView.value?.fit()
}
function setZone(id: string) {
  zoneId.value = id
  selectedParcel.value = undefined
}
function inspectOnMap(id: string) {
  setZone(id)
  if (window.matchMedia('(max-width: 850px)').matches) inspector.value?.scrollIntoView({ block: 'nearest' })
}
function inspectParcel(row: Allocation) {
  if (row.zoneId) zoneId.value = row.zoneId
  selectedParcel.value = { id: row.parcel.id, zoneId: row.zoneId }
  if (window.matchMedia('(max-width: 850px)').matches) inspector.value?.scrollIntoView({ block: 'nearest' })
}
function inspectEvolution(id: string, year: Horizon) {
  horizon.value = year
  compare.value = false
  setZone(id)
  inspector.value?.scrollIntoView({ block: 'nearest' })
}
function applySettings(settings: Settings, nature: Nature | 'source') {
  if (!analysis.value) return
  const draft = { ...analysis.value.request, ...settings }
  void evaluateInput(nature === 'source' ? draft : withNature(draft, nature))
}
function applyOverride(id: string, kw: number | null, fraction: ParcelInput['custom_dc_penetration']) {
  if (!analysis.value) return
  try { void evaluateInput(overrideParcel(analysis.value.request, id, kw, fraction)) }
  catch (e) { error.value = (e as Error).message }
}
function changePerspective(value: Perspective) { perspective.value = value }
async function locate(item: SearchItem) {
  dialog.value = undefined
  if (mode.value === 'charts') mode.value = 'parcels'
  await nextTick()
  mapView.value?.locate(item)
}
async function exportFile(kind: 'geojson' | 'excel' | 'docx' | 'png') {
  if (exportMenu.value) exportMenu.value.open = false
  error.value = ''
  busy.value = '正在生成成果…'
  try {
    if (kind === 'png') {
      if (!mapView.value) throw new Error('切换到任一地图视图后即可导出 PNG。')
      downloadBlob(await mapView.value.exportPng(), '区域交直流规划专题图.png')
    } else if (analysis.value) {
      const response = await api.export(kind, { ...analysis.value.request, perspective: perspective.value })
      const extension = kind === 'excel' ? 'xlsx' : kind
      downloadBlob(await response.blob(), downloadName(response.headers.get('Content-Disposition'), '规划成果.' + extension))
    }
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = '' }
}
onMounted(initialize)
onBeforeUnmount(() => { previewOverlay.value = null })
</script>

<template>
  <header class="app-header">
    <div class="identity"><div class="app-mark" aria-hidden="true">Ω</div><div>
      <h1>区域交直流规划工作台</h1><p>技术应用研判与电压等级序列规划</p>
    </div></div>
    <div class="header-actions">
      <span v-if="spec" class="spec-version">规范 v{{ spec.metadata.version }}</span>
      <button :disabled="!spec" @click="dialog = 'basemap'">底图与定位</button>
      <details ref="exportMenu" class="export-menu">
        <summary>成果导出 <span aria-hidden="true">▾</span></summary>
        <div class="menu-items">
          <button :disabled="!analysis || !!statusText" @click="exportFile('geojson')">GeoJSON 地理成果</button>
          <button :disabled="!analysis || !!statusText" @click="exportFile('excel')">Excel 研判台账</button>
          <button :disabled="!analysis || !!statusText" @click="exportFile('docx')">Word 选型计算书</button>
          <button :disabled="mode === 'charts' || !mapView || !!statusText" @click="exportFile('png')">当前地图 PNG</button>
        </div>
      </details>
    </div>
  </header>
  <div class="input-toolbar">
    <div class="entry-actions" aria-label="数据接入">
      <button class="primary" :disabled="!spec || !!statusText" @click="dialog = 'platform'">导入平台成果</button>
      <button :disabled="!spec || !!statusText" @click="openPlan">上传控规图纸</button>
      <button :disabled="!spec || !!statusText" @click="dialog = 'manual'">手工片区参数</button>
    </div>
    <div class="quick-actions" aria-label="基准算例">
      <button :disabled="!spec || !!statusText" @click="loadDemo">横琴演示</button>
      <button :disabled="!spec || !!statusText" @click="loadManual()">三片区基准算例</button>
    </div>
  </div>
  <main class="workbench">
    <div v-if="error" class="notice error work-notice" role="alert">
      <span>{{ error }}</span><button v-if="!spec" @click="initialize">重试</button><button v-else @click="error = ''">关闭</button>
    </div>
    <div v-if="statusText" class="busy-status" role="status">{{ statusText }}</div>
    <template v-if="spec">
      <section class="panel project-summary" aria-label="项目概览">
        <div class="project-top">
          <div><p class="source-type">{{ sourceLabel || '项目研判' }}</p>
            <h2>{{ analysis?.result.project_name || '请选择数据入口' }}</h2></div>
          <div class="project-controls">
            <div class="segments" aria-label="水平年">
              <button v-for="year in horizons" :key="year" :aria-pressed="horizon === year && !compare"
                @click="horizon = year; compare = false">{{ periodLabels[year] }}</button>
              <button :aria-pressed="compare" :disabled="!analysis" @click="compare = !compare">并排对照</button>
            </div>
            <div class="segments" aria-label="经济口径">
              <button v-for="key in perspectives" :key="key" :aria-pressed="perspective === key"
                @click="changePerspective(key)">{{ perspectiveLabels[key] }}</button>
            </div>
          </div>
        </div>
        <div v-if="period" class="overview-grid">
          <div><span>研判片区</span><strong>{{ Object.keys(period.zones).length }} <small>个</small></strong></div>
          <div><span>规划面积</span><strong>{{ num(period.total_area_km2) }} <small>km²</small></strong></div>
          <div><span>片区合计峰荷</span><strong>{{ num(period.total_load_mw) }} <small>MW</small></strong></div>
          <div><span>综合直流渗透率</span><strong>{{ pct(period.dc_penetration) }}</strong></div>
          <div><span>推荐总年费用</span><strong>{{ num(network?.costs[perspective]) }} <small>万元/年</small></strong></div>
          <div><span>全域应用研判</span><strong class="overview-tier" :style="{ color: tierColor(decision) }">{{ tierText(decision) }}</strong></div>
        </div>
      </section>
      <details v-if="info" class="import-info"><summary>查看导入与覆盖信息</summary><p>{{ info }}</p></details>
      <p v-if="thresholdHint(decision, spec.decision_defaults.experience_threshold)" class="notice work-notice">
        {{ thresholdHint(decision, spec.decision_defaults.experience_threshold) }}
      </p>
      <EvolutionPanel v-if="compare && analysis" :result="analysis.result" :perspective="perspective" :name="name" expanded @inspect="inspectEvolution" />
      <div class="workspace-grid" :class="{ 'showing-plan': showPlan }">
        <PlanImport v-if="showPlan" :spec="spec" @overlay="previewOverlay = $event" @ready="importPlan" @close="showPlan = false" @fit="fitMap" />
        <section class="panel work-area">
          <header class="panel-heading map-heading">
            <div><h2>{{ mode === 'charts' ? '灵敏度研判' : '空间研判' }}</h2><p>{{ periodLabels[horizon] }} · {{ perspectiveLabels[perspective] }}</p></div>
            <nav class="segments map-tabs" aria-label="专题视图">
              <button v-for="tab in viewTabs" :key="tab.key" :aria-pressed="mode === tab.key" @click="mode = tab.key">{{ tab.label }}</button>
            </nav>
          </header>
          <MapWorkspace v-if="mode !== 'charts'" ref="mapView" :period="period" :perspective="perspective" :mode="mode" :basemap="basemap"
            :anchor="spec.plan_defaults.anchor" :zone-id="zoneId" :project="String(dataRevision)"
            :overlay="overlay" :gray-fraction="spec.decision_defaults.gray_zone_fraction"
            @parcel="inspectParcel" @zone="inspectOnMap" @basemap="dialog = 'basemap'" @error="error = $event" />
          <SensitivityCharts v-else :data="sensitive" :name="name" :loading="sensitivityLoading" :error="sensitivityError"
            :gray-fraction="spec.decision_defaults.gray_zone_fraction" @slice="slice = $event" @retry="refresh++" />
        </section>
        <div v-if="!showPlan" ref="inspector" class="inspector-slot">
          <Inspector :period="period" :perspective="perspective" :zone-id="zoneId" :selected="selected" :input="original"
            :threshold="spec.decision_defaults.experience_threshold" :scale="scale" :pending="pending" :name="name"
            @zone="setZone" @close-parcel="selectedParcel = undefined" @override="applyOverride" @hybrid="mode = 'hybrid'" />
        </div>
      </div>
      <AdvancedSettings :spec="spec" :request="analysis?.request" :pending="pending" @apply="applySettings" />
      <AnalysisPanel v-if="period" :period="period" :perspective="perspective" :name="name" :zone-id="zoneId"
        :scale="scale" @perspective="changePerspective" @zone="setZone" />
      <SensitivityCharts v-if="mode !== 'charts' && analysis" :data="sensitive" :name="name" :loading="sensitivityLoading" :error="sensitivityError"
        :gray-fraction="spec.decision_defaults.gray_zone_fraction" @slice="slice = $event" @retry="refresh++" />
      <EvolutionPanel v-if="!compare && analysis" :result="analysis.result" :perspective="perspective" :name="name" :expanded="false" @inspect="inspectEvolution" />
      <PlatformImport v-if="dialog === 'platform'" :demo="spec.platform_demo" @ready="importPreview" @close="dialog = undefined" />
      <ManualEditor v-if="dialog === 'manual'" :benchmark="spec.benchmark" :support="spec.inter_zone_defaults.mutual_support_ratio"
        :initial="analysis?.request.zones?.length && !geo ? analysis.request : undefined" @ready="loadManual" @close="dialog = undefined" />
      <BasemapDialog v-if="dialog === 'basemap'" :config="basemap" :extent="mapView?.searchExtent()"
        @apply="basemap = $event; dialog = undefined; if (mode === 'charts') mode = 'parcels'"
        @close="dialog = undefined" @locate="locate" />
    </template>
  </main>
</template>
