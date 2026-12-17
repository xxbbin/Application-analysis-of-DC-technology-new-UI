<script setup lang="ts">
import UiIcon from './UiIcon.vue'
import { computed } from 'vue'
import { horizons, hybridModeLabel, tierColor, tierText } from '../presentation'
import type { Evaluation, Horizon, Perspective } from '../types'

const props = defineProps<{ result: Evaluation; perspective: Perspective; name: (id: string | null) => string }>()
const emit = defineEmits<{ inspect: [string, Horizon] }>()
const zoneIds = computed(() => [...new Set(horizons.flatMap(period => Object.keys(props.result[period].zones)))])
const near = computed(() => props.result.near.decisions[props.perspective])
const far = computed(() => props.result.far.decisions[props.perspective])
const transitions = computed(() => zoneIds.value.filter(id => {
  const first = props.result.near.zones[id]?.decisions[props.perspective]
  const last = props.result.far.zones[id]?.decisions[props.perspective]
  return first?.tier !== last?.tier || first?.best_sequence_id !== last?.best_sequence_id || first?.hybrid_mode !== last?.hybrid_mode
}).length)
</script>

<template>
  <section class="evolution stack" aria-label="双水平年演进建议">
    <details>
      <summary>
        <span class="evolution-title"><UiIcon name="trend" />近远期演进对照<UiIcon name="down" /></span>
        <span class="evolution-path">近期 {{ tierText(near) }}<UiIcon name="arrow" />远期 {{ tierText(far) }}</span>
        <span class="evolution-note">{{ transitions ? transitions + ' 个片区需复核演进路径。' : '按远期峰荷复核各片区容量。' }}</span>
      </summary>
      <div class="table-wrap">
        <table>
          <thead><tr><th>片区</th><th>近期</th><th>远期</th></tr></thead>
          <tbody><tr v-for="id in zoneIds" :key="id">
            <th>{{ result.near.zones[id]?.zone.zone_name || result.far.zones[id]?.zone.zone_name || id }}</th>
            <td v-for="year in horizons" :key="year">
              <button v-if="result[year].zones[id]" class="evolution-card" @click="emit('inspect', id, year)">
                <strong class="tier-pill" :style="{ '--tier': tierColor(result[year].zones[id].decisions[perspective]) }">
                  {{ tierText(result[year].zones[id].decisions[perspective]) }}</strong>
                <small>{{ result[year].zones[id].decisions[perspective].hybrid_mode
                  ? hybridModeLabel(result[year].zones[id].decisions[perspective].hybrid_mode)
                  : name(result[year].zones[id].decisions[perspective].best_sequence_id) }}</small>
                <small v-if="result[year].zones[id].decisions[perspective].is_gray_zone">临界灰区</small>
              </button>
              <span v-else>—</span>
            </td>
          </tr></tbody>
        </table>
      </div>
    </details>
  </section>
</template>
