<script setup lang="ts">
import { num, pct } from '../presentation'
import type { Hybrid } from '../types'
import AuditTables from './AuditTables.vue'
defineProps<{ split: Hybrid }>()
</script>

<template>
  <section class="hybrid-card">
    <header><h3>M1 混联空间拆解</h3><span class="tag">{{ split.mode }}</span></header>
    <p>Ω<sub>DC</sub> {{ split.dc_parcel_ids.length }} 地块 · {{ num(split.p_dc_sub_mw) }} MW · λ {{ pct(split.lambda_dc_sub) }}</p>
    <p>Ω<sub>AC</sub> {{ split.ac_parcel_ids.length }} 地块 · {{ num(split.p_ac_sub_mw) }} MW · 剥离门槛 {{ pct(split.cutoff) }}</p>
    <div v-if="split.mode === 'M1-a'" class="equation">
      <b>{{ num(split.p_ac_10kv, 3) }} + {{ num(split.p_dc_10kv, 3) }} = {{ num(split.p_station_total, 3) }} MW</b>
      <small>P_ac_10kv + P_dc_10kv = P_station_total<br />110/10kV 交流主变承载交流与换流支路</small>
    </div>
    <div v-else class="equation">
      <b>交流主变 {{ num(split.p_station_total, 3) }} MW</b>
      <small>M1-b 直流子网独立由高压侧换流接入</small>
    </div>
    <dl class="compact-stats">
      <div><dt>VSC 装机</dt><dd>{{ num(split.vsc_capacity_mva) }} MVA</dd></div>
      <div><dt>MST / 接入</dt><dd>{{ num(split.l_mst_km, 3) }} / {{ num(split.l_lead_km, 3) }} km</dd></div>
      <div><dt>增量干线</dt><dd>{{ num(split.trunk.length_km, 3) }} km</dd></div>
      <div><dt>干线选型</dt><dd>{{ split.trunk.section_mm2 ? split.trunk.section_mm2 + ' mm² × ' + split.trunk.circuits + ' 回' : '—' }}</dd></div>
    </dl>
    <details v-if="split.trunk.audits.length" class="inner-details"><summary>直流干线约束</summary><AuditTables :audits="split.trunk.audits" /></details>
  </section>
</template>
