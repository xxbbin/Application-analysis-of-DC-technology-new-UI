<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { densityLabels, num } from '../presentation'
import { planningNature, settingsValues } from '../state'
import type { Nature, PlanningRequest, Settings, Spec } from '../types'

const props = defineProps<{ request: PlanningRequest; spec: Spec; pending: boolean; error: string }>()
const emit = defineEmits<{ apply: [Settings, Nature | 'source']; close: [] }>()
const dialog = ref<HTMLDialogElement>()
const values = ref(settingsValues(props.spec, props.request))
const nature = ref(planningNature(props.request))
onMounted(() => dialog.value?.showModal())
</script>

<template>
  <dialog ref="dialog" class="dialog settings-drawer" aria-label="参数设置" @cancel.prevent="!pending && emit('close')">
    <header class="panel-heading"><h2>参数设置</h2><button :disabled="pending" @click="emit('close')">关闭</button></header>
    <form class="panel-content stack" @submit.prevent="emit('apply', { ...values }, nature)">
      <div class="settings-grid">
        <label>情景<select v-model="values.scenario">
          <option value="conservative">保守</option><option value="baseline">基准</option><option value="optimistic">乐观</option>
        </select></label>
        <label>负荷密度预设<select v-model="values.density_preset">
          <option v-for="(label, key) in densityLabels" :key="key" :value="key">{{ label }}</option>
        </select></label>
        <label>H6 发展备用地<select v-model="values.h6_policy">
          <option value="exclude">待定，暂不计入</option><option value="zone_mean">采用片区均值</option>
        </select></label>
        <label>建设性质<select v-model="nature">
          <option value="source">沿用当前片区配置</option><option value="new">全部新建</option><option value="existing">全部存量改造</option>
        </select></label>
        <label>本地光储直流自消纳比例 · {{ num((values.gamma_pv ?? 0) * 100, 0) }}%
          <input v-model.number="values.gamma_pv" type="range" min="0" max=".5" step=".01" /></label>
        <label>换流设备造价系数 · {{ num(values.dc_converter_cost_scale, 2) }}
          <input v-model.number="values.dc_converter_cost_scale" type="range" min=".2" max="2" step=".01" /></label>
        <label>地块负荷同时率 · {{ num(values.coincidence_factor, 2) }}
          <input v-model.number="values.coincidence_factor" type="range" min=".5" max="1" step=".01" /></label>
        <label>电价（元/kWh）<input v-model.number="values.electricity_price_yuan_per_kwh" type="number" min=".0001" step="any" required /></label>
        <label>折现率（小数）<input v-model.number="values.discount_rate" type="number" min="0" max=".499999" step="any" required /></label>
        <label class="check"><input v-model="values.district_cooling" type="checkbox" /> 启用集中供冷联动</label>
      </div>
      <p class="muted">片区单独配置的同时率与光储比例优先生效。手工输入采用已汇总的峰荷。</p>
      <p v-if="error" class="notice error" role="alert">{{ error }}</p>
      <div class="row-actions"><button class="primary" :disabled="pending || !request">应用参数并重算</button></div>
    </form>
  </dialog>
</template>
