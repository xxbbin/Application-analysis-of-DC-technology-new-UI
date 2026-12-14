<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { num, planningText } from '../presentation'
import type { NetworkPlan, Period, Perspective } from '../types'
import AuditTables from './AuditTables.vue'
import HybridCard from './HybridCard.vue'

const props = defineProps<{
  period: Period; perspective: Perspective; name: (id: string | null) => string; zoneId: string; plan?: NetworkPlan | null
}>()
const emit = defineEmits<{ zone: [string] }>()
const candidatePick = ref('')
const zone = computed(() => props.period.zones[props.zoneId])
const candidates = computed(() => zone.value?.candidates_by_perspective[props.perspective] ?? {})
const candidate = computed(() => candidates.value[candidatePick.value])
watch(() => [props.plan, zone.value, props.perspective], () => {
  candidatePick.value = props.plan?.zone_sequence_map[props.zoneId] ||
    zone.value?.decisions[props.perspective].best_sequence_id || Object.keys(candidates.value)[0] || ''
}, { immediate: true })
</script>

<template>
    <div class="audit-section stack">
      <h3>片区分层配置与白盒追踪</h3>
      <div class="inline-form">
        <label>片区<select :value="zoneId" @change="emit('zone', ($event.target as HTMLSelectElement).value)">
          <option v-for="(zoneResult, id) in period.zones" :key="id" :value="id">{{ zoneResult.zone.zone_name || id }}</option>
        </select></label>
        <label>审计候选序列<select v-model="candidatePick">
          <option v-for="item in candidates" :key="item.sequence_id" :value="item.sequence_id">{{ name(item.sequence_id) }}{{ item.feasible ? '' : ' · 不可行' }}</option>
        </select></label>
      </div>
      <div v-if="plan" class="assignment-list">
        <span v-for="(id, zoneKey) in plan.zone_sequence_map" :key="zoneKey">{{ period.zones[zoneKey].zone.zone_name || zoneKey }} · {{ name(id) }}</span>
      </div>
      <template v-if="candidate">
        <p v-if="!candidate.feasible" class="notice">{{ planningText(candidate.failed_reasons.join(' ')) || '此候选序列不可行。' }}</p>
        <HybridCard v-if="candidate.hybrid_split" :split="candidate.hybrid_split" :name="name" />
        <details v-if="candidate.traces.length" class="inner-details">
          <summary>方案公式追踪</summary><AuditTables :traces="candidate.traces" />
        </details>
        <details v-for="(layer, index) in candidate.layers" :key="index" class="inner-details">
          <summary>{{ planningText(layer.layer_name) }} · {{ layer.voltage_label }} · {{ layer.station_count }} 站 · {{ num(layer.installed_capacity_mva) }} MVA</summary>
          <dl class="compact-stats">
            <div><dt>本级负荷 / 站侧负荷</dt><dd>{{ num(layer.input_load_mw) }} / {{ num(layer.station_load_mw) }} MW</dd></div>
            <div><dt>单站出线 / 截面</dt><dd>{{ layer.feeders_per_station }} 回 / {{ layer.selected_section_mm2 }} mm²</dd></div>
            <div><dt>配置</dt><dd>{{ layer.station_groups.map(group => group.station_count + ' 站 × ' + group.unit_count_per_station + ' 台 × ' + num(group.unit_capacity_mva) + ' MVA').join('；') || '—' }}</dd></div>
            <div><dt>长度 / 压降</dt><dd>{{ num(layer.line_length_km) }} km / {{ num(layer.actual_voltage_drop_pct) }}%</dd></div>
          </dl>
          <AuditTables :traces="layer.traces" :audits="layer.audits" />
        </details>
      </template>
      <details v-if="plan && (plan.link_results.length || plan.mix_penalty.total_wan_yr || plan.mix_penalty.traces.length)" class="inner-details">
        <summary>跨区联络与多标准费用</summary>
        <div v-for="link in plan.link_results" :key="link.from_zone_id + ':' + link.to_zone_id">
          <h4>{{ period.zones[link.from_zone_id]?.zone.zone_name || link.from_zone_id }} → {{ period.zones[link.to_zone_id]?.zone.zone_name || link.to_zone_id }} · {{ num(link.effective_length_km) }} km · {{ num(link.tie_voltage_kv) }} kV × {{ link.circuits }} 回 · {{ num(link.annual_cost_wan_yr) }} 万元/年</h4>
          <AuditTables :traces="link.traces" />
        </div>
        <h4>多标准共存 · {{ num(plan.mix_penalty.total_wan_yr) }} 万元/年</h4>
        <dl class="compact-stats">
          <div><dt>备品持有</dt><dd>{{ num(plan.mix_penalty.spare_wan_yr) }}</dd></div>
          <div><dt>增量运维</dt><dd>{{ num(plan.mix_penalty.om_wan_yr) }}</dd></div>
          <div><dt>边界耦合</dt><dd>{{ num(plan.mix_penalty.boundary_wan_yr) }}</dd></div>
          <div><dt>边界可靠性</dt><dd>{{ num(plan.mix_penalty.boundary_reliability_wan_yr) }}</dd></div>
        </dl>
        <AuditTables :traces="plan.mix_penalty.traces" />
      </details>
    </div>

</template>
