<script setup lang="ts">
import UiIcon from './components/UiIcon.vue'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { api, downloadBlob, downloadName } from './api'
import { defaultBasemap } from './basemap'
import { pct, perspectiveLabels, planRanking, planningText } from './presentation'
import { allocations, previewOverlay as makeOverlay, type Allocation, type RegistrationMode, type RegistrationPreview } from './spatial'
import { createWorkbench, overrideParcel, settingsChanged, snapshot, withNature } from './state'
import type { Basemap, Horizon, Nature, Overlay, ParcelInput, Perspective, PhaseYAxis, PlanningRequest, PlanResult,
  PointDCRecommendation, Preview, SearchItem, Sensitivity, Settings, Spec, ViewMode } from './types'
import AnalysisPanel from './components/AnalysisPanel.vue'
import BasemapDialog from './components/BasemapDialog.vue'
import CalculationPanel from './components/CalculationPanel.vue'
import ConclusionPanel from './components/ConclusionPanel.vue'
import DataInputDialog from './components/DataInputDialog.vue'
import Inspector from './components/Inspector.vue'
import MapWorkspace from './components/MapWorkspace.vue'
import SensitivityCharts from './components/SensitivityCharts.vue'
import SettingsDrawer from './components/SettingsDrawer.vue'

const { analysis, pending, horizon, perspective, zoneId, period, run } = createWorkbench(api.evaluate)
const spec = shallowRef<Spec>()
const showInput = ref(false)
const showSettings = ref(false)
const showBasemap = ref(false)
const docked = ref(false)
const busy = ref('')
const error = ref('')
const importInfo = ref('')
const sourceLabel = ref('')
const mode = ref<ViewMode>('recommendation')
const tab = ref<'conclusion' | 'economy' | 'calculation'>('conclusion')
const basemap = ref<Basemap>({ ...defaultBasemap })
const selectedParcel = ref<{ id: string; zoneId: string | null }>()
const previewOverlay = shallowRef<Overlay | null>(null)
const registeredOverlay = shallowRef<Overlay | null>(null)
const showRegisteredOverlay = ref(false)
const registeredOpacity = ref(0)
const registration = shallowRef<RegistrationPreview | null>(null)
const registrationMode = ref<RegistrationMode>('free-transform')
const inputDialog = ref<InstanceType<typeof DataInputDialog>>()
const mapView = ref<InstanceType<typeof MapWorkspace>>()
const results = ref<HTMLElement>()
const resultsScroll = ref<HTMLElement>()
const exportMenu = ref<HTMLDetailsElement>()
const dataRevision = ref(0)
const selectedPlanId = ref('')
const sensitive = shallowRef<Sensitivity>()
const sensitivityError = ref('')
const sensitivityLoading = ref(false)
const slice = ref<{ axis: PhaseYAxis; value: number }>()
const refresh = ref(0)
const mapTabs = [
  { key: 'recommendation', icon: 'map', label: '推荐方案图' }, { key: 'heat', icon: 'hot', label: '直流负荷热力图' },
  { key: 'parcels', icon: 'grid', label: '地块渗透率图' },
] as const
const resultTabs = [
  { key: 'conclusion', icon: 'doc', label: '研判结论' }, { key: 'economy', icon: 'chart', label: '经济对比' }, { key: 'calculation', icon: 'table', label: '计算明细' },
] as const
const social = 'social_total_wan_yr'
const utility = 'utility_with_rel_wan_yr'
const name = (id: string | null) => id ? planningText(spec.value?.sequence_catalog.find(row => row.sequence_id === id)?.name || id) : '—'
const defaultScale = computed(() => spec.value?.macro_defaults.dc_converter_cost_scale_default ?? 1)
const scale = computed(() => analysis.value?.request.dc_converter_cost_scale ?? defaultScale.value)
const ranking = computed(() => period.value ? planRanking(period.value, perspective.value) : [])
const rankedSelection = computed(() => ranking.value.find(row => row.id === selectedPlanId.value) ?? ranking.value[0])
const rows = computed(() => period.value ? allocations(period.value) : [])
const selected = computed(() => selectedParcel.value && rows.value.find(row =>
  row.parcel.id === selectedParcel.value?.id && row.zoneId === selectedParcel.value?.zoneId))
const selectedPoint = computed(() => selected.value && period.value?.point_dc_recommendations.find(point =>
  point.parcel_id === selectedParcel.value?.id && point.zone_id === selectedParcel.value?.zoneId))
const original = computed(() => analysis.value?.request.parcels?.find(row => row.id === selectedParcel.value?.id))
const manualRequest = computed(() => analysis.value?.request.zones?.length && !analysis.value.request.parcels?.length
  ? analysis.value.request : undefined)
const overlay = computed(() => {
  if (docked.value) return previewOverlay.value
  return showRegisteredOverlay.value && registeredOverlay.value
    ? { ...registeredOverlay.value, opacity: registeredOpacity.value } : null
})
const statusText = computed(() => busy.value || (pending.value ? '正在计算双水平年与三口径…' : ''))
const hasSettingsChanges = computed(() => spec.value && analysis.value && settingsChanged(spec.value, analysis.value.request))

watch([horizon, perspective], () => { selectedPlanId.value = '' })
watch(period, value => {
  if (value && !Object.hasOwn(value.zones, zoneId.value)) zoneId.value = Object.keys(value.zones)[0] ?? ''
})
watch([horizon, perspective, zoneId, analysis], () => {
  slice.value = undefined
  sensitive.value = undefined
}, { flush: 'sync' })
watch([analysis, horizon, perspective, zoneId, slice, refresh, tab], (_, __, onCleanup) => {
  sensitivityError.value = ''
  const current = analysis.value
  if (!current || !zoneId.value || tab.value !== 'economy') {
    sensitivityLoading.value = false
    return
  }
  sensitivityLoading.value = true
  const abort = new AbortController()
  const timer = window.setTimeout(async () => {
    try {
      const data = await api.sensitivity({
        planning_request: current.request, zone_id: zoneId.value, horizon: horizon.value,
        perspective: perspective.value, y_axis: slice.value?.axis,
        dc_penetration: slice.value?.axis === 'dc_penetration' ? slice.value.value : undefined,
        dc_converter_cost_scale: slice.value?.axis === 'dc_converter_cost_scale' ? slice.value.value : undefined,
      }, abort.signal)
      if (!abort.signal.aborted) sensitive.value = data
    } catch (e) {
      if (!abort.signal.aborted) { sensitivityError.value = planningText((e as Error).message); sensitive.value = undefined }
    } finally {
      if (!abort.signal.aborted) sensitivityLoading.value = false
    }
  }, 100)
  onCleanup(() => { window.clearTimeout(timer); abort.abort() })
})
watch([tab, selectedParcel], () => { if (resultsScroll.value) resultsScroll.value.scrollTop = 0 })

async function evaluateInput(input: PlanningRequest, options?: { label: string; preview?: Preview; overlay?: Overlay }) {
  error.value = ''
  try {
    if (!await run({ ...input, perspective: perspective.value })) return false
    if (options) {
      selectedPlanId.value = ''
      sourceLabel.value = options.label
      selectedParcel.value = undefined
      registeredOverlay.value = options.overlay ?? null
      showRegisteredOverlay.value = false
      registeredOpacity.value = registeredOverlay.value?.opacity || spec.value!.plan_defaults.opacity
      const preview = options.preview
      importInfo.value = preview ? planningText([
        '导入 ' + preview.stats.parcel_count + ' 地块 / ' + preview.stats.grid_count + ' 片区',
        preview.stats.area_coverage_ratio == null ? '' : '面积覆盖 ' + pct(preview.stats.area_coverage_ratio),
        ...new Set(preview.warnings),
      ].filter(Boolean).join(' · ')) : ''
      closeInput()
      tab.value = 'conclusion'
      mode.value = 'recommendation'
      dataRevision.value++
      await fitMap()
    }
    return true
  } catch (e) { error.value = planningText((e as Error).message); return false }
}

function applyScale(value: number) {
  if (analysis.value) return evaluateInput({ ...analysis.value.request, dc_converter_cost_scale: value })
}

async function initialize() {
  error.value = ''
  busy.value = '正在读取权威参数…'
  try { spec.value = await api.spec() }
  catch (e) { error.value = planningText((e as Error).message) }
  finally { busy.value = '' }
}
async function loadDemo() {
  if (!spec.value) return
  busy.value = '正在导入横琴演示…'
  error.value = ''
  try {
    const preview = await api.platform(spec.value.platform_demo)
    busy.value = ''
    await importPreview(preview, '横琴集聚 / 弥散演示')
  } catch (e) { error.value = planningText((e as Error).message) }
  finally { busy.value = '' }
}
async function importPreview(preview: Preview, label = '平台 GeoJSON / JSON') {
  await evaluateInput(preview.planning_request, { label, preview })
}
async function importPlan(result: PlanResult) {
  const position = result.registration
  const mapped = position ? makeOverlay(result, { corners: position.corners, transform_mode: position.transform_mode,
    control_points: position.control_points ?? undefined,
    opacity: position.opacity ?? previewOverlay.value?.opacity ?? spec.value!.plan_defaults.opacity,
  }, spec.value!.plan_defaults.anchor) ?? undefined : undefined
  const label = result.coordinate_system ? 'DXF 控规图' : '控规图纸解析'
  if (result.llm) result.warnings = [...result.warnings,
    result.llm.ok ? '视觉模型定类 ' + result.llm.classified + ' 项' : '视觉模型调用失败，已采用离线识图。' + (result.llm.message ?? '')]
  await evaluateInput(result.planning_request, { label, preview: result, overlay: mapped })
}
async function loadManual(request?: PlanningRequest) {
  if (!spec.value) return
  await evaluateInput(snapshot(request ?? spec.value.benchmark), { label: request ? '手工片区' : '三片区基准算例' })
}
function closeExportMenu() {
  if (exportMenu.value) exportMenu.value.open = false
}
function handleDocumentClick(event: MouseEvent) {
  if (exportMenu.value?.open && !exportMenu.value.contains(event.target as Node)) closeExportMenu()
}
function openInput() {
  closeExportMenu()
  error.value = ''
  showInput.value = true
}
function closeInput() {
  showInput.value = false
  docked.value = false
  previewOverlay.value = null
  registration.value = null
  registrationMode.value = 'free-transform'
}
const getViewport = () => mapView.value?.viewport()
async function dockPreview(value: boolean) {
  const previous = getViewport()
  docked.value = value
  await nextTick()
  if (previous) mapView.value?.resizeViewport(previous.widthMetres)
}
async function fitMap() {
  await nextTick()
  mapView.value?.fit()
}
async function fitPreview() {
  await nextTick()
  mapView.value?.fitOverlay()
}
function selectTab(value: typeof tab.value) {
  tab.value = value
  selectedParcel.value = undefined
}
async function selectZone(id: string) {
  zoneId.value = id
  selectedParcel.value = undefined
  await nextTick()
  mapView.value?.focusZone(id)
}
const scrollBehavior = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth'
function revealResults() {
  if (window.matchMedia('(max-width: 900px)').matches) results.value?.scrollIntoView({ block: 'start', behavior: scrollBehavior() })
}
function inspectParcel(row: Allocation) {
  if (row.zoneId) zoneId.value = row.zoneId
  selectedParcel.value = { id: row.parcel.id, zoneId: row.zoneId }
  tab.value = 'conclusion'
  mapView.value?.focusPoint(null, row.parcel.id, row.zoneId)
  revealResults()
}
async function inspectPoint(point: PointDCRecommendation, showDetails: boolean) {
  zoneId.value = point.zone_id
  mode.value = 'recommendation'
  await nextTick()
  mapView.value?.focusPoint(point.center_lonlat, point.parcel_id, point.zone_id)
  if (showDetails || (!point.center_lonlat && !point.geometry)) {
    selectedParcel.value = { id: point.parcel_id, zoneId: point.zone_id }
    tab.value = 'conclusion'
    revealResults()
  } else if (window.matchMedia('(max-width: 900px)').matches) {
    document.getElementById('map-panel')?.scrollIntoView({ block: 'start', behavior: scrollBehavior() })
  }
}
function inspectEvolution(id: string, year: Horizon) {
  horizon.value = year
  void selectZone(id)
}
async function applySettings(settings: Settings, nature: Nature | 'source') {
  if (!analysis.value) return
  const request = analysis.value.request
  const draft = { ...request, ...settings }
  const alreadyMatches = [...(request.grids ?? []), ...(request.zones ?? [])].every(row => (row.planning_nature ?? 'new') === nature)
  if (await evaluateInput(nature === 'source' || (alreadyMatches && nature === 'new') ? draft : withNature(draft, nature))) {
    showSettings.value = false
  }
}
function applyOverride(id: string, kw: number | null, fraction: ParcelInput['custom_dc_penetration']) {
  if (!analysis.value) return
  try { void evaluateInput(overrideParcel(analysis.value.request, id, kw, fraction)) }
  catch (e) { error.value = planningText((e as Error).message) }
}
async function locate(item: SearchItem) {
  showBasemap.value = false
  await nextTick()
  mapView.value?.locate(item)
}
async function exportFile(kind: 'geojson' | 'excel' | 'docx' | 'png') {
  if (exportMenu.value) exportMenu.value.open = false
  error.value = ''
  busy.value = '正在生成成果…'
  try {
    if (kind === 'png' && mapView.value) {
      downloadBlob(await mapView.value.exportPng(), '区域交直流规划专题图.png')
    } else if (kind !== 'png' && analysis.value) {
      const response = await api.export(kind, { ...analysis.value.request, perspective: perspective.value })
      const extension = kind === 'excel' ? 'xlsx' : kind
      downloadBlob(await response.blob(), downloadName(response.headers.get('Content-Disposition'), '规划成果.' + extension))
    }
  } catch (e) { error.value = planningText((e as Error).message) }
  finally { busy.value = '' }
}
onMounted(() => {
  document.addEventListener('click', handleDocumentClick)
  void initialize()
})
onBeforeUnmount(() => document.removeEventListener('click', handleDocumentClick))
</script>

<template>
  <a class="skip-link" href="#workbench">跳到工作区</a>
  <header class="app-header" :class="{ loaded: analysis }">
    <div class="identity">
      <img class="app-mark" src="./mark.svg" width="42" height="43" alt="" />
      <div class="identity-text">
        <h1>区域交直流规划工作台</h1>
        <span class="project-badge" :title="analysis?.result.project_name || sourceLabel">{{ analysis?.result.project_name || '未加载项目' }}</span>
      </div>
    </div>
    <nav class="workflow" aria-label="规划工作流">
      <button class="input-step" :disabled="!spec || !!statusText || showInput" @click="openInput">
        <span class="step-number">1</span>数据输入
      </button>
      <UiIcon class="step-connector" name="right" />
      <div class="view-step">
        <span class="step-label"><span class="step-number">2</span>研判视角</span>
        <div class="segments" aria-label="水平年">
          <button :aria-pressed="horizon === 'near'" @click="horizon = 'near'">近期 2026–30</button>
          <button :aria-pressed="horizon === 'far'" @click="horizon = 'far'">远期 2030–35</button>
        </div>
        <div class="segments" aria-label="评估口径">
          <button :aria-pressed="perspective === social" @click="perspective = social">全社会口径</button>
          <button :aria-pressed="perspective !== social" @click="perspective = utility">电网投资口径
            <small v-if="perspective === 'utility_financial_wan_yr'" class="financial-tag">纯财务</small>
          </button>
        </div>
      </div>
      <UiIcon class="step-connector" name="right" />
      <details ref="exportMenu" class="export-menu" @keydown.esc="exportMenu && (exportMenu.open = false)">
        <summary><span class="step-number">3</span>导出成果<UiIcon name="down" /></summary>
        <div class="menu-items">
          <button :disabled="!analysis || !!statusText" @click="exportFile('geojson')">GeoJSON 地理成果</button>
          <button :disabled="!analysis || !!statusText" @click="exportFile('excel')">Excel 六表台账</button>
          <button :disabled="!analysis || !!statusText" @click="exportFile('docx')">Word 选型计算书</button>
          <button :disabled="!mapView || !!statusText" @click="exportFile('png')">当前地图 PNG</button>
        </div>
      </details>
    </nav>
    <div class="header-actions">
      <button :disabled="!spec" @click="showBasemap = true"><UiIcon name="pin" />底图定位</button>
      <button :disabled="!analysis || !!statusText" :aria-label="hasSettingsChanges ? '参数设置（已有调整）' : '参数设置'"
        @click="error = ''; showSettings = true"><UiIcon name="set" />参数设置<i v-if="hasSettingsChanges" class="settings-dot" aria-hidden="true"></i></button>
    </div>
  </header>
  <main id="workbench" class="workbench" tabindex="-1">
    <div v-if="!showInput && !showSettings && (error || statusText)" class="work-feedback">
      <div v-if="error" class="notice error work-notice" role="alert">
        <span>{{ error }}</span>
        <button v-if="!spec && !statusText" @click="initialize">重试</button>
        <button v-else @click="error = ''">关闭</button>
      </div>
      <div v-if="statusText" class="busy-status" role="status">{{ statusText }}</div>
    </div>
    <div class="workspace-grid">
      <div class="map-pane" :class="{ 'with-registration': docked }">
        <DataInputDialog v-if="spec && showInput" ref="inputDialog" v-model:registration-mode="registrationMode"
          :spec="spec" :initial="manualRequest" :busy="!!statusText" :error="error" :basemap="basemap"
          :get-viewport="getViewport" @registration="registration = $event"
          @close="closeInput" @demo="loadDemo" @benchmark="loadManual()" @manual="loadManual" @platform="importPreview"
          @plan="importPlan" @overlay="previewOverlay = $event" @preview="dockPreview" @fit="fitPreview" />
        <section id="map-panel" class="panel work-area" aria-label="空间研判">
          <MapWorkspace v-if="spec" ref="mapView" :period="period" :perspective="perspective" :mode="mode" :basemap="basemap"
            :registration-mode="registrationMode" v-model:show-registered-overlay="showRegisteredOverlay"
            v-model:registered-opacity="registeredOpacity" :has-registered-overlay="!!registeredOverlay" :registration="registration"
            :anchor="spec.plan_defaults.anchor" :zone-id="zoneId" :project="String(dataRevision)"
            :overlay="overlay" :previewing="docked" :gray-fraction="spec.decision_defaults.gray_zone_fraction"
            @registration-change="inputDialog?.applyRegistration($event)"
            @control-pick="inputDialog?.pickControl($event)" @control-drag="(index, key, value) => inputDialog?.dragControl(index, key, value)"
            @stop-picking="inputDialog?.stopPicking()"
            @parcel="inspectParcel" @point="inspectPoint($event, true)" @zone="selectZone" @economy="selectTab('economy'); revealResults()">
            <nav class="workspace-tabs" aria-label="地图图层">
              <button v-for="item in mapTabs" :key="item.key" :aria-pressed="mode === item.key" @click="mode = item.key">
                <UiIcon :name="item.icon" />{{ item.label }}
              </button>
            </nav>
          </MapWorkspace>
        </section>
      </div>
      <section ref="results" class="panel results-pane" aria-label="结论工作区">
        <nav class="workspace-tabs result-tabs" aria-label="结果视图">
          <button v-for="item in resultTabs" :key="item.key" :aria-pressed="tab === item.key" @click="selectTab(item.key)"><UiIcon :name="item.icon" />{{ item.label }}</button>
        </nav>
        <div ref="resultsScroll" class="results-scroll">
          <div v-if="analysis && period && spec" class="results-content">
            <template v-if="tab === 'conclusion'">
              <Inspector v-if="selected" :selected="selected" :input="original" :point="selectedPoint" :perspective="perspective"
                :pending="pending" @close-parcel="selectedParcel = undefined" @override="applyOverride" />
              <ConclusionPanel v-else :result="analysis.result" :period="period" :perspective="perspective" :zone-id="zoneId"
                :threshold="spec.decision_defaults.experience_threshold" :name="name" :import-info="importInfo"
                @zone="selectZone" @point="inspectPoint" @perspective="perspective = $event" @evolution="inspectEvolution" />
            </template>
            <AnalysisPanel v-else-if="tab === 'economy'" :period="period" :perspective="perspective" :zone-id="zoneId"
              :name="name" :scale="scale" :default-scale="defaultScale" :pending="pending" :ranking="ranking" :selected="rankedSelection"
              @perspective="perspective = $event" @plan="selectedPlanId = $event" @scale-change="applyScale">
              <SensitivityCharts :data="sensitive" :name="name" :loading="sensitivityLoading" :error="sensitivityError"
                :current-scale="scale" :gray-fraction="spec.decision_defaults.gray_zone_fraction"
                @slice="(axis, value) => slice = { axis, value }" @retry="refresh++" />
            </AnalysisPanel>
            <CalculationPanel v-else :period="period" :perspective="perspective" :zone-id="zoneId"
              :name="name" :plan="rankedSelection?.plan" @zone="selectZone" />
          </div>
          <p v-else-if="statusText" class="placeholder">{{ statusText }}</p>
          <div v-else class="empty-workspace" role="region" aria-label="尚未导入研判数据">
            <img src="./grid-city.svg" width="220" height="174" alt="" />
            <h2>导入数据，开始规划研判</h2>
            <p>导入后自动计算近、远期方案，并对比经济性。</p>
            <button class="primary" :disabled="!spec" @click="openInput"><UiIcon name="upload" />打开数据输入</button>
            <p>想先熟悉流程？可在数据输入中加载横琴演示。</p>
            <dl class="input-guide">
              <dt><UiIcon name="db" />平台数据</dt><dd>上传或粘贴 GeoJSON / JSON</dd>
              <dt><UiIcon name="file" />上传控规图</dt><dd>PDF、JPG、PNG 或 DXF</dd>
              <dt><UiIcon name="table" />手工片区表</dt><dd>录入片区参数和跨区联络</dd>
            </dl>
          </div>
        </div>
        <footer class="results-context"><UiIcon name="clock" />{{ horizon === 'near' ? '近期 2026–2030' : '远期 2030–2035' }}<span>{{ perspectiveLabels[perspective] }}</span></footer>
      </section>
    </div>
    <SettingsDrawer v-if="showSettings && spec && analysis" :spec="spec" :request="analysis.request"
      :pending="pending" :error="error" @close="showSettings = false; error = ''" @apply="applySettings" />
    <BasemapDialog v-if="showBasemap" :config="basemap" :extent="mapView?.searchExtent()"
      @apply="basemap = $event; showBasemap = false" @close="showBasemap = false" @locate="locate" />
  </main>
</template>
