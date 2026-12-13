<script setup lang="ts">
import { computed } from 'vue'
import { horizons, periodLabels, num, pct, tierColor, tierText } from '../presentation'
import type { Evaluation, Horizon, Perspective } from '../types'

const props = defineProps<{ result: Evaluation; perspective: Perspective; name: (id: string | null) => string; expanded: boolean }>()
const emit = defineEmits<{ inspect: [string, Horizon] }>()
const zoneIds = computed(() => [...new Set(horizons.flatMap(period => Object.keys(props.result[period].zones)))])

function evolution(id: string) {
  const near = props.result.near.zones[id]?.decisions[props.perspective]
  const far = props.result.far.zones[id]?.decisions[props.perspective]
  if (!far?.best_sequence_id) return '远期复核候选方案可行性。'
  if (!near?.best_sequence_id) return '近期补做可行性校核，远期按表列序列比选。'
  if (near.best_sequence_id !== far.best_sequence_id || near.hybrid_mode !== far.hybrid_mode) {
    return '近期按表列序列建设，远期按目标序列分阶段改造或扩建。'
  }
  if (near.tier !== far.tier && far.tier === 'T1') return '保留中压交流序列，远期增配低压直柔能力。'
  return '沿用该电压序列，按远期峰荷复核容量。'
}
</script>

<template>
  <section class="panel evolution" aria-label="双水平年演进建议">
    <header class="panel-heading"><div><h2>双水平年演进</h2><p>以片区研判比较近期建设路径与远期演进目标。</p></div></header>
    <div class="table-wrap">
      <table>
        <thead><tr><th>片区</th><th v-for="horizon in horizons" :key="horizon">{{ periodLabels[horizon] }}</th></tr></thead>
        <tbody><tr v-for="id in zoneIds" :key="id">
          <th>{{ result.near.zones[id]?.zone.zone_name || result.far.zones[id]?.zone.zone_name || id }}</th>
          <td v-for="horizon in horizons" :key="horizon">
            <button v-if="result[horizon].zones[id]" class="evolution-card" @click="emit('inspect', id, horizon)">
              <strong class="tier-pill" :style="{ '--tier': tierColor(result[horizon].zones[id].decisions[perspective]) }">
                {{ tierText(result[horizon].zones[id].decisions[perspective]) }}</strong>
              <span>{{ name(result[horizon].zones[id].decisions[perspective].best_sequence_id) }}
                <span v-if="result[horizon].zones[id].decisions[perspective].hybrid_mode"> · {{ result[horizon].zones[id].decisions[perspective].hybrid_mode }}</span></span>
              <small v-if="expanded">{{ num(result[horizon].zones[id].zone.peak_load_mw) }} MW · λ {{ pct(result[horizon].zones[id].zone.dc_penetration) }}
                <span v-if="result[horizon].zones[id].decisions[perspective].is_gray_zone"> · 临界灰区</span></small>
              <small v-if="expanded && horizon === 'far'">{{ evolution(id) }}</small>
            </button>
            <span v-else>—</span>
          </td>
        </tr></tbody>
      </table>
    </div>
  </section>
</template>
