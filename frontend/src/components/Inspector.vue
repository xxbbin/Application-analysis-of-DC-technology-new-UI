<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { horizons, loadSources, num, parityReduction, pct, periodLabels, signedPct, thresholdHint, tierColor, tierText } from '../presentation'
import type { Allocation } from '../spatial'
import type { Horizon, ParcelInput, Period, Perspective } from '../types'
import HybridCard from './HybridCard.vue'

const props = defineProps<{
  period?: Period; perspective: Perspective; zoneId: string; selected?: Allocation; input?: ParcelInput
  threshold: number; scale: number; pending: boolean; name: (id: string | null) => string
}>()
const emit = defineEmits<{
  zone: [string]; closeParcel: []; override: [string, number | null, ParcelInput['custom_dc_penetration']]; hybrid: []
}>()
const active = computed(() => props.period?.zones[props.zoneId])
const decision = computed(() => active.value?.decisions[props.perspective])
const split = computed(() => active.value?.candidates_by_perspective[props.perspective].HYBRID_AC_DC?.hybrid_split)
const conflict = computed(() => thresholdHint(decision.value, props.threshold))
const kw = ref<number | null>(null)
const fractions = ref<Record<Horizon, number | null>>({ near: null, far: null })
watch(() => props.input, value => {
  kw.value = value?.custom_total_load_kw ?? null
  const existing = value?.custom_dc_penetration
  for (const horizon of horizons) {
    const fraction = typeof existing === 'number' ? existing : existing?.[horizon]
    fractions.value[horizon] = fraction == null ? null : Number((fraction * 100).toFixed(10))
  }
}, { immediate: true })
function override() {
  if (!props.input) return
  const values = Object.fromEntries(horizons.flatMap(period => {
    const value = fractions.value[period]
    return typeof value === 'number' && Number.isFinite(value) ? [[period, value / 100]] : []
  }))
  emit('override', props.input.id, typeof kw.value === 'number' ? kw.value : null, Object.keys(values).length ? values : null)
}
</script>

<template>
  <aside class="panel inspector" aria-label="片区与地块审计">
    <header class="panel-heading">
      <div><h2>{{ selected ? '地块白盒审计' : '片区研判' }}</h2><p>{{ selected ? '五分项负荷构成与模型覆写' : '当前水平年与经济口径' }}</p></div>
      <button v-if="selected" @click="emit('closeParcel')">返回片区</button>
    </header>
    <div v-if="selected" class="panel-content stack">
      <div class="inspect-title"><strong>{{ selected.parcel.name || selected.parcel.code }}</strong><span class="tag">{{ selected.parcel.code }}</span></div>
      <p class="muted">{{ selected.parcel.id }} · {{ loadSources[selected.parcel.load_source] || selected.parcel.load_source }}<span v-if="selected.parcel.allocation_fraction < 1"> · 本片 {{ pct(selected.parcel.allocation_fraction) }}</span></p>
      <dl class="compact-stats">
        <div><dt>面积</dt><dd>{{ num(selected.parcel.area_m2, 0) }} m²</dd></div>
        <div><dt>实际 λ / 模型 λ</dt><dd>{{ selected.parcel.dc_penetration == null ? 'N/A' : pct(selected.parcel.dc_penetration) }} / {{ pct(selected.parcel.model_penetration) }}</dd></div>
        <div><dt>总负荷</dt><dd>{{ num(selected.parcel.total_load_mw, 3) }} MW</dd></div>
        <div><dt>直流负荷</dt><dd>{{ num(selected.parcel.dc_load_mw, 3) }} MW</dd></div>
      </dl>
      <p v-if="selected.parcel.low_load_base_warning" class="notice">低负荷基数用地，排除出中压直流极核。</p>
      <p v-if="selected.parcel.cooling_removed_mw || selected.parcel.cooling_received_mw || selected.parcel.cooling_unassigned_mw" class="notice">
        供冷转出 {{ num(selected.parcel.cooling_removed_mw, 3) }} MW · 接收 {{ num(selected.parcel.cooling_received_mw, 3) }} MW · 未转出 {{ num(selected.parcel.cooling_unassigned_mw, 3) }} MW
      </p>
      <div v-for="(part, index) in selected.parcel.parts" :key="index">
        <h3>{{ part.code }} <small>有效负荷份额 {{ pct(part.effective_share) }} · 负荷因子 {{ pct(part.load_factor) }}</small></h3>
        <table class="mini-table">
          <thead><tr><th>分项</th><th>权重</th><th>直供比例</th><th>模型贡献</th></tr></thead>
          <tbody><tr v-for="(weight, item) in part.weights" :key="item">
            <td>{{ item }}</td><td>{{ pct(weight) }}</td><td>{{ pct(part.alpha[item]) }}</td><td>{{ pct(weight * part.alpha[item], 2) }}</td>
          </tr></tbody>
        </table>
      </div>
      <p v-if="!selected.parcel.parts.length" class="muted">此地块暂无五分项结果（{{ selected.parcel.status }}）。</p>
      <form v-if="input" class="override-form stack" @submit.prevent="override">
        <h3>单地块覆写</h3>
        <div class="form-grid">
          <label>地块总负荷 kW<input v-model.number="kw" type="number" min="0" step="any" placeholder="沿用数据源" /></label>
          <label v-for="horizon in horizons" :key="horizon">{{ periodLabels[horizon].split(' ')[0] }} λ<input
            v-model.number="fractions[horizon]" type="number" min="0" max="100" step="any" placeholder="模型值（%）" /></label>
        </div>
        <button class="primary" :disabled="pending">应用覆写并重算</button>
      </form>
    </div>
    <div v-else-if="active" class="panel-content stack">
      <label class="sr-only" for="selected-zone">选择片区</label>
      <select id="selected-zone" :value="zoneId" @change="emit('zone', ($event.target as HTMLSelectElement).value)">
        <option v-for="(zone, id) in period?.zones" :key="id" :value="id">{{ zone.zone.zone_name || id }}</option>
      </select>
      <div class="decision-line">
        <strong class="tier-pill" :style="{ '--tier': tierColor(decision) }">{{ tierText(decision) }}</strong>
        <span v-if="decision?.is_gray_zone" class="gray-chip"><i class="hatch"></i>临界灰区</span>
      </div>
      <p class="selected-sequence">{{ name(decision?.best_sequence_id ?? null) }}</p>
      <dl class="compact-stats">
        <div><dt>片区峰荷</dt><dd>{{ num(active.zone.peak_load_mw) }} MW</dd></div>
        <div><dt>直流渗透率</dt><dd>{{ pct(active.zone.dc_penetration) }}</dd></div>
        <div><dt>负荷密度</dt><dd>{{ num(active.zone.peak_load_mw / active.zone.area_km2) }} MW/km²</dd></div>
        <div><dt>含直流费用优势</dt><dd>{{ signedPct(decision?.dc_advantage_pct) }}</dd></div>
        <div><dt>平价所需换流造价降幅</dt><dd>{{ pct(parityReduction(scale, active.breakeven_dc_cost_scale[perspective])) }}</dd></div>
      </dl>
      <p v-if="conflict" class="notice">{{ conflict }}</p>
      <p v-else-if="decision?.reasons.length" class="notice">{{ decision.reasons.map(reason => reason.message).join(' ') }}</p>
      <HybridCard v-if="split" :split="split" />
      <div v-else class="empty-hybrid"><h3>M1 混联空间拆解</h3>
        <p>{{ active.candidates_by_perspective[perspective].HYBRID_AC_DC?.failed_reasons.join(' ') || '此片区当前没有可行的 M1 候选解。' }}</p></div>
      <button v-if="split" @click="emit('hybrid')">查看极核与真实干线</button>
    </div>
    <div v-else class="placeholder">导入地块或录入片区后查看研判。</div>
  </aside>
</template>
