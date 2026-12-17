<script setup lang="ts">
import UiIcon from './UiIcon.vue'
import { computed, ref, watch } from 'vue'
import { hybridModeLabel, num, pct, planModeLabel, recommendedPlan, summarizePoints, tierColor, tierText } from '../presentation'
import type { Evaluation, Horizon, Period, Perspective, PointDCRecommendation } from '../types'
import ConflictCard from './ConflictCard.vue'
import EvolutionPanel from './EvolutionPanel.vue'

const props = defineProps<{
  result: Evaluation; period: Period; perspective: Perspective; zoneId: string; threshold: number
  name: (id: string | null) => string; importInfo: string
}>()
const emit = defineEmits<{
  zone: [string]; point: [PointDCRecommendation, boolean]; perspective: [Perspective]; evolution: [string, Horizon]
}>()
const social = 'social_total_wan_yr'
const expanded = ref(false)
const summary = computed(() => summarizePoints(props.period.point_dc_recommendations, props.perspective))
const socialCount = computed(() => props.period.point_dc_recommendations.filter(point => point.costs_by_perspective[social].recommended).length)
const userInvestment = computed(() => socialCount.value > 0 && props.period.point_dc_recommendations.every(
  point => !point.costs_by_perspective.utility_with_rel_wan_yr.recommended))
const counts = computed(() => {
  const zones: Record<string, number> = {}
  for (const point of summary.value.points) zones[point.zone_id] = (zones[point.zone_id] ?? 0) + 1
  return zones
})
const decision = computed(() => props.period.decisions[props.perspective])
const network = computed(() => recommendedPlan(props.period, props.perspective))
const networkConflict = computed(() => decision.value?.industry_threshold_conflict
  ? { id: null, label: '全域', penetration: props.period.dc_penetration, decision: decision.value } : null)
const zoneConflicts = computed(() => Object.entries(props.period.zones).flatMap(([id, zone]) => {
  const decision = zone.decisions[props.perspective]
  if (!decision?.industry_threshold_conflict) return []
  const name = zone.zone.zone_name || id
  return [{ id, label: name.startsWith('供电片区') ? name : '供电片区 ' + name, penetration: zone.zone.dc_penetration, decision }]
}))
const selectedConflict = computed(() => zoneConflicts.value.find(row => row.id === props.zoneId))
const otherConflicts = computed(() => zoneConflicts.value.filter(row => row.id !== props.zoneId))
const remaining = computed(() => networkConflict.value ? [networkConflict.value, ...otherConflicts.value] : otherConflicts.value)
function conflictScope(count: number, extra = false) {
  const zones = count ? (extra ? '另外 ' : '') + count + ' 个片区' : ''
  return (networkConflict.value ? (count ? (extra ? '全域及' : '全域及 ') : '全域') : '') + zones
}
const visiblePoints = computed(() => expanded.value ? summary.value.points : summary.value.points.slice(0, 10))
watch(() => [props.period, props.perspective], () => { expanded.value = false })
</script>

<template>
  <section class="stack conclusion-panel" aria-label="研判结论">
    <div class="overview-grid">
      <div class="overview-title">
        <span>全域研判结论</span><strong>{{ tierText(decision) }}</strong>
        <svg viewBox="0 0 112 24" width="112" height="24" aria-hidden="true">
          <path d="M 1 12H8C14 12 15 -6 22 12S30 12 37 12H47M61 2L55 23M72 8H109M72 17H80M87 17H95M102 17H109"
            fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
        </svg>
      </div>
      <div><span>规划总峰荷</span><strong>{{ num(period.total_load_mw) }} <small>MW</small></strong></div>
      <div><span>综合直流占比</span><strong>{{ pct(period.dc_penetration) }}</strong></div>
      <div><span>推荐方案总年费</span><strong>{{ num(network?.costs[perspective]) }} <small>万元/年</small></strong>
      </div>
      <span class="overview-note">{{ network?.point_dc_count ? '推荐方案含 ' + network.point_dc_count + ' 处点状直供' : planModeLabel(network) }}</span>
    </div>
    <EvolutionPanel :result="result" :perspective="perspective" :name="name" @inspect="(id, year) => emit('evolution', id, year)" />
    <details v-if="networkConflict || zoneConflicts.length" class="threshold-details">
      <summary>
        <strong>{{ pct(threshold, 0) }} 经验门槛冲突说明</strong>
        <span>{{ conflictScope(zoneConflicts.length) }}与经验值不同</span>
        <UiIcon name="down" />
      </summary>
      <p>什么是 {{ pct(threshold, 0) }} 经验门槛？按行业传统经验，直流负荷占比达到 {{ pct(threshold, 0) }} 及以上时，通常优先考虑中压直流/混联（T2）或全直流（T3）；低于 {{ pct(threshold, 0) }} 时通常优先交流主网（T0/T1）。出现本提示仅表示精细核算结果与传统经验不同，并非计算出错，请以本次经济核算为准。</p>
      <ConflictCard v-if="selectedConflict" :row="selectedConflict" :threshold="threshold" :perspective="perspective"
        @zone="emit('zone', $event)" />
      <p v-else>当前选中片区与经验值一致，无冲突。</p>
      <details v-if="remaining.length">
        <summary>查看{{ conflictScope(otherConflicts.length, true) }}说明<UiIcon name="down" /></summary>
        <ConflictCard v-for="row in remaining" :key="row.id ?? 0" :row="row" :threshold="threshold"
          :perspective="perspective" @zone="emit('zone', $event)" />
      </details>
    </details>
    <p v-if="summary.count && (decision?.tier === 'T0' || decision?.tier === 'T1')" class="point-tip">
      主网保持交流，建议在 {{ summary.count }} 处重点地块实施单点直流直供。
    </p>
    <section class="stack">
      <div class="zone-heading">
        <h3>片区推荐</h3><small>{{ Object.keys(period.zones).length }} 个片区</small>
        <small v-if="Object.values(period.zones).some(row => row.zone.geometry || row.zone.parcels?.length)">
          <UiIcon name="mouse" />选择片区定位地图
        </small>
      </div>
      <div class="zone-list">
        <button v-for="(zone, id, index) in period.zones" :key="id" class="zone-card" :aria-pressed="zoneId === id" @click="emit('zone', id)">
          <span class="card-line"><span class="zone-index">{{ String(index + 1).padStart(2, '0') }}</span>
            <strong>{{ zone.zone.zone_name || id }}</strong>
            <span class="tier-pill" :style="{ '--tier': tierColor(zone.decisions[perspective]) }">{{ tierText(zone.decisions[perspective]) }}</span>
          </span>
          <span class="zone-metrics">
            <span>峰荷 {{ num(zone.zone.peak_load_mw) }} MW</span>
            <span>直流占比 {{ pct(zone.zone.dc_penetration) }}</span>
            <span>直供推荐 {{ counts[id] ?? 0 }} 处</span>
          </span>
          <span class="card-line"><span>{{ zone.decisions[perspective].hybrid_mode ? hybridModeLabel(zone.decisions[perspective].hybrid_mode) : name(zone.decisions[perspective].best_sequence_id) }}</span>
            <span v-if="zone.decisions[perspective].is_gray_zone" class="gray-chip"><i class="hatch"></i>临界灰区</span>
          </span>
        </button>
      </div>
    </section>
    <details class="point-details stack">
      <summary class="point-details-summary">
        <strong>点状直流直供推荐</strong><span class="count-chip">{{ summary.count }} 处</span>
        <span class="point-details-saving">{{ summary.count > 0 ? '年省 ' + num(summary.saving, 2) + ' 万元/年' : '当前口径无推荐' }}</span>
        <UiIcon name="down" />
      </summary>
      <p class="point-summary">共识别 <strong>{{ summary.count }}</strong> 处推荐单点 · 预计合计年省 <strong>{{ num(summary.saving, 3) }}</strong> 万元/年</p>
      <p v-if="userInvestment" class="point-tip">建议由用户红线内专变或综合能源项目投资，电网提供 10kV 交流接入。</p>
      <div v-if="!summary.count && perspective !== social && socialCount" class="point-tip stack">
        <p>当前口径按电网侧费用核算，暂未识别出可节省年费的单点。计入用户侧费用后有 {{ socialCount }} 处可推荐。</p>
        <button @click="emit('perspective', social)">切换全社会口径查看 {{ socialCount }} 处推荐点</button>
      </div>
      <p v-else-if="!summary.count" class="muted">{{ period.point_dc_recommendations.length ? '当前口径下暂无可节省年费的推荐点。' : '当前数据中暂无达到单点直供评估条件的地块。' }}</p>
      <article v-for="point in visiblePoints" :key="point.zone_id + ':' + point.parcel_id" class="point-card">
        <button class="point-locate" @click="emit('point', point, false)">
          <span class="card-line"><strong>{{ point.name || point.parcel_id }}</strong><span class="tag">{{ point.code }}</span></span>
          <small>{{ period.zones[point.zone_id]?.zone.zone_name || point.zone_id }} · {{ point.parcel_id }} · 直流 {{ num(point.dc_load_mw, 3) }} MW · 占比 {{ pct(point.dc_penetration) }}</small>
          <small>10kV/±375V 整流装机 {{ num(point.point_dc_equipment.installed_capacity_mva, 3) }} MVA</small>
        </button>
        <div class="point-card-footer">
          <strong>年省 {{ num(point.costs_by_perspective[perspective].saving_wan_yr, 3) }} 万元 · {{ num(point.costs_by_perspective[perspective].saving_pct) }}%</strong>
          <button @click="emit('point', point, true)">查看白盒</button>
        </div>
      </article>
      <button v-if="summary.count > 10" class="expand-points" :aria-expanded="expanded" @click="expanded = !expanded">
        {{ expanded ? '收起至前 10 处' : '展开全部 ' + summary.count + ' 处' }}
      </button>
    </details>
    <details v-if="importInfo" class="inner-details import-info"><summary>导入与覆盖信息</summary><p>{{ importInfo }}</p></details>
  </section>
</template>
