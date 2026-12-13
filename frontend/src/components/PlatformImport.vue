<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api } from '../api'
import type { Preview } from '../types'

const props = defineProps<{ demo: unknown }>()
const emit = defineEmits<{ ready: [Preview]; close: [] }>()
const dialog = ref<HTMLDialogElement>()
const file = ref<File>()
const pasted = ref('')
const busy = ref(false)
const error = ref('')
onMounted(() => dialog.value?.showModal())

async function submit(demo = false) {
  busy.value = true
  error.value = ''
  try {
    let payload: unknown = props.demo
    if (!demo) {
      if (!file.value && !pasted.value.trim()) throw new Error('请上传 GeoJSON / JSON 文件或粘贴成果包。')
      payload = file.value ?? JSON.parse(pasted.value)
    }
    emit('ready', await api.platform(payload))
  } catch (e) {
    error.value = e instanceof SyntaxError ? 'JSON 格式有误，请核对括号、引号与逗号。' : (e as Error).message
  } finally { busy.value = false }
}
</script>

<template>
  <dialog ref="dialog" class="dialog" @cancel.prevent="emit('close')">
    <header class="panel-heading"><h2>导入同事平台成果</h2><button aria-label="关闭" @click="emit('close')">关闭</button></header>
    <form class="dialog-body stack" @submit.prevent="submit()">
      <p>支持 EPSG:4490 / EPSG:4326 经纬度成果包。导入后校验地块与网格归属，并计算双水平年研判。</p>
      <label>上传 GeoJSON / JSON<input type="file" accept=".json,.geojson,application/json,application/geo+json"
        @change="file = ($event.target as HTMLInputElement).files?.[0]" /></label>
      <label>或粘贴 JSON<textarea v-model="pasted" rows="7" spellcheck="false" :disabled="!!file"
        placeholder='{ "crs": "EPSG:4490", "parcels": [...], "grids": [...] }' /></label>
      <p v-if="error" class="notice error" role="alert">{{ error }}</p>
      <div class="dialog-actions">
        <button type="button" :disabled="busy" @click="submit(true)">加载横琴集聚 / 弥散演示</button>
        <button class="primary" :disabled="busy">{{ busy ? '正在校验…' : '导入并研判' }}</button>
      </div>
    </form>
  </dialog>
</template>
