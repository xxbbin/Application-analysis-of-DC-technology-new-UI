<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { densityLabels, num } from '../presentation'
import { pearlRiverDeltaSequenceIds, planningNature, settingsValues, type SettingsSpec } from '../state'
import type { Nature, PlanningRequest, Settings } from '../types'

const props = defineProps<{ request: PlanningRequest; spec: SettingsSpec; pending: boolean; error: string }>()
const emit = defineEmits<{ apply: [Settings, Nature | 'source']; close: [] }>()
const dialog = ref<HTMLDialogElement>()
const values = ref(settingsValues(props.spec, props.request))
const nature = ref(planningNature(props.request))
const sequenceIds = props.spec.sequence_catalog.map(row => row.sequence_id)
const selectedSequences = computed({
  get: () => values.value.candidate_sequence_ids ?? sequenceIds,
  set: (ids: string[]) => {
    if (ids.length) values.value.candidate_sequence_ids = ids.length === sequenceIds.length ? null : ids
  },
})
const isPearlRiverDelta = computed(() => selectedSequences.value.length === pearlRiverDeltaSequenceIds.length
  && pearlRiverDeltaSequenceIds.every(id => selectedSequences.value.includes(id)))
onMounted(() => dialog.value?.showModal())
</script>

<template>
  <dialog ref="dialog" class="dialog settings-drawer" aria-label="参数设置" @cancel.prevent="!pending && emit('close')">
    <header class="panel-heading"><h2>参数设置</h2><button :disabled="pending" @click="emit('close')">关闭</button></header>
    <form class="panel-content stack" @submit.prevent="emit('apply', { ...values }, nature)">
      <fieldset class="sequence-settings stack" :disabled="pending" aria-describedby="sequence-selection-hint">
        <legend>候选电压序列</legend>
        <div class="row-actions">
          <button type="button" :aria-pressed="isPearlRiverDelta"
            @click="selectedSequences = [...pearlRiverDeltaSequenceIds]">珠三角城网（不含 35kV）</button>
          <button type="button" :aria-pressed="values.candidate_sequence_ids == null"
            @click="values.candidate_sequence_ids = null">全部序列</button>
        </div>
        <label v-for="sequence in spec.sequence_catalog" :key="sequence.sequence_id" class="check">
          <input v-model="selectedSequences" type="checkbox" :value="sequence.sequence_id"
            :disabled="selectedSequences.length === 1 && selectedSequences.includes(sequence.sequence_id)" />
          <span>{{ sequence.name }}</span>
        </label>
        <small id="sequence-selection-hint" class="muted" aria-live="polite">
          {{ selectedSequences.length === 1 ? '至少保留 1 条候选序列。' : '已勾选 ' + selectedSequences.length + ' 条候选序列。' }}
        </small>
      </fieldset>
      <div class="settings-grid">
        <label>情景<select v-model="values.scenario">
          <option value="conservative">保守</option><option value="baseline">基准</option><option value="optimistic">乐观</option>
        </select>
          <small class="field-hint">调整模型推算的直流占比（保守 0.8× / 乐观 1.2×），不含人工覆写。</small>
        </label>
        <label>负荷密度预设<select v-model="values.density_preset">
          <option v-for="(label, key) in densityLabels" :key="key" :value="key">{{ label }}</option>
        </select>
          <small class="field-hint">地块未提供具体负荷时的兜底指标。</small>
        </label>
        <label>H6 发展备用地<select v-model="values.h6_policy">
          <option value="exclude">待定，暂不计入</option><option value="zone_mean">采用片区均值</option>
        </select>
          <small class="field-hint">选择是否按同片区均值补算待定备用地负荷。</small>
        </label>
        <label>建设性质<select v-model="nature">
          <option value="source">沿用当前片区配置</option><option value="new">全部新建</option><option value="existing">全部存量改造</option>
        </select>
          <small class="field-hint">选存量改造将计入过渡设备与残值摊销。</small>
        </label>
        <label>本地光储直流自消纳比例 · {{ num((values.gamma_pv ?? 0) * 100, 0) }}%
          <input v-model.number="values.gamma_pv" type="range" min="0" max=".5" step=".01" />
          <small class="field-hint">就地直流消纳省下的损耗与逆变器差，仅全社会口径生效。</small>
        </label>
        <label>换流设备造价系数 · {{ num(values.dc_converter_cost_scale, 2) }}
          <input v-model.number="values.dc_converter_cost_scale" type="range" min=".2" max="2" step=".01" />
          <small class="field-hint">直流换流及开关设备造价倍率，不影响交流设备。</small>
        </label>
        <label>地块负荷同时率 · {{ num(values.coincidence_factor, 2) }}
          <input v-model.number="values.coincidence_factor" type="range" min=".5" max="1" step=".01" />
          <small class="field-hint">地块负荷求和转片区峰荷的折扣，不改直流占比。</small>
        </label>
        <label>电价（元/kWh）<input v-model.number="values.electricity_price_yuan_per_kwh" type="number" min=".0001" step="any" required />
          <small class="field-hint">用于折算站损、网损及光储自消纳降损收益。</small>
        </label>
        <label>折现率（小数）<input v-model.number="values.discount_rate" type="number" min="0" max=".499999" step="any" required />
          <small class="field-hint">初投资折算年费的利率；越高对直流换流器越不利。</small>
        </label>
        <div class="cooling-field">
          <label class="check"><input v-model="values.district_cooling" type="checkbox" /> 启用集中供冷联动</label>
          <small class="field-hint">将公建商业部分空调负荷转移至同片区最近冷站。</small>
        </div>
      </div>
      <p class="muted">片区单独配置的同时率与光储比例优先生效。手工输入采用已汇总的峰荷。</p>
      <p v-if="error" class="notice error" role="alert">{{ error }}</p>
      <div class="row-actions"><button class="primary" :disabled="pending || !request">应用参数并重算</button></div>
    </form>
  </dialog>
</template>
