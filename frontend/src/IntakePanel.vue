<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import LcscPanel from './LcscPanel.vue'
import type { LcscProduct } from './lcscProduct'
import {
  applyMarketDefault, clearPosted, defaultLocationKey, editItemLocation, editQueueQuantity, locationCatalogKey, queueKey,
  readDefaultLocation, readQueue, setDefaultLocation, settleDraftLocations, settleDraftQuantities, updateQueue, validQuantity,
} from './lcscQueue'

type Request = <T>(path: string, method?: string, payload?: unknown) => Promise<T>
type Location = { id: number; name: string }
type Part = {
  id: number; sku: string; name: string; model?: string; manufacturer?: string; catalog_code?: string | null
  footprint?: string; specs?: string; drawing?: string; quantity: number; unlimited: number
}
type Candidate = Part & {
  match: { exact: boolean; evidence: string[]; conflicts: string[]; unknown: string[] }
  locations: (Location & { quantity: number })[]
}
type NewPart = {
  name: string; sku: string; kind: 'standard' | 'custom'; catalog_code: string | null; catalog_url: string
  manufacturer: string; model: string; footprint: string; specs: string; drawing: string; supplier: string
}
type Row = {
  line: number; description: string; raw_quantity: string; quantity: number | ''; location: number | ''
  location_text: string; catalog_code: string; catalog_url: string; component: number | ''; new_part: NewPart | null
  deferred: boolean
  product?: Omit<LcscProduct, 'catalog_code' | 'catalog_url'> | null
  market_entry?: string | null
}
type Posted = { receipt: string; name: string; component: string; quantity: number; location_name: string }
type Draft = { id: string; version: number; state: 'open' | 'closed' | 'cancelled'; title?: string; rows: Row[]; completed: Record<number, Posted> }
type DraftSummary = Pick<Draft, 'id' | 'version' | 'state'> & {
  updated: number; title?: string; row_count?: number; posted_count?: number; local?: boolean
}
type ResultLine = {
  line: number; status: string; selected?: number; candidates?: Candidate[]; candidate_count?: number
  existing?: (Part & { archived: number })[]; message?: string
}
type Group = {
  key: string; part: Part; new_part: NewPart | null; total: number
  allocations: { location: number; name: string; before: number | null; after: number | null; quantity: number
    lines: { line: number; quantity: number }[] }[]
}
type Preview = { groups: Group[]; lines: ResultLine[]; total: number; snapshot: string }
type SavedPreview = { draft: Draft; preview: Preview | null }
type LocalDraft = {
  draft: Draft; rows: Row[]; mode: 'single' | 'batch'; paste: string; location: number | '';
  synced: string; updated: number; pending: boolean
}
type MarketEdits = { quantity: Map<string, string>; location: Map<string, string> }
type Receipt = { receipt: string; total: number; username: string; allocations: (Group['allocations'][number] & { component: Part; movement: number })[] }

const props = defineProps<{ warehouse: number; warehouseName: string; workspaceKey: string; editable: boolean; initialSku: string; request: Request }>()
const base = `/warehouses/${props.warehouse}/intake-drafts`
const locations = ref<Location[]>([])
const drafts = ref<DraftSummary[]>([])
const draft = ref<Draft>()
const rows = ref<Row[]>([])
const defaultLocation = ref<number | ''>('')
const mode = ref<'single' | 'batch'>('single')
const paste = ref('')
const notice = ref('')
const error = ref('')
const busy = ref(false)
const preview = ref<Preview>()
const receipt = ref<Receipt>()
const live = ref<{ items: Candidate[]; count: number }>({ items: [], count: 0 })
const previewPayload = ref('')
const synced = ref('')
const marketSignal = ref(0)
const localSaved = ref(false)
const storageError = ref('')
const conflict = ref<Draft>()
const showHistory = ref(false)
const naming = ref<'create' | 'rename'>()
const draftTitle = ref('')
const journalKey = `inventory.intake-drafts:${props.workspaceKey}`
const activeKey = `${journalKey}:active`
const journal = ref<Record<string, LocalDraft>>(loadJournal())
let adjusting = false
let attempted = ''
const receiptKeys = new Map<string, string>()
const editableDraft = computed(() => props.editable && (!draft.value || draft.value.state === 'open'))
const wireRows = (entries: Row[]) => entries.map(row => ({
  ...row,
  quantity: typeof row.quantity === 'number' && row.quantity > 0 ? row.quantity : null,
  location: row.location || null,
  component: row.component || null,
  product: row.product || null,
  market_entry: row.market_entry || null,
  new_part: row.new_part && { ...row.new_part, catalog_code: row.new_part.catalog_code || null },
}))
const payload = computed(() => JSON.stringify(wireRows(rows.value)))
const fresh = computed(() => !conflict.value && preview.value && payload.value === previewPayload.value)
const visibleDrafts = computed(() => {
  const all = new Map(drafts.value.map(item => [item.id, item]))
  for (const entry of Object.values(journal.value)) {
    const id = entry.draft.id
    all.set(id, { id, version: entry.draft.version, state: 'open', updated: entry.updated / 1000,
      title: all.get(id)?.title || entry.draft.title || entry.rows.find(row => row.description.trim())?.description || entry.paste.split('\n')[0]?.slice(0, 80),
      row_count: entry.rows.filter(rowHasContent).length, posted_count: Object.keys(entry.draft.completed).length,
      local: !all.has(id) || entry.pending || Boolean(entry.paste.trim()) })
  }
  return [...all.values()].filter(item => showHistory.value ? item.state === 'closed' : item.state === 'open')
    .sort((first, second) => second.updated - first.updated)
})
const results = computed(() => new Map(preview.value?.lines.map(line => [line.line, line])))
const pendingRows = computed(() => rows.value.filter(row => !draft.value?.completed[row.line]))
const ready = new Set(['ready', 'ready_new'])
const needsDecision = computed(() => pendingRows.value.filter(row => {
  const status = results.value.get(row.line)?.status
  return status === 'choose' || !status
}))
const possibleNew = computed(() => pendingRows.value.filter(row => {
  const status = results.value.get(row.line)?.status
  return status === 'suspected' || status === 'new'
}))
const pendingOther = computed(() => pendingRows.value.filter(row => {
  const status = results.value.get(row.line)?.status
  return status && !ready.has(status) && !['choose', 'suspected', 'new'].includes(status)
}))
const readyRows = computed(() => pendingRows.value.filter(row => ready.has(results.value.get(row.line)?.status || '')))
const liveQuery = computed(() => {
  const row = mode.value === 'single' && !preview.value ? pendingRows.value[0] : undefined
  return row ? { description: row.description, code: row.catalog_code, product: row.product } : undefined
})
const sections = computed(() => [
  { name: '待选', rows: needsDecision.value },
  { name: '疑似新件与拟新建', rows: possibleNew.value },
  { name: '待补充或已暂缓', rows: pendingOther.value },
  { name: '已列入预览', rows: readyRows.value },
])

function blank(line: number): Row {
  return { line, description: '', raw_quantity: '', quantity: '', location: defaultLocation.value, location_text: '',
    catalog_code: '', catalog_url: '', component: '', new_part: null, deferred: false }
}

function rowHasContent(row: Row) {
  return Boolean(row.description || row.raw_quantity || row.quantity || row.catalog_code || row.catalog_url ||
    row.component || row.new_part || row.product || row.market_entry)
}

function loadJournal(): Record<string, LocalDraft> {
  try { return JSON.parse(localStorage.getItem(journalKey) || '{}') ?? {} }
  catch { return {} }
}

function storeJournal(entries: Record<string, LocalDraft>) {
  try {
    localStorage.setItem(journalKey, JSON.stringify(entries))
    journal.value = entries
    storageError.value = ''
    return true
  } catch {
    storageError.value = '无法写入本机草稿，请检查存储空间后再关闭软件。'
    return false
  }
}

function clearJournal(id: string) {
  const entries = loadJournal()
  delete entries[id]
  storeJournal(entries)
  if (localStorage.getItem(activeKey) === id) localStorage.removeItem(activeKey)
}

function checkpoint() {
  const current = draft.value
  if (adjusting || !props.editable || !current || current.state !== 'open') return
  if (!rows.value.some(rowHasContent) && !paste.value.trim() && !current.version) {
    clearJournal(current.id)
    localSaved.value = false
    return
  }
  const entries = loadJournal()
  entries[current.id] = JSON.parse(JSON.stringify({
    draft: { ...current, rows: [] }, rows: rows.value, mode: mode.value, paste: paste.value,
    location: defaultLocation.value, synced: synced.value, updated: Date.now(), pending: payload.value !== synced.value,
  }))
  localSaved.value = storeJournal(entries)
  if (localSaved.value) localStorage.setItem(activeKey, current.id)
}

function leaveDraft() {
  const current = draft.value
  if (current?.version && current.state === 'open' && payload.value === synced.value && !paste.value.trim()) {
    clearJournal(current.id)
  } else checkpoint()
}

function releaseEntries(id: string, keep: Row[] = []) {
  const set = new Set(keep.map(row => row.market_entry).filter(Boolean))
  updateQueue(props.workspaceKey, items => items.map(item =>
    item.draftId === id && !set.has(item.id) ? { ...item, draftId: undefined } : item))
}

function applyReceipt(updated: Draft) {
  clearPosted(props.workspaceKey, updated.rows.filter(row => updated.completed[row.line])
    .flatMap(row => row.market_entry ? [row.market_entry] : []))
}

function pendingMarketEdits() {
  const current = draft.value
  const ids = new Set(pendingRows.value.map(row => row.market_entry).filter(Boolean))
  return readQueue(props.workspaceKey).filter(item => item.draftId === current?.id && ids.has(item.id) && (item.quantityEdit || item.locationEdit))
}

function readMarketEdits() {
  const pending = new Map(pendingMarketEdits().map(item => [item.id, item]))
  let changed = false
  for (const row of pendingRows.value) {
    const item = row.market_entry ? pending.get(row.market_entry) : undefined
    if (item?.quantityEdit && validQuantity(item.quantity) && row.quantity !== item.quantity) {
      row.quantity = item.quantity
      changed = true
    }
    if (item?.locationEdit && (row.location !== (item.location || '') || row.location_text)) {
      row.location = item.location || ''
      row.location_text = ''
      changed = true
    }
  }
  return changed
}

function settleMarketEdits(sent?: MarketEdits) {
  const current = draft.value
  if (!current || current.state !== 'open') return
  const items = readQueue(props.workspaceKey)
  const counts = settleDraftQuantities(items, current.id, pendingRows.value, sent?.quantity)
  const next = settleDraftLocations(counts, current.id, pendingRows.value, defaultLocation.value || null, sent?.location)
  if (next !== items) updateQueue(props.workspaceKey, () => next)
  readMarketEdits()
}

function onMarketStorage(event: StorageEvent) {
  if (!draft.value || !editableDraft.value || conflict.value) return
  if (event.key === defaultLocationKey(props.workspaceKey, draft.value.id)) {
    defaultLocation.value = readDefaultLocation(props.workspaceKey, draft.value.id) || ''
    return
  }
  if (event.key !== queueKey(props.workspaceKey)) return
  readMarketEdits()
  marketSignal.value++
}

function adoptDefault(id: string) {
  const location = readDefaultLocation(props.workspaceKey, id)
  if (location !== undefined) defaultLocation.value = location || ''
  else setDefaultLocation(props.workspaceKey, id, defaultLocation.value || null)
}

function initialLocation() {
  const inherited = readDefaultLocation(props.workspaceKey, 'unbound')
  if (inherited !== undefined && readQueue(props.workspaceKey).some(item => !item.draftId)) return inherited || ''
  return locations.value.length === 1 ? locations.value[0].id : ''
}

async function refreshMarket() {
  const entries = readQueue(props.workspaceKey).map(item => item.id)
  if (!entries.length) return
  try {
    clearPosted(props.workspaceKey, await props.request<string[]>(`${base}/market-status`, 'POST', { entries }))
  } catch { /* Preserve the list until the warehouse can verify receipts. */ }
}

function marketplace(query: string) {
  return `https://so.szlcsc.com/global.html?k=${encodeURIComponent(query.trim())}`
}

async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    await action()
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : '操作失败'
  } finally {
    busy.value = false
  }
}

let listRequest = 0
async function loadDrafts() {
  const ticket = ++listRequest
  const items = await props.request<DraftSummary[]>(base)
  if (ticket === listRequest) drafts.value = items
}

let polling = false
let refreshTimer: number
async function syncDrafts() {
  if (polling || busy.value || document.hidden) return
  polling = true
  try {
    await loadDrafts()
    const current = draft.value
    if (!current) return
    const latest = drafts.value.find(item => item.id === current.id)
    if (!latest || latest.version <= current.version || busy.value || conflict.value) return
    const remote = await props.request<Draft>(`${base}/${current.id}`)
    if (busy.value || conflict.value || draft.value?.id !== current.id || remote.version <= draft.value.version) return
    preview.value = undefined
    previewPayload.value = ''
    if (payload.value !== synced.value || paste.value.trim()) conflict.value = remote
    else applyDraft(remote)
  } catch { /* The next refresh retries after the service reconnects. */ }
  finally { polling = false }
}
onMounted(() => { refreshTimer = window.setInterval(syncDrafts, 5000) })
onUnmounted(() => { window.clearInterval(refreshTimer); listRequest++ })

function start() {
  leaveDraft()
  naming.value = undefined
  adjusting = true
  draft.value = { id: crypto.randomUUID(), version: 0, state: 'open', rows: [], completed: {} }
  defaultLocation.value = initialLocation()
  adoptDefault(draft.value.id)
  rows.value = [blank(1)]
  preview.value = undefined
  previewPayload.value = ''
  receipt.value = undefined
  paste.value = ''
  synced.value = ''
  attempted = ''
  conflict.value = undefined
  localSaved.value = false
  adjusting = false
}

onMounted(() => window.addEventListener('storage', onMarketStorage))
onUnmounted(() => window.removeEventListener('storage', onMarketStorage))
onMounted(() => run(async () => {
  const active = props.editable ? localStorage.getItem(activeKey) : null
  const [stock] = await Promise.allSettled([
    props.request<Location[]>(`/warehouses/${props.warehouse}/locations`), loadDrafts(), refreshMarket(),
  ])
  if (stock.status === 'fulfilled') {
    locations.value = stock.value
    try { localStorage.setItem(locationCatalogKey(props.workspaceKey), JSON.stringify(stock.value)) }
    catch { storageError.value = '暂时无法保存立创库位列表，请检查本机存储空间。' }
  }
  if (locations.value.length === 1) defaultLocation.value = locations.value[0].id
  if (active && journal.value[active]) {
    await restoreDraft(active)
    notice.value = '已恢复上次的入库草稿'
  } else start()
  if (props.initialSku) {
    const row = pendingRows.value.find(blankProductRow)
    if (row) row.description = props.initialSku
    else if (rows.value.length < 250) rows.value.push({ ...blank(nextLine()), description: props.initialSku })
  }
}))

function applyDraft(updated: Draft, sent?: MarketEdits) {
  adjusting = true
  draft.value = updated
  rows.value = updated.rows.map(row => ({
    ...row, quantity: row.quantity ?? '', location: row.location ?? '', component: row.component ?? '',
  }))
  synced.value = payload.value
  adjusting = false
  applyReceipt(updated)
  if (updated.state !== 'open') {
    clearJournal(updated.id)
    releaseEntries(updated.id)
    if (paste.value.trim()) {
      const next = { id: crypto.randomUUID(), version: 0, state: 'open' as const, rows: [], completed: {} }
      const entries = loadJournal()
      entries[next.id] = { draft: next, rows: [blank(1)], mode: 'batch', paste: paste.value, location: defaultLocation.value,
        synced: '', updated: Date.now(), pending: true }
      if (storeJournal(entries)) {
        localStorage.setItem(activeKey, next.id)
        paste.value = ''
      }
    }
  } else {
    adoptDefault(updated.id)
    settleMarketEdits(sent)
    checkpoint()
  }
}

async function restoreDraft(target: string) {
  leaveDraft()
  const local = loadJournal()[target]
  receipt.value = undefined
  preview.value = undefined
  previewPayload.value = ''
  conflict.value = undefined
  attempted = ''
  if (local) {
    adjusting = true
    draft.value = local.draft
    rows.value = local.rows
    mode.value = local.mode
    paste.value = local.paste
    defaultLocation.value = local.location
    adoptDefault(target)
    synced.value = local.synced
    localSaved.value = true
    adjusting = false
    checkpoint()
  }
  let remote: Draft
  try { remote = await props.request<Draft>(`${base}/${target}`) }
  catch (failure) {
    if (!local) throw failure
    settleMarketEdits()
    return
  }
  applyReceipt(remote)
  if (!local) {
    adjusting = true
    mode.value = 'batch'
    paste.value = ''
    defaultLocation.value = initialLocation()
    adjusting = false
    applyDraft(remote)
  } else if (local.synced === payload.value || sameRows(remote.rows, local.rows) || remote.state !== 'open') {
    // A confirmation that finished before the app closed still owns the posted rows.
    if (remote.state !== 'open' && local.synced !== payload.value && local.draft.version !== remote.version) {
      conflict.value = remote
    } else applyDraft(remote)
  } else if (remote.version > local.draft.version) {
    const marketEdits = new Map(pendingMarketEdits().map(item => [item.id, item]))
    const withoutMarket = (input: Row[]) => input.map(row => {
      const item = row.market_entry ? marketEdits.get(row.market_entry) : undefined
      return { ...row, quantity: item?.quantityEdit ? '' as const : row.quantity,
        location: item?.locationEdit ? '' as const : row.location, location_text: item?.locationEdit ? '' : row.location_text }
    })
    if (remote.version === local.draft.version + 1 && sameRows(withoutMarket(remote.rows), withoutMarket(local.rows))) {
      applyDraft(remote)
    } else conflict.value = remote
  }
  if (!conflict.value) settleMarketEdits()
}

function sameRows(left: Row[], right: Row[]) {
  const sort = (_: string, value: unknown) => value && typeof value === 'object' && !Array.isArray(value)
    ? Object.fromEntries(Object.entries(value).sort(([a], [b]) => a.localeCompare(b))) : value
  return JSON.stringify(wireRows(left), sort) === JSON.stringify(wireRows(right), sort)
}

function openSaved(target: string) {
  naming.value = undefined
  void run(() => restoreDraft(target))
}

function nameDraft(action: 'create' | 'rename') {
  naming.value = action
  draftTitle.value = action === 'rename' ? draft.value?.title || '' : ''
}

async function saveDraftName() {
  const title = draftTitle.value.trim()
  if (!title) return
  const current = draft.value
  if (naming.value === 'create') {
    const created = await props.request<Draft>(base, 'POST', { title })
    start()
    mode.value = 'batch'
    applyDraft(created)
  } else if (naming.value === 'rename' && current?.version && current.state === 'open' && !conflict.value) {
    const renamed = await props.request<Draft>(`${base}/${current.id}`, 'PATCH', { title, version: current.version })
    draft.value = renamed
    preview.value = undefined
    previewPayload.value = ''
    attempted = ''
    checkpoint()
  } else return
  naming.value = undefined
  await loadDrafts()
  notice.value = '草稿名称已保存'
}

function useRemote(copyEdits: boolean) {
  if (!conflict.value) return
  const remote = conflict.value
  const localRows = rows.value.filter(row => !remote.completed[row.line])
  const originalPaste = paste.value
  conflict.value = undefined
  clearJournal(remote.id)
  if (!copyEdits) {
    paste.value = ''
    applyDraft(remote)
    return
  }
  releaseEntries(remote.id, remote.rows)
  adjusting = true
  draft.value = { id: crypto.randomUUID(), version: 0, state: 'open', rows: [], completed: {} }
  rows.value = localRows.map(row => ({
    ...row, market_entry: remote.rows.some(saved => saved.market_entry && saved.market_entry === row.market_entry) ? null : row.market_entry,
  }))
  paste.value = originalPaste
  mode.value = 'batch'
  synced.value = ''
  attempted = ''
  adjusting = false
  checkpoint()
}

function nextLine() {
  return Math.max(0, ...rows.value.map(row => row.line)) + 1
}

function changeMode(value: 'single' | 'batch') {
  if (rows.value.length > 1 && value === 'single') return
  mode.value = value
}

function addPasted() {
  const source = paste.value.trim()
  if (!source) return
  const physicalLines = source.split(/\r?\n/)
  const first = nextLine()
  const added = physicalLines.flatMap((text, index) => {
    if (!text.trim()) return []
    const [description = '', quantity = '', location = '', ...extra] = text.split(text.includes('\t') ? '\t' : /[,，]/)
    if (index === 0 && /^(标识或描述|描述|料号|型号|元件)$/u.test(description.trim())
      && /数量/.test(quantity)) return []
    const row = blank(first + index)
    row.description = description.trim()
    row.raw_quantity = extra.length ? [quantity, location, ...extra].join('，') : quantity.trim()
    row.quantity = /^\d+\s*(件|只|个|条)?$/u.test(row.raw_quantity) && Number.parseInt(row.raw_quantity, 10) <= 2147483647
      ? Number.parseInt(row.raw_quantity, 10) || '' : ''
    row.location_text = extra.length ? '' : location.trim()
    if (row.location_text) {
      row.location = locations.value.find(item => item.name.toLowerCase() === row.location_text.toLowerCase())?.id ?? ''
    }
    return [row]
  })
  const kept = rows.value.filter(row => row.description || row.raw_quantity || row.quantity || draft.value?.completed[row.line])
  if (kept.length + added.length > 250 || added.some(row => row.description.length > 300 || row.raw_quantity.length > 80 || row.location_text.length > 80)) {
    error.value = '单份草稿最多 250 行。请缩短超过 300 字的描述或超过 80 字的数量、库位。'
    return
  }
  // Preserve the original pasted row number when starting an empty draft.
  if (!kept.length) added.forEach(row => { row.line -= first - 1 })
  rows.value = [...kept, ...added]
  paste.value = ''
  error.value = ''
  if (added.length) void run(savePreview)
}

function applyDefault() {
  const current = draft.value
  if (current) {
    const location = defaultLocation.value || null
    updateQueue(props.workspaceKey, items => applyMarketDefault(items, current.id, location))
    setDefaultLocation(props.workspaceKey, current.id, location)
    setDefaultLocation(props.workspaceKey, 'unbound', location)
    readMarketEdits()
    marketSignal.value++
  }
  if (defaultLocation.value) {
    for (const row of pendingRows.value) {
      if (!row.market_entry && !row.location && !row.location_text) row.location = defaultLocation.value
    }
  }
}

function prepareNew(row: Row) {
  row.component = ''
  row.new_part = {
    name: row.product?.name || row.description.slice(0, 120), sku: '', kind: 'standard', catalog_code: null,
    catalog_url: '', manufacturer: row.product?.manufacturer || '', model: row.product?.model || '',
    footprint: row.product?.footprint || '', specs: '', drawing: '', supplier: '',
  }
}

function blankProductRow(item: Row) {
  return !item.description && !item.component && !item.new_part && !item.catalog_code &&
    !item.catalog_url && !item.product && !item.quantity && !item.raw_quantity && !item.market_entry
}

const marketCapacity = computed(() => 250 - rows.value.length + pendingRows.value.filter(blankProductRow).length)

function addProducts(items: { product: LcscProduct; quantity: number | ''; id?: string }[]) {
  const current = draft.value
  if (!current || conflict.value) return
  const queue = new Map(readQueue(props.workspaceKey).map(item => [item.id, item]))
  const accepted = items.flatMap(item => {
    if (!item.id) return [item]
    const latest = queue.get(item.id)
    return latest && (!latest.draftId || latest.draftId === current.id) ? [latest] : []
  })
  const newCount = accepted.filter(item => !item.id || !pendingRows.value.some(row => row.market_entry === item.id)).length
  if (newCount > marketCapacity.value) {
    error.value = '草稿最多 250 行，请减少选料数量或另开草稿'
    return
  }
  for (const { product, quantity, id } of accepted) {
    let row = id ? pendingRows.value.find(item => item.market_entry === id) : undefined
    if (row) {
      row.quantity = quantity
      const marketRow = id ? queue.get(id) : undefined
      if (marketRow?.location !== undefined) {
        row.location = marketRow.location || ''
        row.location_text = ''
      }
      continue
    }
    row = pendingRows.value.find(blankProductRow)
    if (!row) {
      rows.value.push(blank(nextLine()))
      row = rows.value[rows.value.length - 1]
    }
    const { catalog_code, catalog_url, ...fields } = product
    const selection = id ? queue.get(id) : undefined
    const location = selection?.locationOverride ? (selection.location || '') : (defaultLocation.value || '')
    Object.assign(row, {
      description: fields.name || fields.model || catalog_code,
      catalog_code, catalog_url, product: fields, quantity, deferred: false, market_entry: id || null,
      ...(id ? { location, location_text: '' } : {}),
    })
  }
  checkpoint()
  const ids = new Set(accepted.map(item => item.id).filter(Boolean))
  if (ids.size && localSaved.value) {
    const targets = new Map(pendingRows.value.map(row => [row.market_entry, row.location || null]))
    updateQueue(props.workspaceKey, queue =>
      queue.map(item => ids.has(item.id) ? { ...item, draftId: current.id, location: targets.get(item.id) } : item))
  }
  if (pendingRows.value.length > 1) mode.value = 'batch'
  void run(savePreview)
}

function addProduct(product: LcscProduct) {
  addProducts([{ product, quantity: '' }])
}

function selectPart(row: Row, id: number | '') {
  row.new_part = null
  row.component = id
  row.deferred = false
}

function editDescription(row: Row) {
  row.component = ''
}

function setQuantity(row: Row, value: number | '') {
  if (row.market_entry && !validQuantity(value)) return
  if (row.quantity === value) return
  if (row.market_entry && validQuantity(value) && draft.value) {
    try {
      const id = draft.value.id
      const entry = row.market_entry
      updateQueue(props.workspaceKey, items => editQueueQuantity(items, entry, value, id))
    } catch {
      storageError.value = '无法保存选料件数，请检查本机存储空间。'
      return
    }
  }
  row.quantity = value
}

function editQuantity(row: Row, event: Event, complete = false) {
  const input = event.target as HTMLInputElement
  setQuantity(row, input.value === '' ? '' : input.valueAsNumber)
  if (complete && row.market_entry) input.value = String(row.quantity)
}

function editLocation(row: Row, event: Event) {
  const field = event.target as HTMLSelectElement
  const location = Number(field.value) || null
  const current = draft.value
  if (row.market_entry && current) {
    try {
      updateQueue(props.workspaceKey, items => items.map(item => item.id === row.market_entry && item.draftId === current.id
        ? editItemLocation(item, location, true) : item))
    } catch {
      field.value = String(row.location)
      storageError.value = '无法保存选料库位，请检查本机存储空间。'
      return
    }
  }
  row.location = location || ''
  row.location_text = ''
}

function shiftQuantity(row: Row, change: number) {
  setQuantity(row, Math.max(row.market_entry ? 1 : 0, Math.min(2147483647, Number(row.quantity) + change)) || '')
}

async function savePreview(makePreview = true) {
  if (conflict.value) throw new Error('请先处理草稿版本变化')
  if (!rows.value.length && !draft.value?.version) throw new Error('请先添加来料行')
  if (pendingRows.value.some(row => row.quantity && (!Number.isInteger(row.quantity) || row.quantity < 1 || row.quantity > 2147483647))) {
    throw new Error('实收件数必须为 1 至 2147483647 的整数')
  }
  if (!draft.value) draft.value = { id: crypto.randomUUID(), version: 0, state: 'open', rows: [], completed: {} }
  const current = draft.value
  readMarketEdits()
  const pending = pendingMarketEdits()
  const sent = {
    quantity: new Map(pending.flatMap(item => item.quantityEdit ? [[item.id, item.quantityEdit] as const] : [])),
    location: new Map(pending.flatMap(item => item.locationEdit ? [[item.id, item.locationEdit] as const] : [])),
  }
  const saved = await props.request<SavedPreview>(`${base}/${current.id}`, 'POST', {
    version: current.version, rows: JSON.parse(payload.value), preview: makePreview,
  })
  applyDraft(saved.draft, sent)
  preview.value = saved.preview || undefined
  previewPayload.value = saved.preview ? synced.value : ''
}

async function saveToDraft() {
  checkpoint()
  if (rows.value.some(rowHasContent) || draft.value?.version) await savePreview(Boolean(preview.value))
  else if (!localSaved.value) throw new Error('本机草稿暂未保存')
  notice.value = '已保存到草稿'
}

watch(liveQuery, (query, _, onCleanup) => {
  live.value = { items: [], count: 0 }
  if (!query || (!query.description && !query.code) || !/^(?:C\d+)?$/i.test(query.code)) return
  let active = true
  const timer = window.setTimeout(async () => {
    try {
      const found = await props.request<typeof live.value>(`/warehouses/${props.warehouse}/intake-candidates?` +
        new URLSearchParams({ q: query.description, code: query.code, model: query.product?.model || '',
          manufacturer: query.product?.manufacturer || '', footprint: query.product?.footprint || '' }))
      if (active) live.value = found
    } catch (failure) {
      if (active) error.value = failure instanceof Error ? failure.message : '搜索失败'
    }
  }, 250)
  onCleanup(() => { active = false; window.clearTimeout(timer) })
})

watch([payload, paste, mode, defaultLocation], checkpoint, { flush: 'sync' })
watch([payload, busy, conflict, marketSignal], (_, __, onCleanup) => {
  const pending = pendingMarketEdits()
  const signature = JSON.stringify([payload.value, pending.map(item => [item.quantityEdit, item.locationEdit])])
  if (busy.value || conflict.value || !editableDraft.value || (payload.value === synced.value && !pending.length) ||
    signature === attempted || (!draft.value?.version && !rows.value.some(rowHasContent)) || pendingRows.value.some(row =>
      !/^(?:C\d+)?$/i.test(row.catalog_code) || (row.new_part && !row.new_part.name))) return
  const timer = window.setTimeout(() => {
    attempted = signature
    void run(() => savePreview(Boolean(preview.value)))
  }, 750)
  onCleanup(() => window.clearTimeout(timer))
})

function displayedCandidates(line: number) {
  return results.value.get(line)?.candidates ?? live.value.items
}

async function showReceipt(number: string) {
  if (!draft.value) return
  receipt.value = await props.request<Receipt>(`${base}/${draft.value.id}/receipts/${Number(number.slice(3))}`)
}

async function confirm() {
  if (readMarketEdits()) {
    await savePreview()
    notice.value = '来料信息已更新，请按新的预览确认'
    return
  }
  const current = draft.value
  const plan = preview.value
  if (!current || !plan?.groups.length || !fresh.value) return
  const key = `${current.id}:${plan.snapshot}`
  const operation = receiptKeys.get(key) ?? crypto.randomUUID()
  receiptKeys.set(key, operation)
  const response = await props.request<{ draft: Draft; receipt: string; total: number }>(
    `${base}/${current.id}/confirm`, 'POST', { version: current.version, snapshot: plan.snapshot, operation_key: operation },
  )
  applyDraft(response.draft)
  preview.value = undefined
  notice.value = `${response.receipt} 已入库 ${response.total} 件`
  await loadDrafts()
  if (editableDraft.value) await savePreview()
}

async function cancel() {
  if (!window.confirm('放弃这份草稿尚未入账的来料？')) return
  if (!draft.value) return
  if (!draft.value.version) {
    const id = draft.value.id
    draft.value.state = 'cancelled'
    clearJournal(id)
    releaseEntries(id)
    start()
    return
  }
  applyDraft(await props.request<Draft>(`${base}/${draft.value.id}/cancel`, 'POST', { version: draft.value.version }))
  preview.value = undefined
  notice.value = '未入账的来料已放弃'
  await loadDrafts()
}

function removeRow(row: Row) {
  rows.value = rows.value.filter(item => item.line !== row.line)
  if (draft.value && row.market_entry) releaseEntries(draft.value.id, pendingRows.value)
}
</script>

<template>
  <section class="intake">
    <div class="toolbar"><h2>到货入库</h2><small>{{ warehouseName }}</small></div>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <p v-if="error" class="notice error" role="alert">{{ error }}</p>
    <fieldset :disabled="busy">
      <div class="actions">
        <button v-if="editable" type="button" class="secondary" @click="start">新草稿</button>
        <button v-if="editable" type="button" class="secondary" @click="nameDraft('create')">新建命名草稿</button>
        <button v-if="editableDraft && draft?.version && !conflict" type="button" class="secondary" @click="nameDraft('rename')">重命名当前草稿</button>
        <button v-if="editableDraft && !conflict" type="button" class="secondary" :disabled="!rows.some(rowHasContent) && !paste.trim()" @click="run(saveToDraft)">保存到草稿</button>
        <small v-if="editableDraft && localSaved">{{ payload === synced && !paste.trim() ? '已自动保存到仓库草稿' : '已自动保存到本机草稿' }}</small>
      </div>
      <form v-if="naming && (naming === 'create' || !conflict)" class="actions" @submit.prevent="run(saveDraftName)">
        <label>草稿名称<input v-model.trim="draftTitle" required maxlength="100" /></label>
        <button :disabled="!draftTitle">保存名称</button>
        <button type="button" class="secondary" @click="naming = undefined">取消</button>
      </form>
      <p v-if="draft?.title">当前草稿 · {{ draft.title }}</p>
      <p v-if="storageError" class="notice error" role="alert">{{ storageError }}</p>
      <details class="intake-links" open>
        <summary>入库草稿</summary>
        <button type="button" class="secondary" @click="run(loadDrafts)">刷新仓库草稿</button>
        <button type="button" class="secondary" @click="showHistory = !showHistory">{{ showHistory ? '查看待处理草稿' : '查看已结束草稿' }}</button>
        <p v-if="!visibleDrafts.length">这里还没有草稿。</p>
        <ul v-else class="records">
          <li v-for="item in visibleDrafts" :key="item.id">
            <span><strong>{{ item.title || '入库草稿' }}</strong>
              <small>{{ item.local ? '本机草稿' : item.state === 'closed' ? '已结束' : '仓库草稿' }} · {{ item.row_count ?? 0 }} 行 · {{ new Date(item.updated * 1000).toLocaleString() }}</small>
            </span>
            <button type="button" class="secondary" @click="openSaved(item.id)">{{ item.state === 'closed' ? '查看回执' : '继续填写' }}</button>
          </li>
        </ul>
      </details>
      <div v-if="conflict" class="notice">
        <p>仓库里的草稿已更新。本机编辑仍保留。</p>
        <div class="actions">
          <button type="button" class="secondary" @click="useRemote(false)">打开仓库版本</button>
          <button type="button" @click="useRemote(true)">把本机编辑另存为草稿</button>
        </div>
      </div>
      <template v-if="editableDraft && !conflict">
        <LcscPanel v-if="draft" :capacity="marketCapacity" :scope="workspaceKey" :draft-id="draft.id" @add="addProduct" @batch="addProducts" />
        <div class="intake-modes actions" aria-label="入库录入方式">
          <button type="button" :class="{ secondary: mode !== 'single' }" :aria-pressed="mode === 'single'" @click="changeMode('single')">单件快加</button>
          <button type="button" :class="{ secondary: mode !== 'batch' }" :aria-pressed="mode === 'batch'" @click="changeMode('batch')">批量入库</button>
        </div>
        <p v-if="!locations.length">请在库存页添加库位，再办理入库。</p>
        <div v-if="mode === 'batch'" class="intake-input">
          <div class="stock-search">
            <label>整批默认库位<select v-model="defaultLocation" @change="applyDefault">
              <option value="">逐行选择</option>
              <option v-for="location in locations" :key="location.id" :value="location.id">{{ location.name }}</option>
            </select></label>
          </div>
          <label>粘贴到货清单<textarea v-model="paste" rows="3" placeholder="标识或描述　实收件数　库位&#10;R-017&#9;20&#9;A3&#10;R-017&#9;5&#9;B2" /></label>
          <div class="actions">
            <button type="button" class="secondary" :disabled="!paste.trim()" @click="addPasted">导入并匹配</button>
            <button type="button" class="secondary" :disabled="rows.length >= 250" @click="rows.push(blank(nextLine()))">新增一行</button>
          </div>
        </div>
        <template v-for="section in sections" :key="section.name">
          <div v-if="section.rows.length" class="intake-group">
            <h3>{{ !preview && section.name === '待选' ? '来料录入' : section.name }} <small>{{ section.rows.length }} 行</small></h3>
            <article v-for="row in section.rows" :key="row.line" class="intake-line">
              <div class="toolbar">
                <strong>第 {{ row.line }} 行 <span v-if="row.raw_quantity">· 原数量 {{ row.raw_quantity }}</span></strong>
                <div class="actions">
                  <button type="button" class="secondary" @click="row.deferred = !row.deferred">{{ row.deferred ? '恢复处理' : '暂缓' }}</button>
                  <button type="button" class="secondary" @click="removeRow(row)">移除</button>
                </div>
              </div>
              <div class="stock-fields">
                <label>标识或描述<input v-model.trim="row.description" maxlength="300" placeholder="例如 排针 弯，或 R-017" @input="editDescription(row)" @keyup.enter="run(savePreview)" /></label>
                <label>实收件数
                  <span class="quantity-step">
                    <button v-if="mode === 'single'" type="button" class="secondary" aria-label="减少一件" @click="shiftQuantity(row, -1)">−</button>
                    <input :value="row.quantity" :aria-label="row.market_entry ? `草稿实收件数 ${row.product?.model || row.description}` : undefined"
                      type="number" min="1" max="2147483647" step="1" @input="editQuantity(row, $event)" @change="editQuantity(row, $event, true)" />
                    <button v-if="mode === 'single'" type="button" class="secondary" aria-label="增加一件" @click="shiftQuantity(row, 1)">＋</button>
                  </span>
                </label>
                <label>库位<select :value="row.location" :aria-label="row.market_entry ? `草稿库位 ${row.product?.model || row.description}` : undefined" @change="editLocation(row, $event)">
                  <option value="">{{ row.location_text ? `未识别：${row.location_text}` : '请选择' }}</option>
                  <option v-for="location in locations" :key="location.id" :value="location.id">{{ location.name }}</option>
                </select></label>
              </div>
              <details class="intake-links">
                <summary>立创商城资料</summary>
                <div class="stock-fields">
                  <label>C 编号<input v-model.trim="row.catalog_code" maxlength="32" pattern="[Cc][0-9]+" placeholder="对照商品或袋标回填" @input="row.component = ''" /></label>
                  <label>商品详情链接<input v-model.trim="row.catalog_url" maxlength="500" placeholder="https://item.szlcsc.com/…" /></label>
                </div>
                <p>商品详情地址中的数字是网页 ID。请核对页面标注的 C 编号再回填。</p>
              </details>
              <div class="actions intake-links">
                <a v-if="row.description || row.catalog_code" :href="marketplace(row.catalog_code || row.description)" target="_blank" rel="noopener noreferrer">查立创商城</a>
                <button v-if="!row.new_part" type="button" class="secondary" @click="prepareNew(row)">拟新建元件</button>
              </div>
              <p v-if="row.product">{{ [row.product.model, row.product.manufacturer, row.product.footprint, row.catalog_code].filter(Boolean).join(' · ') }}</p>
              <p v-if="results.get(row.line)?.message" class="line-warning">{{ results.get(row.line)?.message }}</p>
              <details v-if="displayedCandidates(row.line).length" :open="!preview || results.get(row.line)?.status === 'choose'">
                <summary>本仓候选（{{ results.get(row.line)?.candidate_count ?? live.count }}）</summary>
                <ul class="records">
                  <li v-for="candidate in displayedCandidates(row.line)" :key="candidate.id">
                    <div>
                      <strong>{{ candidate.name }} · {{ candidate.sku }}</strong>
                      <small>{{ [candidate.manufacturer, candidate.model, candidate.catalog_code, candidate.footprint, candidate.specs, candidate.drawing].filter(Boolean).join(' · ') }}</small>
                      <small>{{ candidate.unlimited ? '♾️ 常备散料' : `共 ${candidate.quantity} 件` }}<template v-if="candidate.locations.length"> · {{ candidate.locations.map(item => `${item.name} ${candidate.unlimited ? '♾️' : item.quantity}`).join('、') }}</template></small>
                      <small v-if="candidate.match.evidence.length">命中 {{ candidate.match.evidence.join('、') }}</small>
                      <small v-if="candidate.match.unknown.length">待核对 {{ candidate.match.unknown.join('、') }}</small>
                      <small v-if="candidate.match.conflicts.length" class="line-warning">{{ candidate.match.conflicts.join('、') }}</small>
                    </div>
                    <button type="button" class="secondary" :aria-pressed="(row.component || results.get(row.line)?.selected) === candidate.id"
                      @click="selectPart(row, candidate.id)">{{ (row.component || results.get(row.line)?.selected) === candidate.id ? '已选' : '选此元件' }}</button>
                  </li>
                </ul>
                <small v-if="(results.get(row.line)?.candidate_count ?? live.count) > 50">显示前 50 项，可补充型号或 C 编号缩小范围。</small>
              </details>
              <ul v-if="results.get(row.line)?.existing?.length" class="records">
                <li v-for="part in results.get(row.line)?.existing" :key="part.id">
                  <span>{{ part.sku }} · {{ part.name }} {{ part.archived ? '（已归档）' : '' }}</span>
                  <button v-if="!part.archived" type="button" class="secondary" @click="selectPart(row, part.id)">改用原档</button>
                </li>
              </ul>
              <div v-if="row.new_part" class="stock-fields">
                <label>拟建名称<input v-model.trim="row.new_part.name" maxlength="120" /></label>
                <label>仓内料号<input v-model.trim="row.new_part.sku" maxlength="80" placeholder="留空自动生成" /></label>
                <label>类型<select v-model="row.new_part.kind"><option value="standard">标准件</option><option value="custom">定制件</option></select></label>
                <label>品牌<input v-model.trim="row.new_part.manufacturer" maxlength="120" /></label>
                <label>完整型号<input v-model.trim="row.new_part.model" maxlength="160" /></label>
                <label>封装<input v-model.trim="row.new_part.footprint" maxlength="80" /></label>
                <label>规格<input v-model.trim="row.new_part.specs" maxlength="300" /></label>
                <label v-if="row.new_part.kind === 'custom'">图号及版本<input v-model.trim="row.new_part.drawing" maxlength="160" /></label>
                <label v-if="row.new_part.kind === 'custom'">补货渠道<input v-model.trim="row.new_part.supplier" maxlength="200" /></label>
                <div><button type="button" class="secondary" @click="row.new_part = null">取消拟新建</button></div>
              </div>
            </article>
          </div>
        </template>
        <div class="actions intake-links">
          <button type="button" :disabled="!rows.length" @click="run(savePreview)">{{ preview ? '更新预览' : '匹配并预览' }}</button>
          <button type="button" class="secondary" @click="run(cancel)">放弃未入账行</button>
        </div>
        <div v-if="preview" class="intake-review">
          <h3>确认入库 · {{ warehouseName }}</h3>
          <p>{{ preview.groups.length }} 种 · {{ preview.total }} 件 · {{ pendingRows.length - readyRows.length }} 行待处理</p>
          <p v-if="!fresh" class="line-warning">已有修改，请更新预览后确认。</p>
          <div v-for="group in preview.groups" :key="group.key" class="intake-allocation">
            <span>{{ group.part.sku || '自动生成料号' }} · {{ group.part.name }}<template v-if="group.new_part">（拟新建）</template></span>
            <details>
              <summary><strong>＋{{ group.total }} 件</strong> <span class="link-label">查看详细</span></summary>
              <ul class="records">
                <li v-for="allocation in group.allocations" :key="allocation.location">
                  <span>{{ allocation.name }} · 原有 {{ allocation.before ?? '♾️' }} · 增加 {{ allocation.quantity }} · 预计 {{ allocation.after ?? '♾️' }}</span>
                  <small>{{ allocation.lines.map(line => `第 ${line.line} 行 ＋${line.quantity}`).join('、') }}</small>
                </li>
              </ul>
            </details>
          </div>
          <button type="button" :disabled="!fresh || !preview.groups.length" @click="run(confirm)">确认这 {{ preview.groups.length }} 种、{{ preview.total }} 件</button>
        </div>
      </template>
      <div v-if="draft && Object.keys(draft.completed).length" class="intake-review">
        <h3>已入账来料</h3>
        <ul class="records">
          <li v-for="(entry, line) in draft.completed" :key="line">
            <span>第 {{ line }} 行 · {{ entry.component }} {{ entry.name }} · {{ entry.location_name }} · ＋{{ entry.quantity }} 件</span>
            <button type="button" class="secondary" @click="run(() => showReceipt(entry.receipt))">{{ entry.receipt }}</button>
          </li>
        </ul>
      </div>
      <div v-if="receipt" class="intake-review">
        <h3>{{ receipt.receipt }} · {{ receipt.total }} 件 · {{ receipt.username }}</h3>
        <ul class="records">
          <li v-for="entry in receipt.allocations" :key="entry.movement">
            <span>{{ entry.component.sku }} {{ entry.component.name }} · {{ entry.name }} · {{ entry.before ?? '♾️' }} → {{ entry.after ?? '♾️' }}</span>
            <small>入库 ＋{{ entry.quantity }} · 流水 #{{ entry.movement }} · 原行 {{ entry.lines.map(line => line.line).join('、') }}</small>
          </li>
        </ul>
      </div>
    </fieldset>
  </section>
</template>
