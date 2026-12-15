<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import type { MapViewport, RegistrationMode, RegistrationPreview } from '../spatial'
import type { Basemap, ControlPoint, Overlay, PlanningRequest, PlanResult, Preview, Registration, Spec, XY } from '../types'
import ManualEditor from './ManualEditor.vue'
import PlanImport from './PlanImport.vue'
import PlatformImport from './PlatformImport.vue'

const props = defineProps<{ spec: Spec; initial?: PlanningRequest; busy: boolean; error: string; registrationMode: RegistrationMode
  basemap: Basemap; getViewport: () => MapViewport | undefined }>()
const emit = defineEmits<{
  close: []; demo: []; benchmark: []; platform: [Preview]; manual: [PlanningRequest]; plan: [PlanResult]
  overlay: [Overlay | null]; preview: [boolean]; fit: []
  registration: [RegistrationPreview | null]; 'update:registrationMode': [RegistrationMode]
}>()
const dialog = ref<HTMLDialogElement>()
const planImport = ref<InstanceType<typeof PlanImport>>()
defineExpose({
  applyRegistration: (position: Registration) => planImport.value?.applyRegistration(position),
  pickControl: (geo: XY) => planImport.value?.pickControl(geo),
  dragControl: (index: number, key: keyof ControlPoint, value: XY) => planImport.value?.dragControl(index, key, value),
  stopPicking: () => planImport.value?.stopPicking(),
})
const tab = ref<'platform' | 'plan' | 'manual'>('platform')
const docked = ref(false)
const tabs = [
  { id: 'platform', label: '平台数据' }, { id: 'plan', label: '上传控规图' }, { id: 'manual', label: '手工片区表' },
] as const

watch(dialog, element => element?.showModal(), { flush: 'post' })

async function dock(value: boolean, fit = false) {
  if (!dialog.value) return
  dialog.value.close()
  docked.value = value
  if (value) dialog.value.show()
  else dialog.value.showModal()
  emit('preview', value)
  await nextTick()
  dialog.value?.querySelector<HTMLButtonElement>('.dock-toggle')?.focus()
  if (value && fit) emit('fit')
}
</script>

<template>
  <dialog ref="dialog" class="dialog data-dialog" :class="{ 'docked-data': docked }" aria-label="数据输入"
    @cancel.prevent="!props.busy && emit('close')">
    <header class="panel-heading">
      <h2>{{ docked ? '控规图配准预览' : '数据输入' }}</h2>
      <div class="row-actions">
        <button v-if="docked" class="dock-toggle" :disabled="busy" @click="dock(false)">恢复弹窗</button>
        <button :disabled="busy" @click="emit('close')">关闭</button>
      </div>
    </header>
    <p v-if="error" class="notice error dialog-error" role="alert">{{ error }}</p>
    <fieldset :disabled="busy">
      <div v-if="!docked" class="input-choices">
        <div class="quick-actions">
          <button @click="emit('demo')">加载横琴演示</button>
          <button @click="emit('benchmark')">加载三片区基准算例</button>
        </div>
        <nav class="workspace-tabs" aria-label="输入方式">
          <button v-for="item in tabs" :key="item.id" :aria-pressed="tab === item.id" @click="tab = item.id">{{ item.label }}</button>
        </nav>
      </div>
      <PlatformImport v-if="tab === 'platform'" @ready="emit('platform', $event)" />
      <PlanImport v-else-if="tab === 'plan'" ref="planImport" :spec="spec" :docked="docked" :registration-mode="registrationMode"
        :basemap="basemap" :get-viewport="getViewport"
        @registration="emit('registration', $event)" @update:registration-mode="emit('update:registrationMode', $event)"
        @dock="dock(true, $event)" @overlay="emit('overlay', $event)" @fit="emit('fit')" @ready="emit('plan', $event)" />
      <ManualEditor v-else :benchmark="spec.benchmark" :support="spec.inter_zone_defaults.mutual_support_ratio"
        :initial="initial" @ready="emit('manual', $event)" />
    </fieldset>
    <p v-if="busy" class="dialog-body muted" role="status">正在载入数据并计算…</p>
  </dialog>
</template>
