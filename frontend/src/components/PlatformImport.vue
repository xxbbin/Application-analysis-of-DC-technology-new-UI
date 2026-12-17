<script setup lang="ts">
import UiIcon from './UiIcon.vue'
import { ref } from 'vue'
import { api } from '../api'
import { planningText } from '../presentation'
import type { Preview } from '../types'

const emit = defineEmits<{ ready: [Preview]; close: [] }>()
const file = ref<File>()
const pasted = ref('')
const busy = ref(false)
const error = ref('')

async function submit() {
  busy.value = true
  error.value = ''
  try {
    if (!file.value && !pasted.value.trim()) throw new Error('请上传 GeoJSON / JSON 文件或粘贴成果包。')
    const payload = file.value ?? JSON.parse(pasted.value)
    emit('ready', await api.platform(payload))
  } catch (e) {
    error.value = e instanceof SyntaxError ? 'JSON 格式有误，请核对括号、引号与逗号。' : (e as Error).message
  } finally { busy.value = false }
}
</script>

<template>
  <form class="dialog-body stack platform-form" @submit.prevent="submit()">
    <p>支持 EPSG:4490 或 EPSG:4326 经纬度成果包。导入后将校验地块与网格归属。</p>
    <label class="file-picker">
      <input type="file" name="platform" aria-label="上传 GeoJSON / JSON" accept=".json,.geojson,application/json,application/geo+json"
        @change="file = ($event.target as HTMLInputElement).files?.[0]" />
      <UiIcon name="upload" />
      <strong>{{ file?.name || '选择文件' }}</strong>
      <span>{{ file ? '已选文件，点击可重新选择' : 'GeoJSON 或 JSON 格式' }}</span>
    </label>
    <label>或粘贴 JSON<textarea v-model="pasted" rows="3" name="json" autocomplete="off" spellcheck="false" :disabled="!!file"
      placeholder='{ "crs": "EPSG:4490", "parcels": […], "grids": […] }' /></label>
    <p v-if="error" class="notice error" role="alert">{{ planningText(error) }}</p>
    <slot />
    <div class="dialog-actions">
      <span>将同时计算近期和远期方案</span>
      <button type="button" :disabled="busy" @click="emit('close')">取消</button>
      <button class="primary" :disabled="busy">{{ busy ? '正在校验…' : '导入并研判' }}</button>
    </div>
  </form>
</template>
