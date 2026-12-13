<script setup lang="ts">
import { ref, watch } from 'vue'
import { num } from '../presentation'
import type { Nature, PlanningRequest, Settings, Spec } from '../types'

const props = defineProps<{ request?: PlanningRequest; spec: Spec; pending: boolean }>()
const emit = defineEmits<{ apply: [Settings, Nature | 'source'] }>()
const values = ref<Settings>({})
const nature = ref<Nature | 'source'>('source')
const macro = props.spec.macro_defaults
watch(() => props.request, request => {
  values.value = {
    scenario: request?.scenario ?? props.spec.benchmark.scenario,
    density_preset: request?.density_preset ?? props.spec.benchmark.density_preset,
    district_cooling: request?.district_cooling ?? props.spec.benchmark.district_cooling,
    h6_policy: request?.h6_policy ?? props.spec.benchmark.h6_policy,
    coincidence_factor: request?.coincidence_factor ?? props.spec.benchmark.coincidence_factor,
    gamma_pv: request?.gamma_pv ?? props.spec.benchmark.gamma_pv,
    dc_converter_cost_scale: request?.dc_converter_cost_scale ?? macro.dc_converter_cost_scale_default,
    electricity_price_yuan_per_kwh: request?.electricity_price_yuan_per_kwh ?? macro.electricity_price_yuan_per_kwh,
    discount_rate: request?.discount_rate ?? macro.discount_rate,
  }
  nature.value = 'source'
}, { immediate: true })
</script>

<template>
  <details class="panel advanced">
    <summary><strong>高级调参</strong><span>用地模型、建设参数与经济假设</span></summary>
    <form class="panel-content stack" @submit.prevent="emit('apply', { ...values }, nature)">
      <div class="settings-grid">
        <label>情景<select v-model="values.scenario">
          <option value="conservative">保守</option><option value="baseline">基准</option><option value="optimistic">乐观</option>
        </select></label>
        <label>负荷密度预设<select v-model="values.density_preset">
          <option value="v8_high_intensity">V8 高强度远景</option><option value="gb50293_ev_adjusted">国标充换电修正</option><option value="gb50293_raw">国标历史回归</option>
        </select></label>
        <label>H6 发展备用地<select v-model="values.h6_policy">
          <option value="exclude">待定，暂不计入</option><option value="zone_mean">采用片区均值</option>
        </select></label>
        <label>建设性质<select v-model="nature">
          <option value="source">沿用当前片区配置</option><option value="new">全部新建</option><option value="existing">全部存量改造</option>
        </select></label>
        <label>光储直流自消纳 γ<sub>pv</sub> · {{ num((values.gamma_pv ?? 0) * 100, 0) }}%
          <input v-model.number="values.gamma_pv" type="range" min="0" max=".5" step=".01" /></label>
        <label>换流造价系数 · {{ num(values.dc_converter_cost_scale, 2) }}
          <input v-model.number="values.dc_converter_cost_scale" type="range" min=".2" max="2" step=".01" /></label>
        <label>地块汇总同时率 · {{ num(values.coincidence_factor, 2) }}
          <input v-model.number="values.coincidence_factor" type="range" min=".5" max="1" step=".01" /></label>
        <label>电价（元/kWh）<input v-model.number="values.electricity_price_yuan_per_kwh" type="number" min=".0001" step="any" required /></label>
        <label>折现率（小数）<input v-model.number="values.discount_rate" type="number" min="0" max=".499999" step="any" required /></label>
        <label class="check"><input v-model="values.district_cooling" type="checkbox" /> 启用 U14 集中供冷联动</label>
      </div>
      <p class="muted">网格可在导入包中配置自己的同时率和光储比例。手工输入采用片区峰荷。</p>
      <div class="row-actions"><button class="primary" :disabled="pending || !request">应用参数并重算</button></div>
    </form>
  </details>
</template>
