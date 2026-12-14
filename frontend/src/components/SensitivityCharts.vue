<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { densityCurve, phaseCaption, phaseCells, phaseValueLabel, phaseYCoordinate, plot, systemColors } from '../charts'
import { num } from '../presentation'
import type { PhaseYAxis, Sensitivity } from '../types'

const props = defineProps<{
  data?: Sensitivity; loading: boolean; error: string; grayFraction: number; name: (id: string | null) => string
  currentScale?: number
}>()
const emit = defineEmits<{ slice: [PhaseYAxis, number]; retry: [] }>()
const hovered = ref('')
const expanded = ref(false)
const dialog = ref<HTMLDialogElement>()
function enlarge() {
  expanded.value = true
  dialog.value?.showModal()
}
function shrink() {
  expanded.value = false
  dialog.value?.close()
}
const hidden = ref<string[]>([])
const cells = computed(() => props.data ? phaseCells(props.data.phase_2d, props.grayFraction) : [])
const curve = computed(() => densityCurve(props.data?.curve_1d.points ?? []))
const axis = computed(() => props.data?.phase_2d.y_axis ?? 'dc_penetration')
const isCostAxis = computed(() => axis.value === 'dc_converter_cost_scale')
const currentScaleY = computed(() => isCostAxis.value && props.data && props.currentScale != null
  ? phaseYCoordinate(props.data.phase_2d, props.currentScale) : null)
const scaleTagY = computed(() => Math.min(plot.bottom - 18, Math.max(plot.top + 2, (currentScaleY.value ?? 0) - 20)))
const axisTitle = computed(() => isCostAxis.value ? '换流造价系数' : '直流渗透率')
const sliceValue = computed(() => isCostAxis.value ? props.data?.curve_1d.dc_converter_cost_scale : props.data?.curve_1d.dc_penetration)
const phaseHint = ref('')
watch(() => props.data, () => { hovered.value = ''; phaseHint.value = '' })

function highlight(cell: (typeof cells.value)[number]) {
  phaseHint.value = phaseCaption(cell, props.name(cell.sequence))
}
function toggle(sequence: string) {
  hidden.value = hidden.value.includes(sequence) ? hidden.value.filter(id => id !== sequence) : [...hidden.value, sequence]
}
</script>

<template>
  <dialog ref="dialog" class="dialog chart-dialog" aria-label="放大灵敏度图" @cancel.prevent="shrink" />
  <Teleport :to="dialog ?? 'body'" :disabled="!expanded">
  <section class="panel chart-panel" aria-label="灵敏度分析" :aria-busy="loading">
    <header class="panel-heading">
      <div><h2>临界相图与负荷密度曲线</h2><p>以当前片区为基准，对比纯交流与全直流序列。</p></div>
      <button v-if="expanded" @click="shrink">关闭放大视图</button>
      <button v-else :disabled="!data" @click="enlarge">放大查看</button>
      <span v-if="loading" class="muted" role="status">计算中…</span>
    </header>
    <div v-if="error" class="notice error">{{ error }} <button @click="emit('retry')">重试</button></div>
    <div v-if="data" class="chart-grid">
      <div>
        <h3>二维临界相图</h3>
        <p v-if="isCostAxis" class="muted">电网侧口径不含用户末端接口费，纵轴自动切换为换流设备造价系数以展示电网侧平价边界。</p>
        <div class="legend">
          <span><i :style="{ background: systemColors.AC }"></i>交流最优</span>
          <span><i :style="{ background: systemColors.DC }"></i>直流最优</span>
          <span><i class="hatch"></i>±{{ num(grayFraction * 100) }}% 临界</span>
        </div>
        <svg viewBox="0 0 580 275" role="group" :aria-label="'以密度和' + axisTitle + '为坐标的临界相图'">
          <defs>
            <pattern id="phase-hatch" width="7" height="7" patternUnits="userSpaceOnUse">
              <path d="M-2 2 L2 -2 M0 7 L7 0 M5 9 L9 5" stroke="#243b50" stroke-opacity=".65" />
            </pattern>
          </defs>
          <g v-for="cell in cells" :key="cell.id" class="chart-target" tabindex="0" role="button"
            :aria-label="phaseCaption(cell, name(cell.sequence))" @focus="highlight(cell)" @mouseenter="highlight(cell)"
            @click="emit('slice', cell.axis, cell.value)" @keydown.enter.prevent="emit('slice', cell.axis, cell.value)"
            @keydown.space.prevent="emit('slice', cell.axis, cell.value)">
            <rect :x="cell.x" :y="cell.y" :width="cell.width" :height="cell.height" :fill="cell.color"
              :stroke="cell.value === sliceValue ? '#183b57' : '#fff'" />
            <rect v-if="cell.gray" :x="cell.x" :y="cell.y" :width="cell.width" :height="cell.height" fill="url(#phase-hatch)" />
            <title>{{ phaseCaption(cell, name(cell.sequence)) }}</title>
          </g>
          <g v-if="currentScaleY != null && currentScale != null" class="phase-scale-marker" pointer-events="none">
            <line :x1="plot.left" :x2="plot.right" :y1="currentScaleY" :y2="currentScaleY" stroke="#20364c" stroke-dasharray="5 4" />
            <rect :x="plot.right - 80" :y="scaleTagY" width="76" height="16" rx="7" fill="#fff" fill-opacity=".94" />
            <text :x="plot.right - 42" :y="scaleTagY + 12" text-anchor="middle">当前 {{ currentScale.toFixed(2) }}×</text>
          </g>
          <text v-for="cell in cells.filter(cell => cell.id.startsWith('0:'))" :key="'x' + cell.id"
            :x="cell.x + cell.width / 2" y="239" text-anchor="middle">{{ num(cell.density) }}</text>
          <text v-for="cell in cells.filter(cell => cell.id.endsWith(':0'))" :key="'y' + cell.id"
            x="53" :y="cell.y + cell.height / 2 + 4" text-anchor="end">{{ phaseValueLabel(cell.axis, cell.value) }}</text>
          <text x="310" y="263" text-anchor="middle">负荷密度（MW/km²）</text>
          <text x="13" y="118" transform="rotate(-90 13 118)" text-anchor="middle">{{ axisTitle }}</text>
        </svg>
        <div class="chart-caption" aria-live="polite">{{ phaseHint || '点击相图色块，可按该' + axisTitle + '刷新负荷密度曲线。' }}</div>
      </div>
      <div>
        <h3>一维负荷密度曲线
          <small v-if="sliceValue != null">{{ isCostAxis ? axisTitle : '直流占比' }} {{ phaseValueLabel(axis, sliceValue, 1) }}</small>
        </h3>
        <div class="legend curve-legend">
          <button v-for="line in curve.lines" :key="line.sequence" :title="name(line.sequence)"
            :aria-pressed="!hidden.includes(line.sequence)" @click="toggle(line.sequence)">
            <i :style="{ background: line.color }"></i>{{ name(line.sequence) }}
          </button>
        </div>
        <svg viewBox="0 0 580 275" role="group" aria-label="候选序列单位面积年费用曲线">
          <g v-for="tick in curve.ticks" :key="tick.value">
            <line :x1="plot.left" :x2="plot.right" :y1="tick.y" :y2="tick.y" stroke="#dce5ee" />
            <text x="55" :y="tick.y + 4" text-anchor="end">{{ num(tick.value, 0) }}</text>
          </g>
          <g v-for="line in curve.lines.filter(item => !hidden.includes(item.sequence))" :key="line.sequence">
            <path :d="line.path" fill="none" :stroke="line.color" stroke-width="2" />
            <circle v-for="vertex in line.vertices" :key="vertex.x" class="chart-target" tabindex="0"
              :cx="vertex.x" :cy="vertex.y" :r="vertex.point.best_sequence_id === line.sequence ? 4 : 2.8" :fill="line.color"
              :aria-label="name(line.sequence) + ' · ' + num(vertex.value)"
              @focus="hovered = name(line.sequence) + ' · ' + num(vertex.point.load_density_mw_km2) + ' MW/km² · ' + num(vertex.value) + ' 万元/(km²·年)'"
              @mouseenter="hovered = name(line.sequence) + ' · ' + num(vertex.point.load_density_mw_km2) + ' MW/km² · ' + num(vertex.value) + ' 万元/(km²·年)'">
              <title>{{ name(line.sequence) }} · {{ num(vertex.value) }} 万元/(km²·年)</title>
            </circle>
          </g>
          <text v-for="row in curve.points" :key="row.x" :x="row.x" y="239" text-anchor="middle">{{ num(row.point.load_density_mw_km2) }}</text>
          <text x="310" y="263" text-anchor="middle">负荷密度（MW/km²）</text>
          <text x="13" y="118" transform="rotate(-90 13 118)" text-anchor="middle">年费用（万元/km²）</text>
        </svg>
        <div class="chart-caption" aria-live="polite">{{ hovered || '指向曲线节点查看费用。点击图例可隐藏或恢复序列。' }}</div>
      </div>
    </div>
    <div v-else-if="!error" class="placeholder">{{ loading ? '正在生成相图与曲线…' : '完成一次研判后查看灵敏度。' }}</div>
  </section>
  </Teleport>
</template>
