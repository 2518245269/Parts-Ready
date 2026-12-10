<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import LcscPanel from './LcscPanel.vue'
import type { LcscProduct } from './lcscProduct'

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
}
type Posted = { receipt: string; name: string; component: string; quantity: number; location_name: string }
type Draft = { id: string; version: number; state: 'open' | 'closed' | 'cancelled'; rows: Row[]; completed: Record<number, Posted> }
type DraftSummary = Pick<Draft, 'id' | 'version' | 'state'> & { updated: number }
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
type SavedPreview = { draft: Draft; preview: Preview }
type Receipt = { receipt: string; total: number; username: string; allocations: (Group['allocations'][number] & { component: Part; movement: number })[] }

const props = defineProps<{ warehouse: number; warehouseName: string; editable: boolean; initialSku: string; request: Request }>()
const base = `/warehouses/${props.warehouse}/intake-drafts`
const locations = ref<Location[]>([])
const drafts = ref<DraftSummary[]>([])
const draft = ref<Draft>()
const rows = ref<Row[]>([])
const defaultLocation = ref<number | ''>('')
const chosenDraft = ref('')
const mode = ref<'single' | 'batch'>('single')
const paste = ref('')
const notice = ref('')
const error = ref('')
const busy = ref(false)
const preview = ref<Preview>()
const receipt = ref<Receipt>()
const live = ref<{ items: Candidate[]; count: number }>({ items: [], count: 0 })
const previewPayload = ref('')
const receiptKeys = new Map<string, string>()
const editableDraft = computed(() => props.editable && (!draft.value || draft.value.state === 'open'))
const payload = computed(() => JSON.stringify(rows.value.map(row => ({
  ...row,
  quantity: typeof row.quantity === 'number' && row.quantity > 0 ? row.quantity : null,
  location: row.location || null,
  component: row.component || null,
  new_part: row.new_part && { ...row.new_part, catalog_code: row.new_part.catalog_code || null },
}))))
const fresh = computed(() => preview.value && payload.value === previewPayload.value)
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

async function loadDrafts() {
  drafts.value = await props.request<DraftSummary[]>(base)
}

function start() {
  draft.value = undefined
  chosenDraft.value = ''
  rows.value = [blank(1)]
  preview.value = undefined
  previewPayload.value = ''
  receipt.value = undefined
  paste.value = ''
}

onMounted(() => run(async () => {
  const [updated] = await Promise.all([
    props.request<Location[]>(`/warehouses/${props.warehouse}/locations`), loadDrafts(),
  ])
  locations.value = updated
  if (locations.value.length === 1) defaultLocation.value = locations.value[0].id
  start()
  if (props.initialSku) rows.value[0].description = props.initialSku
}))

function applyDraft(updated: Draft) {
  draft.value = updated
  chosenDraft.value = updated.id
  rows.value = updated.rows.map(row => ({
    ...row, quantity: row.quantity ?? '', location: row.location ?? '', component: row.component ?? '',
  }))
}

function openSaved() {
  const target = chosenDraft.value
  if (!target) return
  void run(async () => {
    applyDraft(await props.request<Draft>(`${base}/${target}`))
    mode.value = 'batch'
    receipt.value = undefined
    preview.value = undefined
    if (editableDraft.value) await savePreview()
  })
}

function nextLine() {
  return Math.max(0, ...rows.value.map(row => row.line)) + 1
}

function changeMode(value: 'single' | 'batch') {
  if (rows.value.length > 1 && value === 'single') start()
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
  if (!defaultLocation.value) return
  for (const row of pendingRows.value) {
    if (!row.location && !row.location_text) row.location = defaultLocation.value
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
    !item.catalog_url && !item.product && !item.quantity && !item.raw_quantity
}

const marketCapacity = computed(() => 250 - rows.value.length + pendingRows.value.filter(blankProductRow).length)

function addProducts(items: { product: LcscProduct; quantity: number | '' }[]) {
  if (items.length > marketCapacity.value) {
    error.value = '草稿最多 250 行，请减少选料数量或另开草稿'
    return
  }
  for (const { product, quantity } of items) {
    let row = pendingRows.value.find(blankProductRow)
    if (!row) {
      rows.value.push(blank(nextLine()))
      row = rows.value[rows.value.length - 1]
    }
    const { catalog_code, catalog_url, ...fields } = product
    Object.assign(row, {
      description: fields.name || fields.model || catalog_code,
      catalog_code, catalog_url, product: fields, quantity, deferred: false,
    })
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

function shiftQuantity(row: Row, change: number) {
  row.quantity = Math.max(0, Math.min(2147483647, Number(row.quantity) + change)) || ''
}

async function savePreview() {
  if (!rows.value.length) throw new Error('请先添加来料行')
  if (pendingRows.value.some(row => row.quantity && (!Number.isInteger(row.quantity) || row.quantity < 1 || row.quantity > 2147483647))) {
    throw new Error('实收件数必须为 1 至 2147483647 的整数')
  }
  if (!draft.value) draft.value = { id: crypto.randomUUID(), version: 0, state: 'open', rows: [], completed: {} }
  const current = draft.value
  const saved = await props.request<SavedPreview>(`${base}/${current.id}`, 'POST', {
    version: current.version, rows: JSON.parse(payload.value),
  })
  applyDraft(saved.draft)
  preview.value = saved.preview
  previewPayload.value = payload.value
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

watch(payload, (_, __, onCleanup) => {
  if (!preview.value || fresh.value || busy.value || !editableDraft.value ||
    pendingRows.value.some(row => !/^(?:C\d+)?$/i.test(row.catalog_code) || (row.new_part && !row.new_part.name))) return
  const timer = window.setTimeout(() => run(savePreview), 500)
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
  if (!draft.value?.version) return start()
  if (!window.confirm('放弃这份草稿尚未入账的来料？')) return
  applyDraft(await props.request<Draft>(`${base}/${draft.value.id}/cancel`, 'POST', { version: draft.value.version }))
  preview.value = undefined
  notice.value = '未入账的来料已放弃'
  await loadDrafts()
}
</script>

<template>
  <section class="intake">
    <div class="toolbar"><h2>到货入库</h2><small>{{ warehouseName }}</small></div>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <p v-if="error" class="notice error" role="alert">{{ error }}</p>
    <fieldset :disabled="busy">
      <div class="stock-search">
        <label>入库草稿<select v-model="chosenDraft">
          <option value="">选择已保存草稿</option>
          <option v-for="item in drafts" :key="item.id" :value="item.id">
            {{ item.state === 'open' ? '待处理' : '已结束' }} · {{ new Date(item.updated * 1000).toLocaleString() }} · {{ item.id.slice(0, 8) }}
          </option>
          <option v-if="draft && !drafts.some(item => item.id === draft?.id)" :value="draft.id">当前草稿</option>
        </select></label>
        <button type="button" class="secondary" :disabled="!chosenDraft" @click="openSaved">打开</button>
        <button v-if="editable" type="button" class="secondary" @click="start">新草稿</button>
      </div>
      <template v-if="editableDraft">
        <LcscPanel :capacity="marketCapacity" @add="addProduct" @batch="addProducts" />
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
                  <button type="button" class="secondary" @click="rows = rows.filter(item => item.line !== row.line)">移除</button>
                </div>
              </div>
              <div class="stock-fields">
                <label>标识或描述<input v-model.trim="row.description" maxlength="300" placeholder="例如 排针 弯，或 R-017" @input="editDescription(row)" @keyup.enter="run(savePreview)" /></label>
                <label>实收件数
                  <span class="quantity-step">
                    <button v-if="mode === 'single'" type="button" class="secondary" aria-label="减少一件" @click="shiftQuantity(row, -1)">−</button>
                    <input v-model.number="row.quantity" type="number" min="1" max="2147483647" step="1" />
                    <button v-if="mode === 'single'" type="button" class="secondary" aria-label="增加一件" @click="shiftQuantity(row, 1)">＋</button>
                  </span>
                </label>
                <label>库位<select v-model="row.location" @change="row.location_text = ''">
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
