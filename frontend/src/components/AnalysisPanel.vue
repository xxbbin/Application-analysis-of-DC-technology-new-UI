<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ledgerRows, num, parityReduction, pct, perspectiveLabels, perspectives, planModeLabel, planTitle, recommendedPlan } from '../presentation'
import type { NetworkPlan, Period, Perspective } from '../types'

const props = defineProps<{
  period: Period; perspective: Perspective; name: (id: string | null) => string; zoneId: string; scale: number
  defaultScale: number; pending: boolean
  ranking: { id: string; plan: NetworkPlan }[]; selected?: { id: string; plan: NetworkPlan }
}>()
const emit = defineEmits<{ perspective: [Perspective]; plan: [string]; scaleChange: [number] }>()
const cards = computed(() => perspectives.map(key => ({ key, plan: recommendedPlan(props.period, key) })))
const ledger = computed(() => props.selected ? ledgerRows(props.selected.plan.costs, props.perspective, props.selected.plan) : [])
const maxScale = computed(() => Math.max(1.5, props.defaultScale, props.scale))
const draftScale = ref(props.scale)
const zone = computed(() => props.period.zones[props.zoneId])
const parity = computed(() => parityReduction(draftScale.value, zone.value?.breakeven_dc_cost_scale[props.perspective]))
watch(() => props.scale, value => { draftScale.value = value })
watch(() => props.pending, value => { if (!value) draftScale.value = props.scale })

function commitScale(value: number) {
  draftScale.value = value
  if (!props.pending && Math.abs(value - props.scale) >= 1e-6) emit('scaleChange', value)
}
</script>

<template>
  <section class="ledger-panel stack">
    <div class="ledger-cards">
      <button v-for="{ key, plan } in cards" :key="key" class="ledger-card" :aria-pressed="key === perspective" @click="emit('perspective', key)">
        <span>{{ perspectiveLabels[key] }}</span>
        <strong class="ledger-amount">{{ num(plan?.costs[key]) }} <small>万元/年</small></strong>
        <small>{{ planModeLabel(plan) }}</small>
      </button>
    </div>
    <div class="scale-toolbar" :aria-busy="pending">
      <label for="economy-scale">换流造价系数 <strong>{{ draftScale.toFixed(2) }}×</strong></label>
      <input id="economy-scale" type="range" :min="0.2" :max="maxScale" step="0.05"
        :value="draftScale" :aria-valuetext="draftScale.toFixed(2) + '倍'" :disabled="pending"
        @input="draftScale = ($event.target as HTMLInputElement).valueAsNumber" @change="commitScale(draftScale)" />
      <button type="button" :disabled="pending || Math.abs(draftScale - defaultScale) < 1e-6" @click="commitScale(defaultScale)">重置</button>
      <div class="scale-limits" aria-hidden="true"><span>0.20×</span><span>{{ maxScale.toFixed(2) }}×</span></div>
      <span class="scale-parity">{{ zone?.zone.zone_name || '当前片区' }} · 平价所需降幅 <strong>{{ pct(parity) }}</strong></span>
    </div>
    <div class="analysis-grid">
      <div><h3>全域实施方案排名</h3>
        <table v-if="ranking.length" class="mini-table">
          <thead><tr><th>方案</th><th>静态初投资 (万元)</th><th>总年费用 (万元/年)</th><th>较最低</th></tr></thead>
          <tbody><tr v-for="row in ranking" :key="row.id" :class="{ 'selected-row': selected?.id === row.id }">
            <td><button class="table-button" :aria-pressed="selected?.id === row.id" @click="emit('plan', row.id)">{{ planTitle(row.plan, name) }}</button></td>
            <td>{{ num(row.plan.static_total_investment_wan) }}</td>
            <td>{{ num(row.plan.costs[perspective]) }}</td>
            <td>+{{ num(row.plan.costs[perspective] - ranking[0].plan.costs[perspective]) }}</td>
          </tr></tbody>
        </table>
        <p v-else class="notice">当前数据下没有可行的全域方案。</p>
      </div>
      <div><h3>六维年费用与静态初投资</h3>
        <table v-if="selected" class="mini-table">
          <thead><tr><th>费用分项</th><th>静态初投资 (万元)</th><th>年费用 (万元/年)</th></tr></thead>
          <tbody><tr v-for="([label, investment, annual], index) in ledger" :key="label" :class="{ 'cost-detail': investment === undefined, 'total-row': index === ledger.length - 1 }">
            <td>{{ label }}</td><td>{{ investment === undefined ? '' : num(investment) }}</td><td>{{ num(annual) }}</td>
          </tr></tbody>
        </table>
      </div>
    </div>
    <slot />
  </section>
</template>
