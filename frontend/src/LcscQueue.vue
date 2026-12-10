<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { collectProduct, validQuantity } from './lcscQueue'
import type { QueueItem } from './lcscQueue'

type DesktopBridge = EventTarget & { postMessage(message: string): void }
const desktop = (window as Window & { chrome?: { webview?: DesktopBridge } }).chrome?.webview
const limit = Math.min(250, Math.max(0, Number(new URLSearchParams(location.search).get('lcsc-queue')) || 0))
const items = ref<QueueItem[]>([])
const notice = ref('')
const error = ref('')
const active = ref('')
const total = computed(() => items.value.reduce((sum, item) => sum + item.quantity, 0))

function receive(event: Event) {
  const message = (event as MessageEvent).data
  if (typeof message !== 'string') return
  const manual = message.startsWith('lcsc.paste:')
  if (!manual && !message.startsWith('lcsc.copy:')) return
  const raw = message.slice(manual ? 'lcsc.paste:'.length : 'lcsc.copy:'.length)
  if (!manual && !/(?:型号|厂家型号)\s*[:：]/.test(raw)) return
  try {
    const next = collectProduct(items.value, raw, limit)
    items.value = next.items
    active.value = next.key
    error.value = ''
    notice.value = next.duplicate ? '商品已在列表中，保留原数量。' : '已自动加入一项。'
    desktop?.postMessage('lcsc.queue.dirty')
    void nextTick(() => document.getElementById('last-copied-product')?.scrollIntoView({ block: 'nearest' }))
  } catch (failure) {
    notice.value = ''
    error.value = failure instanceof Error ? failure.message : '未识别这次复制的商品信息'
  }
}

function editQuantity(item: QueueItem, event: Event, commit = false) {
  const field = event.target as HTMLInputElement
  if (!validQuantity(field.valueAsNumber)) {
    if (commit) {
      field.value = String(item.quantity)
      error.value = '实收件数必须为 1 至 2147483647 的整数。'
    }
    return
  }
  item.quantity = field.valueAsNumber
  error.value = ''
}

function remove(item: QueueItem) {
  items.value = items.value.filter(row => row.key !== item.key)
  if (!items.value.length) desktop?.postMessage('lcsc.queue.empty')
  error.value = ''
  notice.value = ''
}

function send() {
  if (!items.value.length) return
  const payload = items.value.map(item => ({ raw: item.product.raw, quantity: item.quantity }))
  desktop?.postMessage('lcsc.queue.submit:' + JSON.stringify(payload))
}

onMounted(() => {
  desktop?.addEventListener('message', receive)
  desktop?.postMessage('lcsc.queue.ready')
})
onUnmounted(() => desktop?.removeEventListener('message', receive))
</script>

<template>
  <main class="market-queue">
    <header>
      <h1>待入库商品</h1>
      <p>在左侧商品页点「复制详情」，商品会自动加入。件数可以直接修改。</p>
    </header>
    <div class="market-queue-tools">
      <strong>{{ items.length }} 种 · {{ total }} 件</strong>
      <button type="button" :disabled="!items.length" @click="send">整批带回入库</button>
    </div>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <p v-if="error" class="notice error" role="alert">{{ error }}</p>
    <ul class="market-queue-items">
      <li v-for="item in items" :id="active === item.key ? 'last-copied-product' : undefined" :key="item.key">
        <strong>{{ item.product.name || item.product.model }}</strong>
        <small>{{ [item.product.model, item.product.manufacturer, item.product.footprint, item.product.catalog_code].filter(Boolean).join(' · ') }}</small>
        <div class="stock-search">
          <label>实收件数<input :aria-label="`实收件数 ${item.product.model}`" type="number" min="1" max="2147483647" step="1" :value="item.quantity" @input="editQuantity(item, $event)" @change="editQuantity(item, $event, true)" /></label>
          <button type="button" class="secondary" :aria-label="`移除 ${item.product.model}`" @click="remove(item)">移除</button>
        </div>
      </li>
    </ul>
  </main>
</template>
