<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { readLcscProduct } from './lcscProduct'
import type { LcscProduct } from './lcscProduct'
import { decodeQueue } from './lcscQueue'
import type { QueueItem } from './lcscQueue'

const props = defineProps<{ capacity: number; scope: string; draftId: string }>()
const emit = defineEmits<{ add: [product: LcscProduct]; batch: [items: QueueItem[]] }>()
type DesktopBridge = EventTarget & { postMessage(message: string): void }
const desktop = (window as Window & { chrome?: { webview?: DesktopBridge } }).chrome?.webview
const text = ref('')
const pasteField = ref<HTMLTextAreaElement>()
const keyword = ref('')
const product = ref<LcscProduct>()
const error = ref('')
const status = ref('')
const searchLink = computed(() => `https://so.szlcsc.com/global.html?k=${encodeURIComponent(keyword.value || product.value?.model || product.value?.catalog_code || '')}`)

function recognize() {
  error.value = ''
  status.value = ''
  try {
    product.value = readLcscProduct(text.value)
  } catch (failure) {
    product.value = undefined
    error.value = failure instanceof Error ? failure.message : '未能识别商品资料'
  }
}

function pasteProduct(event: ClipboardEvent) {
  const value = event.clipboardData?.getData('text/plain')
  if (!value) return
  event.preventDefault()
  text.value = value
  recognize()
}

async function readClipboard() {
  try {
    text.value = await navigator.clipboard.readText()
    recognize()
  } catch {
    pasteField.value?.focus()
    error.value = '请在输入框中按 Ctrl+V 粘贴商品信息'
  }
}

function openStore() {
  const value = keyword.value || product.value?.catalog_code || product.value?.model || ''
  desktop?.postMessage(`lcsc.open:${props.capacity}:${encodeURIComponent(props.scope)}:${props.draftId}:${value}`)
}

function receiveProduct(event: Event) {
  const message = (event as MessageEvent).data
  if (typeof message !== 'string' || !message.startsWith('lcsc.batch:')) return
  try {
    const items = decodeQueue(message.slice('lcsc.batch:'.length), 250)
    emit('batch', items)
    error.value = ''
    status.value = `${items.length} 种商品已带回草稿，请核对匹配及库位`
  } catch (failure) {
    status.value = ''
    error.value = failure instanceof Error ? failure.message : '未能带回商品列表'
  }
}

onMounted(() => desktop?.addEventListener('message', receiveProduct))
onUnmounted(() => desktop?.removeEventListener('message', receiveProduct))

function add() {
  if (!product.value) return
  emit('add', product.value)
  status.value = '商品已带入入库草稿，请核对元件、库位和实收件数'
}
</script>

<template>
  <details class="intake-review">
    <summary>立创商城选料</summary>
    <fieldset>
      <div class="stock-search">
        <label>立创商城搜索<input v-model.trim="keyword" maxlength="200" placeholder="商品名、参数或完整型号" /></label>
        <a v-if="keyword || product" :href="searchLink" target="_blank" rel="noopener noreferrer">在立创商城搜索</a>
      </div>
      <div v-if="desktop" class="actions intake-links">
        <button type="button" class="secondary" @click="openStore">在软件内打开立创商城</button>
      </div>
      <div class="intake-input">
        <label>粘贴立创商品信息
          <textarea ref="pasteField" v-model="text" rows="5" maxlength="2000" placeholder="名称：…&#10;型号：…&#10;品牌：…&#10;封装：…&#10;编号：…" @paste="pasteProduct" @input="product = undefined; status = ''; error = ''" />
        </label>
      </div>
      <div class="actions intake-links">
        <button type="button" class="secondary" @click="readClipboard">从剪贴板粘贴</button>
        <button type="button" class="secondary" :disabled="!text.trim()" @click="recognize">识别商品信息</button>
      </div>
      <p v-if="error" class="notice error" role="alert">{{ error }}</p>
      <div v-if="product" class="intake-review">
        <strong>{{ product.name || product.model || product.catalog_code }}</strong>
        <p v-if="product.model || product.manufacturer || product.footprint">
          {{ [product.model, product.manufacturer, product.footprint, product.catalog_code].filter(Boolean).join(' · ') }}
        </p>
        <div class="actions intake-links">
          <button type="button" :disabled="!product.model" @click="add">加入入库草稿</button>
          <a v-if="product.catalog_url" target="_blank" rel="noopener noreferrer" :href="product.catalog_url">打开商品页</a>
        </div>
      </div>
      <p v-if="status" class="notice" role="status">{{ status }}</p>
    </fieldset>
  </details>
</template>
