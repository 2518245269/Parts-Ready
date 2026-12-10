<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

type Request = <T>(path: string, method?: string, payload?: unknown) => Promise<T>
const columns = {
  refs: '位号', quantity: '数量', sku: '仓内料号', catalog_code: '立创 C 编号', model: '完整型号',
  manufacturer: '品牌', name: '元件名称', value: '规格 / 值', footprint: '封装', dnp: '不贴装', spares: '备损件数', drawing: '图号版本',
}
type Column = keyof typeof columns
type Mapping = Partial<Record<Column, number>>
type Sheet = { name: string; count: number; header: number; mapping: Mapping; columns: number; sample: string[][] }
type Source = { id: string; name: string; sheets: Sheet[] }
type Part = { id: number; name: string; sku: string; model?: string; manufacturer?: string; specs?: string; footprint?: string }
type Candidate = Part & { match?: { exact: boolean; evidence: string[]; conflicts: string[]; unknown: string[] } }
type Allocation = {
  sku: string; name: string; location_name: string; quantity: number; before: number | null
  after: number | null; counted: boolean; substitute: boolean; line?: number
}
type StoreTerms = { minimum: number | null; multiple: number | null; store_stock: number | null }
type Decision = {
  component: number | null; substitute: number | null; substitute_quantity: number
  substitute_note: string; location: number | null; quantity: number | null
  verified_unlimited: boolean; catalog_code: string; catalog_url: string
  allocations?: Record<number, number>
  purchase?: StoreTerms | null
}
type Settings = {
  source: string; sheet: string; header: number; mapping: Mapping; boards: number
  batch_total: boolean; decisions: Record<number, Decision>; preference?: 'stock' | 'stock_only' | 'neutral'
}
type Batch = {
  id: string; version: number; settings: Settings
  receipt: { number: string; lines: Allocation[] } | null
  reversal: { movements: number[] } | null
}
type BatchSummary = { id: string; name: string; updated: number; issued: number; reversed: number }
type PlanRow = {
  line: number; raw: string[]; values: Partial<Record<Column, string>>; needed: number | null
  gap: number | null; status: 'review' | 'short' | 'dnp' | 'ready'; basis?: string; part?: Part
  candidates?: Candidate[]; original_covered?: number; substitute_covered?: number
  adjustments?: Allocation[]; messages?: string[]; approved?: string
}
type Purchase = {
  name: string; sku: string; catalog_code: string; catalog_url: string; query: string; drawing: string
  supplier: string; needed: number; covered: number; gap: number; suggested: number; lines: number[]
  store?: (StoreTerms & { updated?: number }) | null
}
type Plan = { rows: PlanRow[]; purchase: Purchase[]; ready: boolean; snapshot: string }
type Workbench = { batch: Batch; plan: Plan | null }
type Template = { name: string; mapping: Mapping }
type Location = { id: number; name: string }

const props = defineProps<{ warehouse: number; warehouseName: string; editable: boolean; request: Request }>()
const base = `/warehouses/${props.warehouse}/bom`
const source = ref<Source>()
const sheet = ref('')
const header = ref(1)
const mapping = ref<Mapping>({})
const boards = ref(1)
const batchTotal = ref(false)
const preference = ref<NonNullable<Settings['preference']>>('stock')
const decisions = ref<Record<number, Decision>>({})
const batches = ref<BatchSummary[]>([])
const selectedBatch = ref('')
const batch = ref<Batch>()
const plan = ref<Plan>()
const locations = ref<Location[]>([])
const templates = ref<Template[]>([])
const templateName = ref('')
const busy = ref(false)
const error = ref('')
const notice = ref('')
const page = ref(0)
const rowFilter = ref<'all' | 'pending' | 'ready' | 'dnp'>('all')
const reviewLine = ref<number>()
const lookup = ref('')
const lookupResults = ref<Candidate[]>([])
const newFields = ref({ name: '', sku: '', drawing: '', supplier: '' })
const showNew = ref(false)
const lastPayload = ref('')
const confirming = new Map<string, string>()
const statuses = { review: '待复核', short: '缺料', dnp: '不贴装', ready: '齐套' }
const currentSheet = computed(() => source.value?.sheets.find(item => item.name === sheet.value))
const settings = computed<Settings>(() => ({
  source: source.value?.id || '', sheet: sheet.value, header: header.value, boards: boards.value,
  mapping: mapping.value, batch_total: batchTotal.value, decisions: decisions.value, preference: preference.value,
}))
const fresh = computed(() => plan.value && lastPayload.value === JSON.stringify(settings.value))
const rows = computed(() => plan.value?.rows.filter(row =>
  rowFilter.value === 'all' || (rowFilter.value === 'pending' ? ['review', 'short'].includes(row.status) : row.status === rowFilter.value)) || [])
const shownRows = computed(() => rows.value.slice(page.value * 30, (page.value + 1) * 30))
const activeLine = computed(() => plan.value?.rows.find(row => row.line === reviewLine.value))
const decision = computed(() => reviewLine.value ? decisions.value[reviewLine.value] : undefined)
const allocations = computed(() => (batch.value?.receipt?.lines ||
  plan.value?.rows.flatMap(row => (row.adjustments || []).map(item => ({ ...item, line: row.line }))) || [])
  .slice().sort((a, b) => a.location_name.localeCompare(b.location_name, 'zh-CN') || a.sku.localeCompare(b.sku)))
const readyCount = computed(() => plan.value?.rows.filter(row => row.status === 'ready').length || 0)
const reviewCount = computed(() => plan.value?.rows.filter(row => row.status === 'review').length || 0)
const shortCount = computed(() => plan.value?.rows.filter(row => row.status === 'short').length || 0)

function market(query: string) {
  return `https://so.szlcsc.com/global.html?k=${encodeURIComponent(query)}`
}

function windowPrint() {
  window.print()
}

async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    await action()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'BOM 操作失败'
  } finally {
    busy.value = false
  }
}

async function loadBatches() {
  batches.value = await props.request<BatchSummary[]>(base + '/batches')
}

async function loadTemplates() {
  templates.value = await props.request<Template[]>(base + '/templates')
}

onMounted(() => run(async () => {
  const [found] = await Promise.all([
    props.request<Location[]>(`/warehouses/${props.warehouse}/locations`), loadBatches(), loadTemplates(),
  ])
  locations.value = found
}))

function chooseSheet() {
  header.value = currentSheet.value?.header || 1
  mapping.value = { ...currentSheet.value?.mapping }
  decisions.value = {}
  reviewLine.value = undefined
}

function clearApprovals(row?: Decision) {
  for (const item of row ? [row] : Object.values(decisions.value)) {
    item.substitute_quantity = 0
    item.substitute_note = ''
  }
}

function startBatch() {
  batch.value = undefined
  selectedBatch.value = ''
  plan.value = undefined
  page.value = 0
  reviewLine.value = undefined
  lastPayload.value = ''
}

function asBase64(buffer: ArrayBuffer) {
  const bytes = new Uint8Array(buffer)
  let binary = ''
  for (let offset = 0; offset < bytes.length; offset += 16384) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + 16384))
  }
  return btoa(binary)
}

function chooseFile(event: Event) {
  const field = event.target as HTMLInputElement
  const file = field.files?.[0]
  field.value = ''
  if (!file) return
  void run(async () => {
    if (file.size > 5 * 1024 * 1024) throw new Error('BOM 文件最大支持 5 MB')
    const incoming = await props.request<Source>(base + '/sources', 'POST', { name: file.name, data: asBase64(await file.arrayBuffer()) })
    startBatch()
    source.value = incoming
    sheet.value = incoming.sheets[0].name
    boards.value = 1
    batchTotal.value = false
    chooseSheet()
  })
}

function applyWorkbench(result: Workbench) {
  batch.value = result.batch
  selectedBatch.value = result.batch.id
  plan.value = result.plan || undefined
  const saved = result.batch.settings
  sheet.value = saved.sheet
  header.value = saved.header
  boards.value = saved.boards
  batchTotal.value = saved.batch_total
  preference.value = saved.preference ?? 'stock'
  mapping.value = saved.mapping
  decisions.value = saved.decisions
  lastPayload.value = JSON.stringify(settings.value)
  page.value = Math.min(page.value, Math.max(0, Math.ceil(rows.value.length / 30) - 1))
}

async function openBatch() {
  if (!selectedBatch.value) return
  const result = await props.request<Workbench>(base + '/batches/' + selectedBatch.value)
  const original = await props.request<Source>(base + '/sources/' + result.batch.settings.source)
  source.value = original
  reviewLine.value = undefined
  page.value = 0
  applyWorkbench(result)
}

async function savePlan() {
  if (!source.value) return
  if (!batch.value) batch.value = { id: crypto.randomUUID(), version: 0, settings: settings.value, receipt: null, reversal: null }
  const next = await props.request<Workbench>(base + '/batches/' + batch.value.id, 'POST', {
    ...settings.value, version: batch.value.version,
  })
  applyWorkbench(next)
  await loadBatches()
  notice.value = '已保存试算'
}

function newBatch() {
  if (!source.value) return
  // Reuse source and mapping while requiring fresh review of issue decisions.
  startBatch()
  decisions.value = {}
  notice.value = '已开始新的领料批次'
}

async function postIssue() {
  const current = batch.value
  if (!current || !plan.value?.ready || !fresh.value) return
  const key = current.id + plan.value.snapshot
  const operation = confirming.get(key) ?? crypto.randomUUID()
  confirming.set(key, operation)
  const posted = await props.request<Batch>(`${base}/batches/${current.id}/confirm`, 'POST', {
    version: current.version, operation_key: operation, snapshot: plan.value.snapshot,
  })
  applyWorkbench({ batch: posted, plan: null })
  notice.value = `领料单 ${posted.receipt?.number} 已入账`
  await loadBatches()
}

async function reverse() {
  const current = batch.value
  if (!current?.receipt || !window.confirm(`撤销 ${current.receipt.number} 并将数量恢复到原库位？`)) return
  const reversed = await props.request<Batch>(`${base}/batches/${current.id}/reverse`, 'POST')
  applyWorkbench({ batch: reversed, plan: null })
  notice.value = '已撤销领料，库存已恢复'
  await loadBatches()
}

function editRow(row: PlanRow) {
  reviewLine.value = row.line
  decisions.value[row.line] ??= {
    component: null, substitute: null, substitute_quantity: 0, substitute_note: '', location: null,
    quantity: null, verified_unlimited: false, catalog_code: '', catalog_url: '',
  }
  lookup.value = row.values.model || row.values.sku || row.values.catalog_code || row.values.value || row.values.name || ''
  lookupResults.value = row.candidates || []
  newFields.value = { name: (row.values.name || row.values.model || row.values.value || '').slice(0, 120),
    sku: row.values.sku || '', drawing: row.values.drawing || '', supplier: '' }
  showNew.value = false
}

function queryParts() {
  void run(async () => {
    const result = await props.request<{ items: Candidate[] }>(
      `/warehouses/${props.warehouse}/components?` + new URLSearchParams({ q: lookup.value.trim().slice(0, 120) }),
    )
    lookupResults.value = result.items
  })
}

async function createAndLink() {
  if (!activeLine.value || !decision.value || !newFields.value.name.trim()) return
  const row = activeLine.value
  const chosen = decision.value
  const part = await props.request<Part>(`/warehouses/${props.warehouse}/components`, 'POST', {
    ...newFields.value, kind: 'custom', model: row.values.model || '', manufacturer: row.values.manufacturer || '',
    footprint: row.values.footprint || '', specs: row.values.value || '',
  })
  chosen.component = part.id
  showNew.value = false
  await savePlan()
  notice.value = `${part.sku} 已建档并关联，期初库存 0 件`
}

async function storeTemplate() {
  await props.request(base + '/templates', 'POST', { name: templateName.value, mapping: mapping.value })
  await loadTemplates()
  templateName.value = ''
  notice.value = '列映射模板已保存'
}

function changeDecision(field: 'quantity' | 'substitute_quantity', event: Event) {
  if (!decision.value) return
  const input = event.target as HTMLInputElement
  if (!input.validity.valid) {
    input.reportValidity()
    input.value = String(decision.value[field] ?? '')
    return
  }
  if (field === 'quantity') {
    const previous = decision.value.quantity
    decision.value.quantity = input.value === '' ? null : input.valueAsNumber
    if (previous !== decision.value.quantity) clearApprovals(decision.value)
  }
  else decision.value.substitute_quantity = input.value === '' ? 0 : input.valueAsNumber
}

function allocateAt(location: number, event: Event) {
  if (!decision.value) return
  const input = event.target as HTMLInputElement
  if (!input.reportValidity()) {
    input.value = String(decision.value.allocations?.[location] ?? '')
    return
  }
  decision.value.allocations ??= {}
  if (!input.valueAsNumber) delete decision.value.allocations[location]
  else decision.value.allocations[location] = input.valueAsNumber
}

function changeStoreTerm(field: keyof StoreTerms, event: Event) {
  if (!decision.value) return
  const input = event.target as HTMLInputElement
  if (!input.reportValidity()) {
    input.value = String(decision.value.purchase?.[field] ?? '')
    return
  }
  decision.value.purchase ??= { minimum: null, multiple: null, store_stock: null }
  decision.value.purchase[field] = input.value ? input.valueAsNumber : null
}

function download(name: string, content: BlobPart, type: string) {
  const url = URL.createObjectURL(new Blob([content], { type }))
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 30000)
}

async function downloadOriginal() {
  if (!source.value) return
  const file = await props.request<{ name: string; data: string }>(base + '/sources/' + source.value.id + '?original=true')
  download(file.name, Uint8Array.from(atob(file.data), character => character.charCodeAt(0)), 'application/octet-stream')
}

function exportPurchase() {
  if (!plan.value?.purchase.length || !fresh.value) return
  const cells = [['名称', '仓内料号', 'C 编号', '需求', '已有覆盖', '缺口', '建议购买量', '商城在售量', '起订量', '包装倍数', '原行', '补货链接', '图号版本', '订制渠道']]
  for (const item of plan.value.purchase) {
    cells.push([item.name, item.sku, item.catalog_code, String(item.needed), String(item.covered), String(item.gap),
      String(item.suggested ?? item.gap), String(item.store?.store_stock ?? ''), String(item.store?.minimum ?? ''),
      String(item.store?.multiple ?? ''), item.lines.join('、'), item.catalog_url || market(item.query), item.drawing, item.supplier])
  }
  const csv = cells.map(row => row.map(text => {
    const safe = /^\s*[=+\-@]/.test(text) ? "'" + text : text
    return '"' + safe.replaceAll('"', '""') + '"'
  }).join(',')).join('\r\n')
  download('BOM-采购清单.csv', '\ufeff' + csv, 'text/csv;charset=utf-8')
}
</script>

<template>
  <section class="bom">
    <div class="toolbar"><h2>BOM 工作台</h2><small>{{ warehouseName }}</small></div>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <p v-if="error" class="notice error" role="alert">{{ error }}</p>
    <fieldset :disabled="busy">
      <div class="stock-search">
        <label>领料批次<select v-model="selectedBatch">
          <option value="">选择仓内批次</option>
          <option v-for="item in batches" :key="item.id" :value="item.id">
            {{ item.name }} · {{ item.reversed ? '已撤销' : item.issued ? '已领料' : '草稿' }} · {{ new Date(item.updated * 1000).toLocaleString() }}
          </option>
        </select></label>
        <button class="secondary" type="button" :disabled="!selectedBatch" @click="run(openBatch)">打开批次</button>
      </div>
      <label v-if="editable" class="intake-links">导入 CSV 或 XLSX <input type="file" accept=".csv,.xlsx" @change="chooseFile" /></label>
      <div v-if="source" class="intake-review">
        <div class="toolbar">
          <h3>{{ source.name }}</h3>
          <div class="actions">
            <button type="button" class="secondary" @click="run(downloadOriginal)">下载原文件</button>
            <button v-if="editable && batch?.version" type="button" class="secondary" @click="newBatch">新建领料批次</button>
          </div>
        </div>
        <template v-if="!batch?.receipt">
          <fieldset :disabled="!editable">
            <form @submit.prevent="run(savePlan)">
              <div class="stock-fields">
                <label>工作表<select v-model="sheet" @change="chooseSheet">
                  <option v-for="item in source.sheets" :key="item.name" :value="item.name">{{ item.name }} · {{ item.count }} 行</option>
                </select></label>
                <label>表头行<input v-model.number="header" type="number" min="1" :max="Math.max(1, (currentSheet?.count ?? 2) - 1)" step="1" required @change="decisions = {}; reviewLine = undefined" /></label>
                <label>板数<input v-model.number="boards" type="number" min="1" max="100000" step="1" required @change="clearApprovals()" /></label>
                <label class="checkbox"><input v-model="batchTotal" type="checkbox" @change="clearApprovals()" />数量列是整批总量</label>
                <label>选型偏好<select v-model="preference"><option value="stock">同等条件优先库存</option>
                  <option value="stock_only">仅推荐库存料</option><option value="neutral">无库存偏好</option></select></label>
              </div>
              <details class="intake-links">
                <summary>核对列映射与原表</summary>
                <div class="stock-fields">
                  <label v-for="(name, column) in columns" :key="column">{{ name }}
                    <select :value="mapping[column] ?? ''" @change="($event.target as HTMLSelectElement).value === '' ? delete mapping[column] : mapping[column] = Number(($event.target as HTMLSelectElement).value); clearApprovals()">
                      <option value="">不映射</option>
                      <option v-for="index in currentSheet?.columns ?? 0" :key="index" :value="index - 1">{{ index }} · {{ currentSheet?.sample[header - 1]?.[index - 1] || '空列标题' }}</option>
                    </select>
                  </label>
                </div>
                <div v-if="templates.length" class="actions intake-links">
                  <label>应用模板<select @change="mapping = { ...templates.find(item => item.name === ($event.target as HTMLSelectElement).value)?.mapping }; clearApprovals()">
                    <option value="">选择模板</option><option v-for="template in templates" :key="template.name">{{ template.name }}</option>
                  </select></label>
                </div>
                <div class="stock-search">
                  <label>模板名称<input v-model.trim="templateName" maxlength="80" /></label>
                  <button type="button" class="secondary" :disabled="!templateName" @click="run(storeTemplate)">保存模板</button>
                </div>
                <div class="stock-table">
                  <table aria-label="BOM 原表前 8 行"><tbody>
                    <tr v-for="(row, index) in currentSheet?.sample.slice(0, 8)" :key="index">
                      <th>{{ index + 1 }}</th><td v-for="(cell, number) in row" :key="number">{{ cell }}</td>
                    </tr>
                  </tbody></table>
                </div>
              </details>
              <button type="submit">{{ plan ? '保存并重新试算' : '匹配并试算' }}</button>
            </form>
          </fieldset>
        </template>
      </div>
      <template v-if="plan && !batch?.receipt">
        <div class="intake-review">
          <div class="toolbar">
            <h3>物料核对</h3>
            <label>筛选<select v-model="rowFilter" @change="page = 0">
              <option value="all">所有原行</option><option value="pending">待复核与缺料</option>
              <option value="ready">齐套</option><option value="dnp">不贴装</option>
            </select></label>
          </div>
          <p>{{ readyCount }} 行齐套 · {{ reviewCount }} 行待复核 · {{ shortCount }} 行缺料</p>
          <div class="stock-table">
            <table>
              <thead><tr><th>原行 / 需求</th><th>原料与替代</th><th>数量覆盖</th><th>状态</th></tr></thead>
              <tbody>
                <tr v-for="row in shownRows" :key="row.line">
                  <td>第 {{ row.line }} 行 · {{ row.values.refs || row.values.name || row.values.model || row.values.sku || row.values.catalog_code || '原表' }}
                    <small>{{ row.needed ?? '待填写' }} 件 · {{ row.basis || '不贴装' }}</small>
                    <details><summary>原始单元格</summary><small>{{ row.raw.join(' ｜ ') }}</small></details>
                  </td>
                  <td>{{ row.part ? row.part.sku + ' · ' + row.part.name : (row.status === 'dnp' ? '—' : '待匹配') }}
                    <small v-if="row.approved">已批准 · {{ row.approved }}</small>
                  </td>
                  <td>原料 {{ row.original_covered ?? 0 }}<small>替代 {{ row.substitute_covered ?? 0 }} · 缺 {{ row.gap ?? '待核对' }}</small></td>
                  <td>{{ statuses[row.status] }}<small v-if="row.messages?.length" class="line-warning">{{ row.messages.join('；') }}</small>
                    <button v-if="editable && row.status !== 'dnp'" type="button" class="secondary" @click="editRow(row)">核对第 {{ row.line }} 行</button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-if="rows.length > 30" class="actions intake-links">
            <button type="button" class="secondary" :disabled="page === 0" @click="page--">上一页</button>
            <span>{{ page + 1 }} / {{ Math.ceil(rows.length / 30) }}</span>
            <button type="button" class="secondary" :disabled="(page + 1) * 30 >= rows.length" @click="page++">下一页</button>
          </div>
        </div>
        <div v-if="activeLine && decision && editable" class="intake-review">
          <div class="toolbar"><h3>核对第 {{ activeLine.line }} 行</h3><button type="button" class="secondary" @click="reviewLine = undefined">收起</button></div>
          <p v-if="activeLine.values.value || activeLine.values.footprint">要求 {{ [activeLine.values.value, activeLine.values.footprint].filter(Boolean).join(' · ') }}</p>
          <div class="stock-fields">
            <label>本批需求覆盖值<input type="number" min="0" max="2147483647" step="1" :value="decision.quantity ?? ''" placeholder="留空按原表" @change="changeDecision('quantity', $event)" /></label>
            <label>原料库位<select v-model="decision.location"><option :value="null">按库位名称分配</option>
              <option v-for="location in locations" :key="location.id" :value="location.id">{{ location.name }}</option>
            </select></label>
            <label class="checkbox"><input v-model="decision.verified_unlimited" type="checkbox" />已核对常备散料实物</label>
          </div>
          <details class="intake-links">
            <summary>手动分配原料到各库位</summary>
            <p>填写后按指定库位与件数试算，合计应等于本行的原料领用量。留空恢复自动分配。</p>
            <div class="stock-fields">
              <label v-for="location in locations" :key="location.id">{{ location.name }} 拟领件数
                <input type="number" min="0" max="2147483647" step="1" :value="decision.allocations?.[location.id] ?? ''" @change="allocateAt(location.id, $event)" />
              </label>
            </div>
          </details>
          <form class="stock-search" @submit.prevent="queryParts">
            <label>查找原料或替代料<input v-model.trim="lookup" maxlength="120" /></label>
            <button type="submit" class="secondary">搜索本仓</button>
          </form>
          <ul class="records">
            <li v-for="candidate in lookupResults" :key="candidate.id">
              <span><strong>{{ candidate.sku }} · {{ candidate.name }}</strong>
                <small>{{ [candidate.manufacturer, candidate.model, candidate.footprint, candidate.specs].filter(Boolean).join(' · ') }}</small>
                <small v-if="candidate.match?.evidence?.length">命中 {{ candidate.match.evidence.join('、') }}</small>
                <small v-if="candidate.match?.conflicts?.length" class="line-warning">{{ candidate.match.conflicts.join('、') }}</small>
              </span>
              <div class="actions">
                <button type="button" class="secondary" @click="if (decision.component !== candidate.id) { decision.component = candidate.id; clearApprovals(decision) }">{{ decision.component === candidate.id ? '已选为原料' : '关联原料' }}</button>
                <button type="button" class="secondary" @click="if (decision.substitute !== candidate.id) { decision.substitute = candidate.id; clearApprovals(decision) }">{{ decision.substitute === candidate.id ? '已选替代' : '选为替代' }}</button>
              </div>
            </li>
          </ul>
          <div class="actions">
            <button v-if="decision.component" type="button" class="secondary" @click="decision.component = null">取消人工关联</button>
            <button v-if="decision.substitute" type="button" class="secondary" @click="decision.substitute = null; decision.substitute_quantity = 0; decision.substitute_note = ''">取消替代</button>
            <button type="button" class="secondary" @click="showNew = !showNew">新建并关联定制件</button>
            <a :href="market(lookup || activeLine.values.catalog_code || activeLine.values.name || '')" target="_blank" rel="noopener noreferrer">查立创商城</a>
          </div>
          <form v-if="showNew" class="stock-fields" @submit.prevent="run(createAndLink)">
            <label>元件名称<input v-model.trim="newFields.name" maxlength="120" required /></label>
            <label>仓内料号<input v-model.trim="newFields.sku" maxlength="80" placeholder="留空自动生成" /></label>
            <label>图号与版本<input v-model.trim="newFields.drawing" maxlength="160" /></label>
            <label>补货渠道<input v-model.trim="newFields.supplier" maxlength="200" /></label>
            <div><button type="submit">建档并关联</button></div>
          </form>
          <div v-if="decision.substitute" class="stock-fields">
            <label>本批批准替代件数<input type="number" min="0" max="2147483647" step="1" :value="decision.substitute_quantity" @change="changeDecision('substitute_quantity', $event)" /></label>
            <label>批准依据<input v-model.trim="decision.substitute_note" maxlength="300" placeholder="核对电气与机械约束，记录依据" /></label>
          </div>
          <div class="stock-fields">
            <label>采购 C 编号<input v-model.trim="decision.catalog_code" maxlength="32" /></label>
            <label>采购商品链接<input v-model.trim="decision.catalog_url" maxlength="500" /></label>
            <label>商城起订量<input type="number" min="1" max="2147483647" step="1" :value="decision.purchase?.minimum ?? ''" @change="changeStoreTerm('minimum', $event)" /></label>
            <label>商城包装倍数<input type="number" min="1" max="2147483647" step="1" :value="decision.purchase?.multiple ?? ''" @change="changeStoreTerm('multiple', $event)" /></label>
            <label>商城在售量<input type="number" min="0" max="2147483647" step="1" :value="decision.purchase?.store_stock ?? ''" @change="changeStoreTerm('store_stock', $event)" /></label>
            <div><button type="button" @click="run(savePlan)">保存核对并试算</button></div>
          </div>
        </div>
        <div v-if="plan.purchase.length" class="intake-review">
          <div class="toolbar"><h3>采购清单</h3><button class="secondary" type="button" :disabled="!fresh" @click="exportPurchase">导出采购 CSV</button></div>
          <ul class="records">
            <li v-for="item in plan.purchase" :key="item.sku + item.lines.join('-')">
              <span><strong>{{ item.name }} {{ item.sku }} {{ item.catalog_code }}</strong>
                <small>需求 {{ item.needed }} · 已有覆盖 {{ item.covered }} · 缺 {{ item.gap }} 件 · 原行 {{ item.lines.join('、') }}</small>
                <small>建议购买 {{ item.suggested ?? item.gap }} 件<template v-if="item.store?.store_stock != null"> · 商城在售 {{ item.store.store_stock }} 件</template>
                  <template v-if="item.store?.updated"> · 人工核实 {{ new Date(item.store.updated * 1000).toLocaleString() }}</template></small>
                <small v-if="item.drawing || item.supplier">{{ [item.drawing, item.supplier].filter(Boolean).join(' · ') }}</small>
              </span>
              <a :href="item.catalog_url || market(item.query)" target="_blank" rel="noopener noreferrer">{{ item.catalog_url ? '查看商品' : '查立创商城' }}</a>
            </li>
          </ul>
        </div>
      </template>
      <div v-if="allocations.length || batch?.receipt" class="intake-review bom-pick">
        <div class="toolbar">
          <h3>{{ batch?.receipt ? batch.receipt.number : '拟领料清单' }} · {{ warehouseName }}{{ batch?.reversal ? ' · 已撤销' : '' }}</h3>
          <button class="secondary" type="button" @click="windowPrint">打印库位清单</button>
        </div>
        <div class="stock-table">
          <table>
            <thead><tr><th>库位</th><th>元件</th><th>来源</th><th>拟领 / 余额</th></tr></thead>
            <tbody><tr v-for="(item, index) in allocations" :key="index">
              <td>{{ item.location_name }}</td><td>{{ item.sku }} · {{ item.name }}</td>
              <td>第 {{ item.line }} 行 · {{ item.substitute ? '批准替代' : '原料' }}</td>
              <td>{{ item.quantity }} 件 · {{ item.before ?? '♾️' }} → {{ item.after ?? '♾️' }}</td>
            </tr></tbody>
          </table>
        </div>
        <p v-if="plan && !fresh" class="line-warning">资料已修改，请重新试算。</p>
        <p v-else-if="plan && !plan.ready">请先核对待处理行并补齐物料。</p>
        <button v-if="editable && plan" type="button" :disabled="!fresh || !plan.ready" @click="run(postIssue)">确认领料</button>
        <button v-if="editable && batch?.receipt && !batch.reversal" type="button" class="secondary" @click="run(reverse)">撤销领料</button>
      </div>
    </fieldset>
  </section>
</template>
