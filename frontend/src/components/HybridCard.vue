<script setup lang="ts">
import { hybridModeLabel, num, pct } from '../presentation'
import type { Hybrid } from '../types'
import AuditTables from './AuditTables.vue'
defineProps<{ split: Hybrid; name: (id: string | null) => string }>()
</script>

<template>
  <section class="hybrid-card">
    <h3>{{ hybridModeLabel(split.mode) }}</h3>
    <p>交流底盘 · {{ name(split.ac_backbone_sequence_id) }}</p>
    <dl class="compact-stats">
      <div><dt>直流分供核心区</dt><dd>{{ split.dc_parcel_ids.length }} 地块 · {{ num(split.a_dc_km2, 3) }} km²</dd></div>
      <div><dt>核心区纯直流负荷</dt><dd>{{ num(split.p_dc_sub_mw, 3) }} MW · {{ pct(split.lambda_dc_sub, 0) }} 直供</dd></div>
      <div><dt>常规交流供电范围</dt><dd>全片区 {{ num(split.a_ac_km2, 3) }} km²</dd></div>
      <div><dt>交流通道承担的剩余负荷</dt><dd>{{ num(split.p_ac_sub_mw, 3) }} MW · 直流占比 {{ pct(split.lambda_ac_sub) }}</dd></div>
    </dl>
    <div class="equation">
      <small>交流侧受电 + 直流侧受电 = 110kV 合计受电</small>
      <b>{{ num(split.p_ac_110kv, 5) }} + {{ num(split.p_dc_110kv, 5) }} = {{ num(split.p_110_total, 5) }} MW</b>
    </div>
    <dl class="compact-stats">
      <div><dt>换流器装机</dt><dd>{{ num(split.vsc_capacity_mva) }} MVA</dd></div>
      <div><dt>换流输出 / 中压直流受端</dt><dd>{{ num(split.p_vsc_out_mw, 3) }} / {{ num(split.p_dc_mv_mw, 3) }} MW</dd></div>
      <div><dt>最小生成树干线</dt><dd>{{ num(split.l_mst_km, 3) }} km</dd></div>
      <div><dt>站址接入专线</dt><dd>{{ num(split.l_lead_km, 3) }} km</dd></div>
      <div><dt>干线截面及回路</dt><dd>{{ split.trunk.section_mm2 ? split.trunk.section_mm2 + ' mm² × ' + split.trunk.circuits + ' 回' : '—' }}</dd></div>
      <div><dt>干线压降</dt><dd>{{ num(split.trunk.voltage_drop_pct, 4) }}%</dd></div>
      <div><dt>片区增量备品与运维</dt><dd>{{ num(split.local_mix_wan_yr) }} 万元/年</dd></div>
    </dl>
    <details v-if="split.trunk.audits.length" class="inner-details"><summary>直流干线约束</summary><AuditTables :audits="split.trunk.audits" /></details>
  </section>
</template>
