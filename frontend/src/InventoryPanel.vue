<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'

type Page<T> = { items: T[]; next: number | null }
type Location = { id: number; name: string }
type Balance = Location & { quantity: number }
type ComponentFields = {
  sku: string; name: string; kind: 'standard' | 'custom'; catalog_code: string
  manufacturer: string; model: string; footprint: string; specs: string; drawing: string; supplier: string
  aliases: string; catalog_url: string; datasheet_url: string
}
type Component = Omit<ComponentFields, 'catalog_code'> & {
  id: number; catalog_code: string | null; quantity: number; match?: { evidence: string[]; unknown: string[] }
  unlimited: number; archived: number; alerts: number; threshold: number | null
  locations?: { name: string; quantity: number }[]
}
type AlertData = { default_threshold: number; items: (Component & { status: string; effective_threshold: number; locations: Balance[] })[] }
type Movement = {
  id: number; delta: number; balance: number; occurred_at: number; username: string; sku: string
  component_name: string; location_name: string; reason: string; reference: string
  operation: string; counted: number
}
const props = defineProps<{
  warehouse: number
  editable: boolean
  owner: boolean
  request: <T>(path: string, method?: string, payload?: unknown) => Promise<T>
}>()
const emit = defineEmits<{ quickReceipt: [sku: string] }>()
const path = computed(() => `/warehouses/${props.warehouse}`)
const items = ref<Component[]>([])
const locations = ref<Location[]>([])
const balances = ref<Balance[]>([])
const movements = ref<Movement[]>([])
const focused = ref<Component>()
const componentCursor = ref<number | null>(null)
const movementCursor = ref<number | null>(null)
const search = ref('')
const appliedSearch = ref('')
const locationName = ref('')
const pending = ref(false)
const notice = ref('')
const error = ref('')
const blankComponent: ComponentFields = { sku: '', name: '', kind: 'standard', catalog_code: '', manufacturer: '',
  model: '', footprint: '', specs: '', drawing: '', supplier: '', aliases: '', catalog_url: '', datasheet_url: '' }
const componentForm = ref<ComponentFields>({ ...blankComponent })
const editing = ref<number>()
const editorOpen = ref(false)
const archived = ref(false)
const alerts = ref<AlertData>({ default_threshold: 0, items: [] })
const alertFilter = ref<'all' | 'empty' | 'low'>('all')
const defaultThreshold = ref(0)
const componentThreshold = ref<number | ''>('')
const componentAlerts = ref(true)
const operation = ref<'issue' | 'count' | 'transfer'>('issue')
const selectedLocation = ref<number | ''>('')
const transferTo = ref<number | ''>('')
const quantity = ref<number | ''>('')
const reason = ref('')
const reference = ref('')
let lastAttempt: { payload: string; key: string } | undefined
let searchRequest = 0
const modeCounts = ref<Record<number, number | ''>>({})
const modeReview = ref(false)
const partOnly = ref(false)
const visibleAlerts = computed(() => alerts.value.items.filter(item => alertFilter.value === 'all' || item.status === alertFilter.value))

async function run(action: () => Promise<void>) {
  if (pending.value) return
  pending.value = true
  error.value = ''
  notice.value = ''
  try {
    await action()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '操作失败'
  } finally {
    pending.value = false
  }
}

async function loadComponents(after = 0) {
  const nonce = ++searchRequest
  const params = new URLSearchParams({ q: appliedSearch.value, after: String(after), archived: String(archived.value) })
  const page = await props.request<Page<Component>>(`${path.value}/components?${params}`)
  if (nonce !== searchRequest) return
  items.value = after ? [...items.value, ...page.items] : page.items
  componentCursor.value = page.next
}

async function loadMovements(before?: number) {
  const query = new URLSearchParams()
  if (before) query.set('before', String(before))
  if (partOnly.value && focused.value) query.set('component', String(focused.value.id))
  const page = await props.request<Page<Movement>>(`${path.value}/stock-movements?${query}`)
  movements.value = before ? [...movements.value, ...page.items] : page.items
  movementCursor.value = page.next
}

async function loadLocations() {
  locations.value = await props.request<Location[]>(`${path.value}/locations`)
}

async function loadAlerts() {
  alerts.value = await props.request<AlertData>(`${path.value}/stock-alerts`)
  defaultThreshold.value = alerts.value.default_threshold
}

async function loadBalances(component: Component) {
  balances.value = await props.request<Balance[]>(`${path.value}/components/${component.id}/balances`)
}

async function refresh() {
  const component = focused.value
  await Promise.all([loadComponents(), loadLocations(), loadMovements(), loadAlerts(), component && loadBalances(component)])
}

onMounted(() => run(refresh))

async function findComponents() {
  appliedSearch.value = search.value
  try {
    await loadComponents()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '搜索失败'
  }
}
watch(search, (_, __, onCleanup) => {
  ++searchRequest
  const timer = window.setTimeout(findComponents, 200)
  onCleanup(() => window.clearTimeout(timer))
})

function openComponent(component: Component) {
  void run(async () => {
    await loadBalances(component)
    focused.value = component
    componentThreshold.value = component.threshold ?? ''
    componentAlerts.value = Boolean(component.alerts)
    modeReview.value = false
    operation.value = 'issue'
    quantity.value = ''
    selectedLocation.value = locations.value.length === 1 ? locations.value[0].id : ''
    if (partOnly.value) await loadMovements()
  })
}

function addLocation() {
  void run(async () => {
    const location = await props.request<Location>(`${path.value}/locations`, 'POST', { name: locationName.value })
    locationName.value = ''
    selectedLocation.value = location.id
    notice.value = '库位已添加'
    await loadLocations()
  })
}

function addComponent() {
  void run(async () => {
    const form = componentForm.value
    const id = editing.value
    const created = await props.request<Component>(`${path.value}/components${id ? '/' + id : ''}`, id ? 'PATCH' : 'POST', {
      ...form, catalog_code: form.catalog_code || null,
    })
    componentForm.value = { ...blankComponent }
    editing.value = undefined
    editorOpen.value = false
    notice.value = id ? '档案已更新' : '元件已建档'
    focused.value = { ...created, quantity: created.quantity ?? focused.value?.quantity ?? 0 }
    componentThreshold.value = created.threshold ?? ''
    componentAlerts.value = Boolean(created.alerts)
    await loadBalances(created)
    quantity.value = ''
    selectedLocation.value = locations.value.length === 1 ? locations.value[0].id : ''
    await Promise.all([loadComponents(), loadAlerts()])
  })
}

function editComponent(part: Component) {
  editing.value = part.id
  componentForm.value = { ...blankComponent }
  for (const key of Object.keys(blankComponent) as (keyof ComponentFields)[]) {
    Object.assign(componentForm.value, { [key]: part[key] ?? '' })
  }
  editorOpen.value = true
  void nextTick(() => document.getElementById('component-editor')?.scrollIntoView({ block: 'nearest' }))
}

function operationKey(payload: unknown) {
  const serialized = JSON.stringify(payload)
  if (lastAttempt?.payload !== serialized) lastAttempt = { payload: serialized, key: crypto.randomUUID() }
  return lastAttempt.key
}

function postMovement() {
  const component = focused.value
  if (!component || !selectedLocation.value || quantity.value === '') return
  void run(async () => {
    const location = selectedLocation.value
    const mode = operation.value
    const endpoint = mode === 'issue' ? `${path.value}/stock-movements` : `${path.value}/components/${component.id}/${mode}`
    const payload = mode === 'issue'
      ? { component: component.id, location, operation: mode, quantity: quantity.value, reason: reason.value, reference: reference.value }
      : mode === 'transfer' ? { source: location, destination: transferTo.value, quantity: quantity.value }
        : { location, expected: balances.value.find(balance => balance.id === location)?.quantity ?? 0, quantity: quantity.value }
    const result = await props.request<{ id?: number; balance?: number; reference?: string }>(endpoint, 'POST', {
      ...payload, operation_key: operationKey([endpoint, payload]),
    })
    lastAttempt = undefined
    quantity.value = ''
    reason.value = ''
    reference.value = ''
    notice.value = result.reference ? `库位移动已入账 · ${result.reference}`
      : result.id ? `已入账 · 流水 #${result.id} · 库位余额 ${component.unlimited ? '♾️' : result.balance + ' 件'}`
        : `盘点完成 · 库位余额 ${result.balance} 件`
    await Promise.all([loadComponents(), loadBalances(component), loadMovements(), loadAlerts()])
  })
}

function saveAlertSettings() {
  if (!focused.value) return
  const component = focused.value
  void run(async () => {
    await props.request(`${path.value}/components/${component.id}/alerts`, 'PATCH', {
      threshold: componentThreshold.value === '' ? null : componentThreshold.value, alerts: componentAlerts.value,
    })
    await loadAlerts()
    notice.value = '元件提醒设置已保存'
  })
}

function saveWarehouseSettings() {
  void run(async () => {
    await props.request(`${path.value}/stock-settings`, 'PATCH', { default_threshold: defaultThreshold.value })
    await loadAlerts()
    notice.value = '仓库默认阈值已保存'
  })
}

function lifecycle(action: 'archive' | 'delete') {
  const component = focused.value
  if (!component) return
  if (action === 'delete' && !window.confirm(`删除 ${component.sku} 的档案？`)) return
  void run(async () => {
    const route = `${path.value}/components/${component.id}`
    if (action === 'delete') {
      await props.request(route, 'DELETE')
      focused.value = undefined
    } else {
      await props.request(route + '/archive', 'PATCH', { archived: !component.archived })
      focused.value = undefined
    }
    notice.value = action === 'delete' ? '元件已删除' : component.archived ? '元件已恢复' : '元件已归档'
    await Promise.all([loadComponents(), loadAlerts(), loadMovements()])
  })
}

function saveMode() {
  const component = focused.value
  if (!component) return
  void run(async () => {
    const endpoint = `${path.value}/components/${component.id}/count-mode`
    const counts = Object.entries(modeCounts.value).flatMap(([id, amount]) =>
      amount !== '' ? [{ location: Number(id), quantity: amount }] : [])
    const payload = component.unlimited ? { mode: 'counted', counts } : { mode: 'unlimited' }
    const result = await props.request<{ unlimited: boolean }>(endpoint, 'POST', {
      ...payload, operation_key: operationKey([endpoint, payload]),
    })
    lastAttempt = undefined
    component.unlimited = Number(result.unlimited)
    modeReview.value = false
    operation.value = 'issue'
    notice.value = result.unlimited ? '已切换为 ♾️ 常备散料' : '已按实盘结果恢复计数'
    await refresh()
  })
}

function movementLabel(entry: Movement) {
  const labels: Record<string, string> = {
    count: '盘点', transfer: '移库', bom: 'BOM 领料', reversal: '撤销领料', receipt: '入库', issue: '领用',
  }
  return labels[entry.operation] || (entry.delta > 0 ? '入库' : '领用')
}
</script>

<template>
  <p v-if="notice" class="notice" role="status">{{ notice }}</p>
  <p v-if="error" class="notice error" role="alert">{{ error }}</p>
  <fieldset :disabled="pending">
    <section>
      <details>
        <summary>告罄元件（{{ alerts.items.length }} 种）</summary>
        <div class="stock-fields">
          <label>筛选<select v-model="alertFilter"><option value="all">全部</option><option value="empty">已用完</option><option value="low">低库存</option></select></label>
        </div>
        <p v-if="!visibleAlerts.length">当前筛选没有告罄元件</p>
        <ul v-else class="records">
          <li v-for="part in visibleAlerts" :key="part.id">
            <span><strong>{{ part.name }} · {{ part.sku }}</strong>
              <small>{{ part.status === 'empty' ? '已用完' : '低库存' }} · 余 {{ part.quantity }} 件 · 阈值 {{ part.effective_threshold }} 件</small>
              <small v-if="part.locations.length">{{ part.locations.map(location => `${location.name} ${location.quantity} 件`).join('、') }}</small>
            </span>
            <div class="actions">
              <button type="button" class="secondary" @click="openComponent(part)">查看元件</button>
              <button v-if="editable" type="button" class="secondary" @click="emit('quickReceipt', part.sku)">补货入库</button>
            </div>
          </li>
        </ul>
        <form v-if="owner" class="stock-search" @submit.prevent="saveWarehouseSettings">
          <label>本仓默认阈值<input v-model.number="defaultThreshold" type="number" min="0" max="2147483647" step="1" required /></label>
          <button type="submit" class="secondary">保存默认阈值</button>
        </form>
      </details>
    </section>
    <section>
      <div class="toolbar">
        <h2>元件库</h2>
        <div class="actions">
          <button type="button" class="secondary" @click="archived = !archived; findComponents()">{{ archived ? '查看在用元件' : '查看归档' }}</button>
          <button type="button" class="secondary" @click="run(refresh)">刷新库存</button>
        </div>
      </div>
      <form class="stock-search" @submit.prevent="findComponents">
        <label>搜索元件<input v-model.trim="search" maxlength="120" placeholder="名称、料号、型号、C 编号或参数" /></label>
        <button type="submit">搜索</button>
      </form>
      <p v-if="!items.length && !pending">{{ appliedSearch ? '没有匹配的元件' : archived ? '暂无已归档元件' : '此仓库暂无元件' }}</p>
      <ul v-else class="records">
        <li v-for="item in items" :key="item.id">
          <div><strong>{{ item.name }}</strong><small>{{ [item.sku, item.manufacturer, item.model, item.footprint].filter(Boolean).join(' · ') }}</small>
            <small v-if="item.match?.evidence.length">命中 {{ item.match.evidence.join('、') }}</small>
            <small v-if="item.match?.unknown.length">待核对 {{ item.match.unknown.join('、') }}</small>
            <small v-if="item.locations?.length">{{ item.locations.map(location => location.name + ' ' + (item.unlimited ? '♾️' : location.quantity + ' 件')).join('、') }}</small>
          </div>
          <div class="actions">
            <span>{{ item.unlimited ? '♾️ 常备散料' : item.quantity + ' 件' }}</span>
            <button type="button" class="secondary" :aria-label="'查看 ' + item.sku" @click="openComponent(item)">查看</button>
            <button v-if="editable && !item.archived" type="button" class="secondary" @click="emit('quickReceipt', item.sku)">快加入库</button>
          </div>
        </li>
      </ul>
      <button v-if="componentCursor !== null" type="button" class="secondary"
        @click="run(() => loadComponents(componentCursor ?? 0))">加载更多元件</button>
    </section>

    <section v-if="editable">
      <details id="component-editor" :open="editorOpen" @toggle="editorOpen = ($event.target as HTMLDetailsElement).open">
        <summary>{{ editing ? '编辑元件资料' : '新建元件' }}</summary>
        <form class="stock-fields" @submit.prevent="addComponent">
          <label>元件名称<input v-model.trim="componentForm.name" required maxlength="120" /></label>
          <label>仓内料号<input v-model.trim="componentForm.sku" maxlength="80" placeholder="留空自动生成" /></label>
          <label>元件类型<select v-model="componentForm.kind"><option value="standard">标准件</option><option value="custom">定制件</option></select></label>
          <label>商城 C 编号<input v-model.trim="componentForm.catalog_code" pattern="[Cc][0-9]+" maxlength="32" /></label>
          <label>品牌或厂家<input v-model.trim="componentForm.manufacturer" maxlength="120" /></label>
          <label>制造商料号<input v-model.trim="componentForm.model" maxlength="160" /></label>
          <label>封装或尺寸<input v-model.trim="componentForm.footprint" maxlength="80" /></label>
          <label>主要规格<input v-model.trim="componentForm.specs" maxlength="300" /></label>
          <label>别名<input v-model.trim="componentForm.aliases" maxlength="300" /></label>
          <label>立创商品链接<input v-model.trim="componentForm.catalog_url" type="url" maxlength="500" /></label>
          <label>数据手册链接<input v-model.trim="componentForm.datasheet_url" type="url" maxlength="500" /></label>
          <label v-if="componentForm.kind === 'custom'">图号及版本<input v-model.trim="componentForm.drawing" maxlength="160" /></label>
          <label v-if="componentForm.kind === 'custom'">补货渠道<input v-model.trim="componentForm.supplier" maxlength="200" /></label>
          <div class="actions">
            <button type="submit">保存元件</button>
            <button v-if="editing" type="button" class="secondary" @click="editing = undefined; componentForm = { ...blankComponent }; editorOpen = false">取消编辑</button>
          </div>
        </form>
      </details>
    </section>

    <section>
      <h2>库位</h2>
      <ul v-if="locations.length" class="stock-locations"><li v-for="location in locations" :key="location.id">{{ location.name }}</li></ul>
      <p v-else>此仓库暂无库位</p>
      <form v-if="editable" class="stock-search" @submit.prevent="addLocation">
        <label>库位名称<input v-model.trim="locationName" required maxlength="80" placeholder="例如 A柜-03抽-02格" /></label>
        <button type="submit">添加库位</button>
      </form>
    </section>

    <section v-if="focused">
      <h2>{{ focused.name }} · {{ focused.sku }}</h2>
      <p v-if="focused.catalog_code || focused.manufacturer || focused.model || focused.footprint || focused.specs">
        {{ [focused.catalog_code, focused.manufacturer, focused.model, focused.footprint, focused.specs].filter(Boolean).join(' · ') }}
      </p>
      <p v-if="focused.kind === 'custom'">{{ ['定制件', focused.drawing, focused.supplier].filter(Boolean).join(' · ') }}</p>
      <p v-if="focused.aliases">别名 {{ focused.aliases }}</p>
      <div v-if="focused.catalog_url || focused.datasheet_url" class="actions intake-links">
        <a v-if="focused.catalog_url" :href="focused.catalog_url" target="_blank" rel="noopener noreferrer">立创商品页</a>
        <a v-if="focused.datasheet_url" :href="focused.datasheet_url" target="_blank" rel="noopener noreferrer">数据手册</a>
      </div>
      <div v-if="editable" class="actions intake-links">
        <button v-if="!focused.archived" type="button" @click="emit('quickReceipt', focused.sku)">快加入库</button>
        <button type="button" class="secondary" @click="editComponent(focused)">编辑档案</button>
        <button type="button" class="secondary" @click="lifecycle('archive')">{{ focused.archived ? '恢复档案' : '归档' }}</button>
        <button type="button" class="secondary" @click="lifecycle('delete')">删除误建档案</button>
      </div>
      <h3>各库位余额</h3>
      <ul v-if="balances.length" class="records">
        <li v-for="balance in balances" :key="balance.id"><span>{{ balance.name }}</span><strong>{{ focused.unlimited ? '♾️' : balance.quantity + ' 件' }}</strong></li>
      </ul>
      <p v-if="focused.unlimited">♾️ 常备散料，余量需核对实物。</p>
      <p v-else-if="!balances.length">当前库存 0 件</p>
      <form v-if="editable && !focused.archived && locations.length" class="stock-fields" @submit.prevent="postMovement">
        <label>库存操作<select v-model="operation">
          <option value="issue">领用</option><option v-if="!focused.unlimited" value="count">盘点</option><option value="transfer">移动库位</option>
        </select></label>
        <label>选择库位<select v-model="selectedLocation" required>
          <option value="" disabled>请选择</option>
          <option v-for="location in locations" :key="location.id" :value="location.id">
            {{ location.name }}（{{ focused.unlimited ? '♾️' : (balances.find(b => b.id === location.id)?.quantity ?? 0) + ' 件' }}）
          </option>
        </select></label>
        <label v-if="operation === 'transfer'">转入库位<select v-model="transferTo" required>
          <option value="" disabled>请选择</option>
          <option v-for="location in locations.filter(item => item.id !== selectedLocation)" :key="location.id" :value="location.id">{{ location.name }}</option>
        </select></label>
        <label>{{ operation === 'count' ? '实盘总数（件）' : '数量（件）' }}<input v-model.number="quantity" type="number" :min="operation === 'count' ? 0 : 1" max="2147483647" step="1" required /></label>
        <label v-if="operation === 'issue'">操作原因<input v-model.trim="reason" required maxlength="200" /></label>
        <label v-if="operation === 'issue'">关联单号<input v-model.trim="reference" maxlength="120" /></label>
        <div><button type="submit">{{ operation === 'count' ? '确认盘点' : operation === 'transfer' ? '确认移动' : '确认领用' }}</button></div>
      </form>
      <p v-else-if="editable && !focused.archived">请先添加库位，再办理库存操作。</p>
      <details v-if="editable" class="intake-links">
        <summary>计数与告罄设置</summary>
        <form class="stock-fields" @submit.prevent="saveAlertSettings">
          <label class="checkbox"><input v-model="componentAlerts" type="checkbox" />提醒此元件</label>
          <label>单料阈值<input v-model.number="componentThreshold" type="number" min="0" max="2147483647" step="1" placeholder="留空沿用本仓阈值" /></label>
          <div><button type="submit" class="secondary">保存提醒设置</button></div>
        </form>
        <button v-if="!focused.archived && !focused.unlimited" type="button" class="secondary" @click="modeCounts = {}; saveMode()">切为 ♾️ 常备散料</button>
        <button v-if="!focused.archived && focused.unlimited && !modeReview" type="button" class="secondary" @click="modeCounts = {}; modeReview = true">实盘并恢复计数</button>
        <form v-if="modeReview" class="stock-fields" @submit.prevent="saveMode">
          <label v-for="location in locations" :key="location.id">{{ location.name }} 实盘件数
            <input v-model.number="modeCounts[location.id]" type="number" min="0" max="2147483647" step="1" :required="balances.some(balance => balance.id === location.id)" />
          </label>
          <div class="actions"><button type="submit">确认恢复计数</button><button type="button" class="secondary" @click="modeReview = false">取消</button></div>
        </form>
      </details>
    </section>

    <section>
      <div class="toolbar"><h2>库存流水</h2>
        <label v-if="focused" class="checkbox"><input v-model="partOnly" type="checkbox" @change="run(() => loadMovements())" />仅看 {{ focused.sku }}</label>
      </div>
      <p v-if="!movements.length">暂无库存变更</p>
      <div v-else class="stock-table">
        <table>
          <thead><tr><th>时间 / 操作者</th><th>元件 / 库位</th><th>变动 / 余额</th><th>原因 / 单号</th></tr></thead>
          <tbody>
            <tr v-for="entry in movements" :key="entry.id">
              <td>{{ new Date(entry.occurred_at * 1000).toLocaleString() }}<small>{{ entry.username }}</small></td>
              <td>{{ entry.component_name }}<small>{{ entry.sku }} · {{ entry.location_name }}</small></td>
              <td>{{ movementLabel(entry) }} {{ entry.delta > 0 ? '+' : '' }}{{ entry.delta }} 件<small>余额 {{ entry.counted ? entry.balance + ' 件' : '♾️ · 未核实余量' }}</small></td>
              <td>{{ entry.reason }}<small>#{{ entry.id }}<template v-if="entry.reference"> · {{ entry.reference }}</template></small></td>
            </tr>
          </tbody>
        </table>
      </div>
      <button v-if="movementCursor !== null" class="secondary" type="button"
        @click="run(() => loadMovements(movementCursor ?? undefined))">加载更早流水</button>
    </section>
  </fieldset>
</template>
