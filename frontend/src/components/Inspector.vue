<script setup lang="ts">
import { ref, watch } from 'vue'
import { horizons, loadItemLabels, loadSources, num, pct, periodLabels, perspectiveLabels, perspectives, pointInvestmentAdvice, signedPct } from '../presentation'
import type { Allocation } from '../spatial'
import type { Horizon, ParcelInput, Perspective, PointDCRecommendation } from '../types'

const props = defineProps<{
  selected: Allocation; input?: ParcelInput; point?: PointDCRecommendation; pending: boolean; perspective: Perspective
}>()
const emit = defineEmits<{ closeParcel: []; override: [string, number | null, ParcelInput['custom_dc_penetration']] }>()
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
  <section class="parcel-inspector stack" aria-label="地块白盒详情">
    <button class="back-button" @click="emit('closeParcel')">← 返回研判结论</button>
    <div class="inspect-title"><h2>{{ selected.parcel.name || selected.parcel.code }}</h2><span class="tag">{{ selected.parcel.code }}</span></div>
    <p class="muted">{{ selected.parcel.id }} · {{ loadSources[selected.parcel.load_source] || '其他来源' }}<span v-if="selected.parcel.allocation_fraction < 1"> · 本片 {{ pct(selected.parcel.allocation_fraction) }}</span></p>
    <dl class="compact-stats">
      <div><dt>面积</dt><dd>{{ num(selected.parcel.area_m2, 0) }} m²</dd></div>
      <div><dt>实际 / 模型直流占比</dt><dd>{{ selected.parcel.dc_penetration == null ? 'N/A' : pct(selected.parcel.dc_penetration) }} / {{ pct(selected.parcel.model_penetration) }}</dd></div>
      <div><dt>总负荷</dt><dd>{{ num(selected.parcel.total_load_mw, 3) }} MW</dd></div>
      <div><dt>直流负荷</dt><dd>{{ num(selected.parcel.dc_load_mw, 3) }} MW</dd></div>
    </dl>
    <p v-if="selected.parcel.low_load_base_warning" class="notice">低负荷基数用地，未纳入点状直供和直流分供核心区评估。</p>
    <section v-if="point" class="point-economics stack" aria-label="点状直流直供三口径年费">
      <h3>点状直流直供三口径年费</h3>
      <p class="muted">交流配变 {{ num(point.ac_equipment.installed_capacity_mva, 3) }} MVA · 10kV/±375V 整流装机 {{ num(point.point_dc_equipment.installed_capacity_mva, 3) }} MVA</p>
      <div v-for="key in perspectives" :key="key" class="point-cost-card" :class="{ 'is-current': key === perspective }">
        <div class="card-line"><strong>{{ perspectiveLabels[key] }}</strong><span>{{ point.costs_by_perspective[key].recommended ? '推荐直供' : '保留交流台区' }}</span></div>
        <dl class="compact-stats">
          <div><dt>交流台区年费</dt><dd>{{ num(point.costs_by_perspective[key].ac_cost_wan_yr, 3) }} 万元/年</dd></div>
          <div><dt>直流直供年费</dt><dd>{{ num(point.costs_by_perspective[key].point_dc_cost_wan_yr, 3) }} 万元/年</dd></div>
          <div><dt>预计年省</dt><dd>{{ num(point.costs_by_perspective[key].saving_wan_yr, 3) }} 万元/年 · {{ signedPct(point.costs_by_perspective[key].saving_pct) }}</dd></div>
          <div><dt>平价换流系数</dt><dd>{{ num(point.costs_by_perspective[key].breakeven_dc_cost_scale, 3) }}</dd></div>
        </dl>
      </div>
      <p class="point-tip">{{ pointInvestmentAdvice(point) }}</p>
    </section>
    <p v-if="selected.parcel.cooling_removed_mw || selected.parcel.cooling_received_mw || selected.parcel.cooling_unassigned_mw" class="notice">
      集中供冷转出 {{ num(selected.parcel.cooling_removed_mw, 3) }} MW · 接收 {{ num(selected.parcel.cooling_received_mw, 3) }} MW · 未转出 {{ num(selected.parcel.cooling_unassigned_mw, 3) }} MW
    </p>
    <div v-for="(part, index) in selected.parcel.parts" :key="index">
      <h3>{{ part.code }} <small>有效负荷份额 {{ pct(part.effective_share) }} · 负荷因子 {{ pct(part.load_factor) }}</small></h3>
      <table class="mini-table">
        <thead><tr><th>分项</th><th>权重</th><th>直供比例</th><th>模型贡献</th></tr></thead>
        <tbody><tr v-for="(weight, item) in part.weights" :key="item">
          <td>{{ loadItemLabels[item] || item }}</td><td>{{ pct(weight) }}</td><td>{{ pct(part.alpha[item]) }}</td><td>{{ pct(weight * part.alpha[item], 2) }}</td>
        </tr></tbody>
      </table>
    </div>
    <p v-if="!selected.parcel.parts.length" class="muted">此地块暂无五分项结果。</p>
      <form v-if="input" class="override-form stack" @submit.prevent="override">
        <h3>单地块覆写</h3>
        <div class="form-grid">
          <label>地块总负荷 kW<input v-model.number="kw" type="number" min="0" step="any" placeholder="沿用数据源" /></label>
          <label v-for="horizon in horizons" :key="horizon">{{ periodLabels[horizon].split(' ')[0] }}直流占比 (%)<input
            v-model.number="fractions[horizon]" type="number" min="0" max="100" step="any" placeholder="模型值（%）" /></label>
        </div>
        <button class="primary" :disabled="pending">应用覆写并重算</button>
      </form>
  </section>
</template>
