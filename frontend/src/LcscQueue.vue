<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import {
  applyMarketDefault, collectProduct, defaultLocationKey, editItemLocation, editQueueQuantity, locationCatalogKey,
  queueKey, readDefaultLocation, readLocationCatalog, readQueue, setDefaultLocation, updateQueue, validQuantity,
} from './lcscQueue'
import type { QueueItem } from './lcscQueue'

type DesktopBridge = EventTarget & { postMessage(message: string): void }
const desktop = (window as Window & { chrome?: { webview?: DesktopBridge } }).chrome?.webview
const params = new URLSearchParams(location.search)
const limit = Math.min(250, Math.max(0, Number(params.get('lcsc-queue')) || 0))
const scope = params.get('scope') || ''
const draftId = params.get('draft') || ''
const items = ref<QueueItem[]>(readQueue(scope))
const locations = ref(readLocationCatalog(scope))
const defaultLocation = ref(readDefaultLocation(scope, draftId) ?? null)
const defaultName = computed(() => locations.value.find(location => location.id === defaultLocation.value)?.name)
const notice = ref('')
const error = ref('')
const active = ref('')
const total = computed(() => items.value.reduce((sum, item) => sum + item.quantity, 0))
const eligible = computed(() => items.value.filter(item => !item.draftId || item.draftId === draftId))

function save(edit: (items: QueueItem[]) => QueueItem[]) {
  try {
    items.value = updateQueue(scope, edit)
    desktop?.postMessage('lcsc.queue.saved')
  } catch (failure) {
    if (failure instanceof DOMException) {
      desktop?.postMessage('lcsc.queue.dirty')
      error.value = '待入库列表暂时无法保存，请检查本机存储空间。'
      return false
    }
    throw failure
  }
  return true
}

function receive(event: Event) {
  const message = (event as MessageEvent).data
  if (typeof message !== 'string') return
  const manual = message.startsWith('lcsc.paste:')
  if (!manual && !message.startsWith('lcsc.copy:')) return
  const raw = message.slice(manual ? 'lcsc.paste:'.length : 'lcsc.copy:'.length)
  if (!manual && !/(?:型号|厂家型号)\s*[:：]/.test(raw)) return
  try {
    const next = collectProduct(readQueue(scope), raw, 250)
    if (!save(() => next.duplicate ? next.items : next.items.map(item => item.key === next.key
      ? editItemLocation(item, defaultLocation.value, false) : item))) return
    active.value = next.key
    error.value = ''
    notice.value = next.duplicate ? '商品已在列表中，保留原数量。' : '已自动加入一项。'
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
  const quantity = field.valueAsNumber
  if (item.quantity === quantity) return
  if (save(rows => editQueueQuantity(rows, item.id, quantity, item.draftId))) error.value = ''
}

function remove(item: QueueItem) {
  if (item.draftId || !save(rows => rows.filter(row => row.id !== item.id))) return
  error.value = ''
  notice.value = ''
}

function chooseDefault(event: Event) {
  const select = event.target as HTMLSelectElement
  const location = Number(select.value) || null
  if (!save(rows => applyMarketDefault(rows, draftId, location))) {
    select.value = String(defaultLocation.value ?? '')
    return
  }
  setDefaultLocation(scope, draftId, location)
  setDefaultLocation(scope, 'unbound', location)
  defaultLocation.value = location
  error.value = ''
}

function chooseLocation(item: QueueItem, event: Event) {
  const select = event.target as HTMLSelectElement
  const inherit = select.value === 'default'
  const location = inherit ? defaultLocation.value : Number(select.value) || null
  if (save(rows => rows.map(row => row.id === item.id ? editItemLocation(row, location, !inherit) : row))) error.value = ''
  else select.value = item.locationOverride ? String(item.location ?? '') : 'default'
}

function send() {
  if (!eligible.value.length) return
  if (eligible.value.filter(item => !item.draftId).length > limit) {
    error.value = `当前草稿还能加 ${limit} 行，请在右侧移除多出的商品或另开草稿。`
    return
  }
  const payload = eligible.value.map(item => ({ raw: item.product.raw, quantity: item.quantity, id: item.id }))
  desktop?.postMessage('lcsc.queue.submit:' + JSON.stringify(payload))
}

function refresh(event: StorageEvent) {
  if (event.key === queueKey(scope)) items.value = readQueue(scope)
  if (event.key === locationCatalogKey(scope)) locations.value = readLocationCatalog(scope)
  if (event.key === defaultLocationKey(scope, draftId)) defaultLocation.value = readDefaultLocation(scope, draftId) ?? null
}

onMounted(() => {
  desktop?.addEventListener('message', receive)
  window.addEventListener('storage', refresh)
  desktop?.postMessage('lcsc.queue.ready')
})
onUnmounted(() => {
  desktop?.removeEventListener('message', receive)
  window.removeEventListener('storage', refresh)
})
</script>

<template>
  <main class="market-queue">
    <header>
      <h1>待入库商品</h1>
      <p>复制详情后自动保存。带回草稿的商品在确认入库后移除。</p>
    </header>
    <div class="market-queue-tools">
      <strong>{{ items.length }} 种 · {{ total }} 件</strong>
      <button type="button" :disabled="!eligible.length" @click="send">整批带回入库</button>
    </div>
    <div class="stock-fields">
      <label>立创默认库位
        <select :value="defaultLocation ?? ''" @change="chooseDefault">
          <option value="">暂不指定</option>
          <option v-for="location in locations" :key="location.id" :value="location.id">{{ location.name }}</option>
        </select>
      </label>
    </div>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <p v-if="error" class="notice error" role="alert">{{ error }}</p>
    <ul class="market-queue-items">
      <li v-for="item in items" :id="active === item.key ? 'last-copied-product' : undefined" :key="item.key">
        <strong>{{ item.product.name || item.product.model }}</strong>
        <small>{{ [item.product.model, item.product.manufacturer, item.product.footprint, item.product.catalog_code].filter(Boolean).join(' · ') }}</small>
        <small v-if="item.draftId">{{ item.draftId === draftId ? '已在本草稿 · 数量和库位自动同步' : '已在其他草稿' }}</small>
        <div class="stock-search">
          <label>实收件数<input :disabled="Boolean(item.draftId && item.draftId !== draftId)" :aria-label="`实收件数 ${item.product.model}`" type="number" min="1" max="2147483647" step="1" :value="item.quantity" @input="editQuantity(item, $event)" @change="editQuantity(item, $event, true)" /></label>
          <button v-if="!item.draftId" type="button" class="secondary" :aria-label="`移除 ${item.product.model}`" @click="remove(item)">移除</button>
        </div>
        <label class="intake-links">商品库位
          <select :aria-label="`商品库位 ${item.product.model}`" :disabled="Boolean(item.draftId && item.draftId !== draftId)"
            :value="item.locationOverride ? (item.location ?? '') : 'default'" @change="chooseLocation(item, $event)">
            <option value="default">{{ item.draftId && item.draftId !== draftId
              ? locations.find(location => location.id === item.location)?.name || '未分配'
              : defaultName ? `使用默认（${defaultName}）` : '使用默认' }}</option>
            <option value="">暂不指定</option>
            <option v-for="location in locations" :key="location.id" :value="location.id">{{ location.name }}</option>
          </select>
        </label>
      </li>
    </ul>
  </main>
</template>
