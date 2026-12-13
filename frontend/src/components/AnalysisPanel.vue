<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ledgerRows, num, parityReduction, pct, perspectiveLabels, perspectives, planRanking, planTitle, recommendedPlan } from '../presentation'
import type { Period, Perspective } from '../types'
import AuditTables from './AuditTables.vue'
import HybridCard from './HybridCard.vue'

const props = defineProps<{
  period: Period; perspective: Perspective; name: (id: string | null) => string; zoneId: string; scale: number
}>()
const emit = defineEmits<{ perspective: [Perspective]; zone: [string] }>()
const ranking = computed(() => planRanking(props.period, props.perspective))
const selection = ref('')
const selected = computed(() => ranking.value.find(row => row.id === selection.value) ?? ranking.value[0])
const ledger = computed(() => selected.value ? ledgerRows(selected.value.plan.costs, props.perspective) : [])
const auditZone = ref('')
const candidatePick = ref('')
const zone = computed(() => props.period.zones[auditZone.value])
const candidates = computed(() => zone.value?.candidates_by_perspective[props.perspective] ?? {})
const candidate = computed(() => candidates.value[candidatePick.value])
const parity = (perspective: Perspective) => parityReduction(props.scale, props.period.zones[props.zoneId]?.breakeven_dc_cost_scale[perspective])
watch(() => [props.period, props.perspective], () => { selection.value = '' })
watch(() => [props.zoneId, props.period], () => {
  auditZone.value = props.period.zones[props.zoneId] ? props.zoneId : Object.keys(props.period.zones)[0] ?? ''
}, { immediate: true })
watch(() => [selected.value, auditZone.value, props.perspective], () => {
  candidatePick.value = selected.value?.plan.zone_sequence_map[auditZone.value] ||
    zone.value?.decisions[props.perspective].best_sequence_id || Object.keys(candidates.value)[0] || ''
}, { immediate: true })
</script>

<template>
  <section class="panel ledger-panel">
    <header class="panel-heading"><div><h2>方案经济比选</h2><p>对照全域统一与分区差异化，单位为万元/年。</p></div></header>
    <div class="ledger-cards">
      <button v-for="key in perspectives" :key="key" class="ledger-card" :aria-pressed="key === perspective" @click="emit('perspective', key)">
        <span>{{ perspectiveLabels[key] }}</span>
        <strong>{{ num(recommendedPlan(period, key)?.costs[key]) }}</strong>
        <small>{{ period.recommended_mode[key] === 'unified' ? '全域统一' : period.recommended_mode[key] === 'partitioned' ? '分区差异化' : '无可行方案' }}</small>
        <small>{{ period.zones[zoneId]?.zone.zone_name || '当前片区' }}平价所需换流造价降幅 {{ pct(parity(key)) }}</small>
      </button>
    </div>
    <div class="analysis-grid panel-content">
      <div><h3>实施方案排名</h3>
        <table v-if="ranking.length" class="mini-table">
          <thead><tr><th>方案</th><th>总年费用</th><th>较最低</th></tr></thead>
          <tbody><tr v-for="row in ranking" :key="row.id" :class="{ 'selected-row': selected?.id === row.id }">
            <td><button class="table-button" :aria-pressed="selected?.id === row.id" @click="selection = row.id">{{ planTitle(row.plan, name) }}</button></td>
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
    <div class="panel-content audit-section stack">
      <h3>片区分层配置与白盒追踪</h3>
      <div class="inline-form">
        <label>片区<select v-model="auditZone" @change="emit('zone', auditZone)">
          <option v-for="(zoneResult, id) in period.zones" :key="id" :value="id">{{ zoneResult.zone.zone_name || id }}</option>
        </select></label>
        <label>审计候选序列<select v-model="candidatePick">
          <option v-for="item in candidates" :key="item.sequence_id" :value="item.sequence_id">{{ name(item.sequence_id) }}{{ item.feasible ? '' : ' · 不可行' }}</option>
        </select></label>
      </div>
      <div v-if="selected" class="assignment-list">
        <span v-for="(id, zoneKey) in selected.plan.zone_sequence_map" :key="zoneKey">{{ period.zones[zoneKey].zone.zone_name || zoneKey }} · {{ name(id) }}</span>
      </div>
      <template v-if="candidate">
        <p v-if="!candidate.feasible" class="notice">{{ candidate.failed_reasons.join(' ') || '此候选序列不可行。' }}</p>
        <HybridCard v-if="candidate.hybrid_split" :split="candidate.hybrid_split" />
        <details v-if="candidate.traces.length" class="inner-details">
          <summary>方案公式追踪</summary><AuditTables :traces="candidate.traces" />
        </details>
        <details v-for="(layer, index) in candidate.layers" :key="index" class="inner-details">
          <summary>{{ layer.layer_name }} · {{ layer.voltage_label }} · {{ layer.station_count }} 站 · {{ num(layer.installed_capacity_mva) }} MVA</summary>
          <dl class="compact-stats">
            <div><dt>本级负荷 / 站侧负荷</dt><dd>{{ num(layer.input_load_mw) }} / {{ num(layer.station_load_mw) }} MW</dd></div>
            <div><dt>单站出线 / 截面</dt><dd>{{ layer.feeders_per_station }} 回 / {{ layer.selected_section_mm2 }} mm²</dd></div>
            <div><dt>配置</dt><dd>{{ layer.station_groups.map(group => group.station_count + ' 站 × ' + group.unit_count_per_station + ' 台 × ' + num(group.unit_capacity_mva) + ' MVA').join('；') || '—' }}</dd></div>
            <div><dt>长度 / 压降</dt><dd>{{ num(layer.line_length_km) }} km / {{ num(layer.actual_voltage_drop_pct) }}%</dd></div>
          </dl>
          <AuditTables :traces="layer.traces" :audits="layer.audits" />
        </details>
      </template>
      <details v-if="selected?.plan.link_results.length" class="inner-details">
        <summary>跨区联络与多标准费用</summary>
        <div v-for="link in selected.plan.link_results" :key="link.from_zone_id + ':' + link.to_zone_id">
          <h4>{{ link.from_zone_id }} → {{ link.to_zone_id }} · {{ num(link.effective_length_km) }} km · {{ num(link.tie_voltage_kv) }} kV × {{ link.circuits }} 回 · {{ num(link.annual_cost_wan_yr) }} 万元/年</h4>
          <AuditTables :traces="link.traces" />
        </div>
        <AuditTables :traces="selected.plan.mix_penalty.traces" />
      </details>
    </div>
  </section>
</template>
