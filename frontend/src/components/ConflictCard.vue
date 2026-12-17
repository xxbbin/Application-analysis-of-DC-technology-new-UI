<script setup lang="ts">
import { computed } from 'vue'
import { pct, perspectiveLabels, planningText, tierText } from '../presentation'
import type { Decision, Perspective } from '../types'

const props = defineProps<{
  row: { id: string | null; label: string; penetration: number; decision: Decision }
  perspective: Perspective; threshold: number
}>()
const emit = defineEmits<{ zone: [string] }>()
const isAc = computed(() => props.row.decision.tier === 'T0' || props.row.decision.tier === 'T1')
const labels: Record<string, string> = {
  ac_economic_advantage: '费用差距', dc_economic_advantage: '费用差距', mixed_standard: '多制式额外开销',
  spatial_trunk: '直流干线', load_density: '负荷密度', grid_perspective: '口径影响', dc_core: '局部高度集聚', point_dc: '落地建议',
}
</script>

<template>
  <article class="threshold-card">
    <p>
      <span v-if="row.id === null" class="threshold-badge">全域</span>
      <button v-else type="button" class="threshold-badge" @click="emit('zone', row.id)">{{ row.label }}</button>
      直流占比 {{ pct(row.penetration) }}（{{ row.penetration >= threshold ? '≥' : '<' }} {{ pct(threshold, 0) }}），实际推荐 {{ tierText(row.decision) }}{{ isAc ? '（交流主网）' : '' }}
    </p>
    <p v-if="isAc">按经验似乎应建中压/全直流，但按当前{{ perspectiveLabels[perspective] }}口径精细核算，保留交流主网更省钱：</p>
    <p v-else>虽然整体直流占比低于 {{ pct(threshold, 0) }} 经验线，但按当前{{ perspectiveLabels[perspective] }}口径精细核算，含直流方案更省钱：</p>
    <ul>
      <li v-for="reason in row.decision.reasons" :key="reason.code">
        <strong v-if="labels[reason.code]">{{ labels[reason.code] }}：</strong>{{ planningText(reason.message) }}
      </li>
    </ul>
  </article>
</template>
