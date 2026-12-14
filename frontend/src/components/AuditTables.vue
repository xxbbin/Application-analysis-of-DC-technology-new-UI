<script setup lang="ts">
import { num, planningText } from '../presentation'
import type { Audit, Trace } from '../types'

defineProps<{ traces?: Trace[]; audits?: Audit[] }>()
</script>

<template>
  <div v-if="audits?.length" class="table-wrap">
    <table class="audit-table">
      <thead><tr><th>约束校核</th><th>计算值</th><th>限值</th><th>结论</th></tr></thead>
      <tbody><tr v-for="(row, index) in audits" :key="index">
        <td>{{ planningText(row.rule_name) }}<small v-if="row.note">{{ planningText(row.note) }}</small></td><td>{{ num(row.actual_value, 4) }} {{ row.unit }}</td>
        <td>{{ row.comparator }} {{ num(row.limit_value, 4) }} {{ row.unit }}</td>
        <td :class="row.passed ? 'pass' : 'fail'">{{ row.passed ? '通过' : '未通过' }}</td>
      </tr></tbody>
    </table>
  </div>
  <div v-if="traces?.length" class="table-wrap">
    <table class="audit-table">
      <thead><tr><th>计算步骤</th><th>公式与代入</th><th>结果</th></tr></thead>
      <tbody><tr v-for="(row, index) in traces" :key="index">
        <td>{{ planningText(row.step_name) }}</td><td>{{ planningText(row.formula) }}<small>{{ planningText(row.substituted) }}</small></td>
        <td>{{ num(row.result_value, 5) }} {{ row.unit }}</td>
      </tr></tbody>
    </table>
  </div>
</template>
