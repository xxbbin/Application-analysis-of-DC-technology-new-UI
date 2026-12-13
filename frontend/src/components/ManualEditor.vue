<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { manualValue, removeZone, snapshot } from '../state'
import { horizons } from '../presentation'
import type { Horizon, PlanningRequest, Zone } from '../types'

const props = defineProps<{ benchmark: PlanningRequest; initial?: PlanningRequest; support: number }>()
const emit = defineEmits<{ ready: [PlanningRequest]; close: [] }>()
const dialog = ref<HTMLDialogElement>()
const request = ref(snapshot(props.initial ?? props.benchmark))
const error = ref('')
const columnNames = ['近期', '远期']
let id = 1

onMounted(() => dialog.value?.showModal())
function addZone() {
  const zones = request.value.zones ??= []
  while (zones.some(zone => zone.zone_id === 'zone-' + id)) id++
  zones.push({ zone_id: 'zone-' + id, zone_name: '片区 ' + id, area_km2: 1,
    peak_load_mw: 0, dc_penetration: 0, land_cost_factor: 1, laying_mode: 'cable', planning_nature: 'new' })
}
function addLink() {
  const zones = request.value.zones ?? []
  const links = request.value.zone_links ??= []
  for (const [index, from] of zones.entries()) {
    const to = zones.slice(index + 1).find(candidate => !links.some(link =>
      [link.from_zone_id, link.to_zone_id].includes(from.zone_id) && [link.from_zone_id, link.to_zone_id].includes(candidate.zone_id)))
    if (to) {
      links.push({ from_zone_id: from.zone_id, to_zone_id: to.zone_id, void_distance_km: 0, mutual_support_ratio: props.support })
      error.value = ''
      return
    }
  }
  error.value = '所有片区对均已配置联络，或可用片区不足两个。'
}
function setValue(zone: Zone, period: Horizon, key: 'peak_load_mw' | 'dc_penetration', event: Event) {
  const value = (event.target as HTMLInputElement).valueAsNumber
  const periods = zone.horizons ??= {}
  const target = periods[period] ??= {}
  target[key] = key === 'dc_penetration' ? value / 100 : value
}
function send() {
  if (!request.value.zones?.length) { error.value = '请至少添加一个片区。'; return }
  emit('ready', snapshot(request.value))
}
</script>

<template>
  <dialog ref="dialog" class="dialog wide-dialog" @cancel.prevent="emit('close')">
    <header class="panel-heading"><div><h2>手工片区参数</h2><p>输入已考虑同时性的片区峰荷，单位为 MW。</p></div>
      <button aria-label="关闭" @click="emit('close')">关闭</button></header>
    <form class="dialog-body stack" @submit.prevent="send">
      <div class="inline-form">
        <label>项目名称<input v-model.trim="request.project_name" required /></label>
        <button type="button" @click="request = snapshot(benchmark); error = ''">恢复三片区基准</button>
        <button type="button" @click="addZone">添加片区</button>
      </div>
      <div class="table-wrap">
        <table class="form-table">
          <thead><tr><th>片区名称</th><th>面积 km²</th><th v-for="period in columnNames" :key="period" colspan="2">{{ period }} 峰荷 / λ%</th>
            <th>地价系数</th><th>敷设 / 电缆占比</th><th>可靠性</th><th>性质</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="zone in request.zones" :key="zone.zone_id">
              <td><input v-model.trim="zone.zone_name" :aria-label="zone.zone_id + ' 名称'" required /></td>
              <td><input v-model.number="zone.area_km2" type="number" min=".000001" step="any" aria-label="面积 km²" required /></td>
              <template v-for="(period, index) in horizons" :key="period">
                <td><input :value="manualValue(zone, period, 'peak_load_mw')" type="number" min="0" step="any" required
                  :aria-label="columnNames[index] + ' 峰荷 MW'" @input="setValue(zone, period, 'peak_load_mw', $event)" /></td>
                <td><input :value="manualValue(zone, period, 'dc_penetration') * 100" type="number" min="0" max="100" step="any" required
                  :aria-label="columnNames[index] + ' 渗透率百分比'" @input="setValue(zone, period, 'dc_penetration', $event)" /></td>
              </template>
              <td><input v-model.number="zone.land_cost_factor" type="number" min=".001" step="any" aria-label="地价系数" required /></td>
              <td><select v-model="zone.laying_mode" aria-label="敷设方式"><option value="cable">电缆</option><option value="overhead">架空</option><option value="mixed">混合</option></select>
                <input v-if="zone.laying_mode === 'mixed'" :value="zone.cable_ratio ?? .5" type="number" min="0" max="1" step="any" aria-label="电缆占比"
                  @input="zone.cable_ratio = ($event.target as HTMLInputElement).valueAsNumber" required /></td>
              <td><select :value="zone.reliability_level ?? 'normal'" aria-label="可靠性"
                @change="zone.reliability_level = ($event.target as HTMLSelectElement).value as Zone['reliability_level']">
                <option value="normal">一般</option><option value="high">高</option><option value="precision">精密</option>
              </select></td>
              <td><select :value="zone.planning_nature ?? 'new'" aria-label="建设性质"
                @change="zone.planning_nature = ($event.target as HTMLSelectElement).value as Zone['planning_nature']">
                <option value="new">新建</option><option value="existing">存量</option>
              </select></td>
              <td><button type="button" @click="removeZone(request, zone.zone_id)">删除</button></td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="panel-heading compact-heading"><h3>跨片区联络</h3><button type="button" @click="addLink">添加联络</button></div>
      <div v-for="(link, index) in request.zone_links" :key="index" class="link-editor">
        <label>起点<select v-model="link.from_zone_id"><option v-for="zone in request.zones" :key="zone.zone_id" :value="zone.zone_id">{{ zone.zone_name }}</option></select></label>
        <label>终点<select v-model="link.to_zone_id"><option v-for="zone in request.zones" :key="zone.zone_id" :value="zone.zone_id">{{ zone.zone_name }}</option></select></label>
        <label>净距 km<input v-model.number="link.void_distance_km" type="number" min="0" step="any" required /></label>
        <label>互济比例<input v-model.number="link.mutual_support_ratio" type="number" min="0" max="1" step="any" required /></label>
        <button type="button" @click="request.zone_links?.splice(index, 1)">删除</button>
      </div>
      <p v-if="error" class="notice error" role="alert">{{ error }}</p>
      <div class="dialog-actions"><button class="primary">应用片区并研判</button></div>
    </form>
  </dialog>
</template>
