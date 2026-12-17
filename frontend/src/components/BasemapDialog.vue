<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api } from '../api'
import { createBasemap } from '../basemap'
import type { Basemap, SearchItem } from '../types'

const props = defineProps<{ config: Basemap; extent?: string }>()
const emit = defineEmits<{ close: []; apply: [Basemap]; locate: [SearchItem] }>()
const draft = ref({ ...props.config })
const dialog = ref<HTMLDialogElement>()
const query = ref('')
const items = ref<SearchItem[]>([])
const info = ref('')
const error = ref(false)
const busy = ref(false)

onMounted(() => dialog.value?.showModal())
function apply() {
  try {
    createBasemap(draft.value)
    emit('apply', { ...draft.value })
    error.value = false
    info.value = '底图已应用，可继续检索定位或关闭弹窗。'
  } catch (e) {
    error.value = true
    info.value = (e as Error).message
  }
}
async function action(kind: 'check' | 'search') {
  busy.value = true
  error.value = false
  info.value = ''
  items.value = []
  try {
    if (!draft.value.tk.trim()) throw new Error('请输入天地图密钥。')
    const key = draft.value.tk.trim()
    if (kind === 'check') {
      const result = await api.mapCheck(key)
      error.value = !result.ok
      info.value = result.summary
    } else {
      if (!query.value.trim()) throw new Error('请输入地名或行政区名称。')
      const result = await api.mapSearch(key, query.value.trim(), props.extent)
      items.value = result.items
      error.value = !result.ok
      info.value = result.errors.join('；') || (items.value.length ? '' : '当前范围未找到匹配项。')
    }
  } catch (e) {
    error.value = true
    info.value = (e as Error).message
  } finally { busy.value = false }
}
</script>

<template>
  <dialog ref="dialog" class="dialog" @cancel.prevent="emit('close')">
    <header class="panel-heading"><h2>底图与定位</h2><button aria-label="关闭" @click="emit('close')">关闭</button></header>
    <form class="dialog-body stack" @submit.prevent="apply">
      <label>底图来源<select v-model="draft.mode">
        <option value="offline">离线 CGCS2000 格网</option><option value="proxy">天地图 · 同源代理</option>
        <option value="direct">天地图 · 浏览器直连</option><option value="xyz">内网 GIS · XYZ</option>
        <option value="wms">内网 GIS · WMS</option><option value="wmts">内网 GIS · WMTS</option>
      </select></label>
      <template v-if="draft.mode === 'proxy' || draft.mode === 'direct'">
        <label>天地图密钥<input v-model.trim="draft.tk" type="password" autocomplete="off" required /></label>
        <label class="check"><input v-model="draft.imagery" type="checkbox" /> 卫星影像与注记</label>
        <p v-if="draft.mode === 'direct'" class="muted">地图 PNG 导出取决于瓦片服务的跨域授权。检测与检索通过同源代理。</p>
        <button type="button" :disabled="busy" @click="action('check')">检测连接</button>
        <div class="inline-form">
          <label>地名 / 行政区<input v-model="query" placeholder="搜索当前视野附近地名或全国行政区" @keydown.enter.prevent="action('search')" /></label>
          <button type="button" :disabled="busy" @click="action('search')">检索</button>
        </div>
        <div v-if="items.length" class="results">
          <button v-for="(item, index) in items" :key="index" type="button" @click="emit('locate', item)">
            {{ item.name }} <small>{{ item.kind === 'district' ? '行政区' : '地名' }}</small>
          </button>
        </div>
      </template>
      <template v-if="['xyz', 'wmts', 'wms'].includes(draft.mode)">
        <label>内网服务地址<input v-model.trim="draft.url" required :placeholder="draft.mode === 'xyz' ? 'https://gis.example/tiles/{z}/{x}/{y}.png' : 'https://gis.example/service'" /></label>
        <div class="form-grid">
          <label>坐标系<select v-model="draft.projection"><option>EPSG:3857</option><option>EPSG:4490</option><option>EPSG:4326</option></select></label>
          <label v-if="draft.mode !== 'xyz'">图层名称<input v-model.trim="draft.layer" required /></label>
          <template v-if="draft.mode === 'wmts'">
            <label>矩阵集<input v-model.trim="draft.matrixSet" required /></label>
            <label>请求编码<select v-model="draft.wmtsEncoding"><option>KVP</option><option>REST</option></select></label>
            <label>样式<input v-model.trim="draft.wmtsStyle" /></label>
            <label>瓦片格式<input v-model.trim="draft.wmtsFormat" /></label>
            <label>矩阵编号序列<input v-model.trim="draft.matrixIds" placeholder="可选，逗号分隔" /></label>
            <label>分辨率序列<input v-model.trim="draft.resolutions" placeholder="可选，逗号分隔" /></label>
            <label>瓦片原点 X, Y<input v-model.trim="draft.origin" placeholder="可选，默认左上角" /></label>
          </template>
        </div>
        <p class="muted">跨源 GIS 服务需为工作台来源提供 CORS 授权。</p>
      </template>
      <p v-if="busy" class="muted" role="status">正在请求天地图…</p>
      <p v-if="info" class="notice" :class="{ error }" role="status">{{ info }}</p>
      <div class="dialog-actions"><button class="primary">应用底图</button></div>
    </form>
  </dialog>
</template>
