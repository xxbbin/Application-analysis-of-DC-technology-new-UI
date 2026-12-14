<script setup lang="ts">
import { computed } from 'vue'
import { ledgerRows, num, parityReduction, pct, perspectiveLabels, perspectives, planModeLabel, planTitle, recommendedPlan } from '../presentation'
import type { NetworkPlan, Period, Perspective } from '../types'

const props = defineProps<{
  period: Period; perspective: Perspective; name: (id: string | null) => string; zoneId: string; scale: number
  ranking: { id: string; plan: NetworkPlan }[]; selected?: { id: string; plan: NetworkPlan }
}>()
const emit = defineEmits<{ perspective: [Perspective]; plan: [string] }>()
const cards = computed(() => perspectives.map(key => ({ key, plan: recommendedPlan(props.period, key) })))
const ledger = computed(() => props.selected ? ledgerRows(props.selected.plan.costs, props.perspective) : [])
const parity = computed(() => parityReduction(props.scale, props.period.zones[props.zoneId]?.breakeven_dc_cost_scale[props.perspective]))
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
    <p class="parity-note">{{ period.zones[zoneId]?.zone.zone_name || '当前片区' }} · 平价所需换流造价降幅 <strong>{{ pct(parity) }}</strong></p>
    <div class="analysis-grid">
      <div><h3>全域实施方案排名 <small>万元/年</small></h3>
        <table v-if="ranking.length" class="mini-table">
          <thead><tr><th>方案</th><th>总年费用</th><th>较最低</th></tr></thead>
          <tbody><tr v-for="row in ranking" :key="row.id" :class="{ 'selected-row': selected?.id === row.id }">
            <td><button class="table-button" :aria-pressed="selected?.id === row.id" @click="emit('plan', row.id)">{{ planTitle(row.plan, name) }}</button></td>
            <td>{{ num(row.plan.costs[perspective]) }}</td>
            <td>+{{ num(row.plan.costs[perspective] - ranking[0].plan.costs[perspective]) }}</td>
          </tr></tbody>
        </table>
        <p v-else class="notice">当前数据下没有可行的全域方案。</p>
      </div>
      <div><h3>六维年费用拆解</h3>
        <table v-if="selected" class="mini-table">
          <thead><tr><th>费用分项</th><th>万元/年</th></tr></thead>
          <tbody><tr v-for="([label, value], index) in ledger" :key="label" :class="{ 'cost-detail': index === 6 || index === 7, 'total-row': index === 8 }">
            <td>{{ label }}</td><td>{{ num(value) }}</td>
          </tr></tbody>
        </table>
      </div>
    </div>
    <slot />
  </section>
</template>
