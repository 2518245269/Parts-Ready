<script setup lang="ts">
import { computed, ref } from 'vue'
import BuildCheck from './BuildCheck.vue'
import InventoryPanel from './InventoryPanel.vue'
import IntakePanel from './IntakePanel.vue'
import BomPanel from './BomPanel.vue'
import UpdatePanel from './UpdatePanel.vue'

type Role = 'owner' | 'editor' | 'reader'
type Warehouse = { id: number; name: string; role: Role }
type Member = { id: number; username: string; role: Role }
type Invite = { code: string; role: Role; expires: number }
type Session = { token: string; username: string }

const roles = { owner: '所有者', editor: '可编辑成员', reader: '只读成员' }
const windows = location.hostname === 'inventory.localhost'
const development = (window as Window & { inventoryDevelopment?: { current: number; previous: number } }).inventoryDevelopment
const bundled = 'http://127.0.0.1:8766'
const previous = 'http://127.0.0.1:8765'
const localCurrent = development ? `http://127.0.0.1:${development.current}` : bundled
const localPrevious = development ? `http://127.0.0.1:${development.previous}` : previous
const defaultApiOrigin = import.meta.env.VITE_INVENTORY_API_ORIGIN || (windows ? localCurrent : previous)
const savedOrigin = localStorage.getItem('inventory.api-origin')
const apiOrigin = ref(windows && [bundled, 'http://127.0.0.1:8767', 'http://127.0.0.1:8769', localCurrent].includes(savedOrigin || '') ? localCurrent
  : windows && [previous, 'http://127.0.0.1:8768', 'http://127.0.0.1:8770', localPrevious].includes(savedOrigin || '') ? localPrevious
    : savedOrigin || defaultApiOrigin)
const serviceSettings = ref(false)
const serverInput = ref(apiOrigin.value)
const serverError = ref('')
const session = ref<Session>()
const username = ref('')
const password = ref('')
const busy = ref(false)
const status = ref('')
const error = ref(false)
const diagnostic = ref(false)
const updateSettings = ref(false)
const registration = ref(false)
const warehouses = ref<Warehouse[]>([])
const selected = ref<Warehouse>()
const warehouseTab = ref<'inventory' | 'intake' | 'members' | 'bom'>('inventory')
const intakeSku = ref('')
const members = ref<Member[]>([])
const invites = ref<Invite[]>([])
const warehouseName = ref('')
const inviteCode = ref('')
const inviteRole = ref<'editor' | 'reader'>('editor')
const inviteHours = ref(24)
const preview = ref<Warehouse>()
const selectedPath = computed(() => `/warehouses/${selected.value?.id}`)
const serviceName = computed(() => !windows ? apiOrigin.value : apiOrigin.value === localPrevious ? '旧版工作区仓库'
  : apiOrigin.value === localCurrent ? 'Windows 本机仓库' : apiOrigin.value)

class RequestError extends Error {
  constructor(message: string, readonly status: number) { super(message) }
}

function serviceUrl(input: string) {
  const url = new URL(input)
  const loopback = ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)
  if (url.username || url.password || url.pathname !== '/' || url.search || url.hash ||
    (url.protocol !== 'https:' && !(loopback && url.protocol === 'http:'))) {
    throw new Error('请填写 HTTPS 服务根地址。本机回环地址可使用 HTTP。')
  }
  return url
}

function configureService() {
  try {
    const url = serviceUrl(serverInput.value.trim()).origin
    if (url !== apiOrigin.value) {
      localStorage.setItem('inventory.api-origin', url)
      apiOrigin.value = url
    }
    serverError.value = ''
    serviceSettings.value = false
    registration.value = false
    password.value = ''
    error.value = false
    status.value = ''
  } catch (cause) {
    serverError.value = cause instanceof Error && !(cause instanceof TypeError) ? cause.message : '请输入有效的服务地址'
  }
}

async function request<T>(path: string, method = 'GET', payload?: unknown): Promise<T> {
  const url = serviceUrl(apiOrigin.value)
  const headers = new Headers()
  if (session.value) headers.set('Authorization', `Bearer ${session.value.token}`)
  if (payload !== undefined) headers.set('Content-Type', 'application/json')
  let response: Response
  try {
    response = await fetch(new URL(`/api${path}`, url), {
      method, headers, body: payload === undefined ? undefined : JSON.stringify(payload),
      cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(12000),
    })
  } catch {
    throw new Error('暂时无法连接系统服务，请确认服务已启动后重试。')
  }
  if (!response.ok) {
    const result = await response.json().catch(() => ({}))
    throw new RequestError(typeof result.detail === 'string' ? result.detail : `请求失败（HTTP ${response.status}）`, response.status)
  }
  return response.status === 204 ? undefined as T : response.json()
}

async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  status.value = ''
  error.value = false
  try {
    await action()
  } catch (cause) {
    error.value = true
    status.value = cause instanceof Error ? cause.message : '操作失败'
  } finally {
    busy.value = false
  }
}

async function showWarehouse(id?: number) {
  selected.value = undefined
  members.value = []
  invites.value = []
  if (id === undefined) return
  const detail = await request<Warehouse>(`/warehouses/${id}`)
  selected.value = detail
  if (session.value) localStorage.setItem(warehouseKey(), String(id))
  if (detail.role === 'owner') {
    const [memberList, inviteList] = await Promise.all([
      request<Member[]>(`/warehouses/${id}/members`),
      request<Invite[]>(`/warehouses/${id}/invites`),
    ])
    members.value = memberList
    invites.value = inviteList
  }
}

async function reload(id = selected.value?.id) {
  warehouses.value = await request<Warehouse[]>('/warehouses')
  await showWarehouse(warehouses.value.find(warehouse => warehouse.id === id)?.id)
}

function signIn(register = false) {
  void run(async () => {
    try {
      session.value = await request<Session>(register ? '/accounts' : '/sessions', 'POST', {
        username: username.value, password: password.value,
      })
    } catch (cause) {
      if (cause instanceof RequestError && cause.status === 401) {
        throw new Error(`当前连接「${serviceName.value}」。请核对原密码；升级后也可以在仓库服务设置中选择原来的服务。`)
      }
      if (register && cause instanceof RequestError && cause.status === 409) registration.value = false
      throw cause
    }
    localStorage.setItem('inventory.api-origin', apiOrigin.value)
    password.value = ''
    registration.value = false
    await reload(Number(localStorage.getItem(warehouseKey())) || undefined)
  })
}

function workspaceSource() {
  return windows && apiOrigin.value === localCurrent ? bundled
    : windows && apiOrigin.value === localPrevious ? previous : apiOrigin.value
}

function warehouseKey() {
  const source = workspaceSource()
  return `inventory.warehouse:${source}:${session.value?.username.toLowerCase()}`
}

function signOut() {
  void run(async () => {
    await request('/session', 'DELETE')
    session.value = undefined
    warehouses.value = []
    inviteCode.value = ''
    preview.value = undefined
    await showWarehouse()
  })
}

function createWarehouse() {
  void run(async () => {
    const warehouse = await request<Warehouse>('/warehouses', 'POST', { name: warehouseName.value })
    warehouseName.value = ''
    await reload(warehouse.id)
    status.value = '仓库已创建'
  })
}

function previewInvite() {
  void run(async () => {
    preview.value = undefined
    preview.value = await request<Warehouse>('/invites/preview', 'POST', { code: inviteCode.value })
  })
}

function joinWarehouse() {
  void run(async () => {
    const warehouse = await request<Warehouse>('/invites/join', 'POST', { code: inviteCode.value })
    preview.value = undefined
    inviteCode.value = ''
    await reload(warehouse.id)
    status.value = '已打开仓库'
  })
}

function update(path: string, method: string, message: string, payload?: unknown) {
  void run(async () => {
    await request(path, method, payload)
    await reload()
    status.value = message
  })
}

function createInvite() {
  update(`${selectedPath.value}/invites`, 'POST', '邀请码已生成', { role: inviteRole.value, hours: inviteHours.value })
}

function updateRole(member: Member, event: Event) {
  const select = event.target as HTMLSelectElement
  const role = select.value
  select.value = member.role
  update(`${selectedPath.value}/members/${member.id}`, 'PATCH', '成员角色已更新', { role })
}

function confirmUpdate(prompt: string, path: string, method: string, message: string) {
  if (window.confirm(prompt)) update(path, method, message)
}
</script>

<template>
  <BuildCheck v-if="diagnostic" />
  <UpdatePanel v-else-if="updateSettings" @close="updateSettings = false" />
  <main v-else-if="serviceSettings" class="workspace">
    <section class="login">
      <h1>仓库服务设置</h1>
      <p>在手机或另一台电脑连接共享仓库时，填写管理员提供的 HTTPS 服务地址。</p>
      <div v-if="windows" class="actions intake-links">
        <button type="button" class="secondary" @click="serverInput = localCurrent">Windows 本机仓库</button>
        <button type="button" class="secondary" @click="serverInput = localPrevious">旧版工作区仓库</button>
      </div>
      <p v-if="serverError" class="notice error" role="alert">{{ serverError }}</p>
      <form @submit.prevent="configureService">
        <label>服务地址<input v-model.trim="serverInput" type="url" required /></label>
        <div class="actions">
          <button type="submit">保存并返回登录</button>
          <button type="button" class="secondary" @click="serverInput = defaultApiOrigin">恢复默认地址</button>
          <button type="button" class="secondary" @click="serviceSettings = false">取消</button>
        </div>
      </form>
    </section>
  </main>
  <main v-else-if="!session" class="workspace">
    <section class="login">
      <p class="app-name">元件库存与选型助手</p>
      <h1>{{ registration ? '注册新账号' : '账号登录' }}</h1>
      <p>当前服务 <strong>{{ serviceName }}</strong></p>
      <p v-if="registration">新账号在当前服务下创建。已有账号请返回登录，并连接原仓库服务。</p>
      <p v-if="status" role="status" class="notice" :class="{ error }">{{ status }}</p>
      <form @submit.prevent="signIn(registration)">
        <fieldset :disabled="busy">
          <label>用户名<input v-model.trim="username" autocomplete="username" required pattern="[A-Za-z0-9_.\-]{3,40}" /></label>
          <label>密码<input v-model="password" type="password" autocomplete="current-password" minlength="12" maxlength="128" required /></label>
          <small>用户名使用 3–40 个字母、数字、点、下划线或连字符。密码至少 12 位。</small>
          <div class="actions">
            <button>{{ registration ? '注册并登录' : '登录' }}</button>
            <button type="button" class="secondary" @click="registration = !registration; password = ''; status = ''">{{ registration ? '返回登录' : '注册新账号' }}</button>
          </div>
        </fieldset>
      </form>
    </section>
  </main>
  <main v-else class="workspace">
    <header class="toolbar">
      <div>
        <p class="app-name">元件库存与选型助手</p>
        <h1>{{ selected?.name ?? '我的仓库' }}</h1>
      </div>
      <div class="actions">
        <span>{{ session.username }}</span>
        <button class="secondary" :disabled="busy" @click="signOut">退出登录</button>
      </div>
    </header>
    <p v-if="status" role="status" class="notice" :class="{ error }">{{ status }}</p>
    <fieldset :disabled="busy" class="layout">
      <aside>
        <section>
          <div class="toolbar"><h2>仓库列表</h2><button class="secondary" @click="run(() => reload())">刷新</button></div>
          <p v-if="!warehouses.length">暂无仓库</p>
          <button v-for="item in warehouses" :key="item.id" class="warehouse"
            :aria-pressed="selected?.id === item.id" @click="run(() => showWarehouse(item.id))">
            {{ item.name }} <small>{{ roles[item.role] }}</small>
          </button>
        </section>
        <section>
          <form @submit.prevent="createWarehouse">
            <label>仓库名称<input v-model.trim="warehouseName" required maxlength="80" /></label>
            <button>创建仓库</button>
          </form>
        </section>
        <section>
          <h2>加入已有仓库</h2>
          <form @submit.prevent="previewInvite">
            <label>邀请码<input v-model.trim="inviteCode" required minlength="20" maxlength="64" @input="preview = undefined" /></label>
            <button>查看邀请</button>
          </form>
          <div v-if="preview" class="notice">
            <strong>{{ preview.name }}</strong> · {{ roles[preview.role] }}
            <button @click="joinWarehouse">确认加入</button>
          </div>
        </section>
      </aside>
      <article v-if="selected">
        <nav class="actions" aria-label="仓库功能">
          <button :class="{ secondary: warehouseTab !== 'inventory' }" :aria-pressed="warehouseTab === 'inventory'" @click="warehouseTab = 'inventory'">库存</button>
          <button :class="{ secondary: warehouseTab !== 'intake' }" :aria-pressed="warehouseTab === 'intake'" @click="intakeSku = ''; warehouseTab = 'intake'">到货入库</button>
          <button :class="{ secondary: warehouseTab !== 'bom' }" :aria-pressed="warehouseTab === 'bom'" @click="warehouseTab = 'bom'">BOM 工作台</button>
          <button :class="{ secondary: warehouseTab !== 'members' }" :aria-pressed="warehouseTab === 'members'" @click="warehouseTab = 'members'">仓库管理</button>
        </nav>
        <InventoryPanel v-if="warehouseTab === 'inventory'" :key="selected.id" :warehouse="selected.id"
          :editable="selected.role !== 'reader'" :owner="selected.role === 'owner'" :request="request"
          @quick-receipt="sku => { intakeSku = sku; warehouseTab = 'intake' }" />
        <IntakePanel v-else-if="warehouseTab === 'intake'" :key="selected.id" :warehouse="selected.id"
          :workspace-key="JSON.stringify([workspaceSource(), session.username.toLowerCase(), selected.id])"
          :warehouse-name="selected.name" :editable="selected.role !== 'reader'" :initial-sku="intakeSku" :request="request" />
        <BomPanel v-else-if="warehouseTab === 'bom'" :key="selected.id" :warehouse="selected.id"
          :warehouse-name="selected.name" :editable="selected.role !== 'reader'" :request="request" />
        <template v-else>
        <section>
          <h2>仓库概况</h2>
          <p>我的角色 · {{ roles[selected.role] }}</p>
          <button v-if="selected.role !== 'owner'" class="secondary" @click="confirmUpdate('确定退出这个仓库？', selectedPath + '/membership', 'DELETE', '已退出仓库')">退出仓库</button>
        </section>
        <template v-if="selected.role === 'owner'">
          <section>
            <h2>邀请成员</h2>
            <form class="actions invite-form" @submit.prevent="createInvite">
              <label>角色<select v-model="inviteRole"><option value="editor">可编辑成员</option><option value="reader">只读成员</option></select></label>
              <label>有效时长（小时）<input v-model.number="inviteHours" type="number" min="1" max="168" required /></label>
              <button>生成邀请码</button>
            </form>
            <ul v-if="invites.length" class="records">
              <li v-for="invite in invites" :key="invite.code">
                <div><code>{{ invite.code }}</code><small>{{ roles[invite.role] }} · {{ new Date(invite.expires * 1000).toLocaleString() }} 到期</small></div>
                <button class="secondary" @click="update(selectedPath + '/invites/' + invite.code, 'DELETE', '邀请已撤销')">撤销</button>
              </li>
            </ul>
          </section>
          <section>
            <h2>仓库成员</h2>
            <ul class="records">
              <li v-for="member in members" :key="member.id">
                <strong>{{ member.username }}</strong>
                <span v-if="member.role === 'owner'">所有者</span>
                <div v-else class="actions">
                  <select :value="member.role" :aria-label="member.username + ' 的角色'" @change="updateRole(member, $event)">
                    <option value="editor">可编辑成员</option><option value="reader">只读成员</option>
                  </select>
                  <button class="secondary" @click="confirmUpdate('确定转交仓库所有权？', selectedPath + '/transfer/' + member.id, 'POST', '所有权已转交')">转交所有权</button>
                  <button class="secondary" @click="confirmUpdate('确定移除这个成员？', selectedPath + '/members/' + member.id, 'DELETE', '成员已移除')">移除</button>
                </div>
              </li>
            </ul>
          </section>
        </template>
        </template>
      </article>
      <article v-else>
        <section><p>选择一个仓库查看详情，或创建、加入仓库。</p></section>
      </article>
    </fieldset>
  </main>
  <footer v-if="session && !updateSettings" class="actions">
    <button class="secondary" :disabled="busy" @click="diagnostic = !diagnostic">{{ diagnostic ? '返回仓库' : '构建诊断' }}</button>
    <button v-if="windows && !diagnostic" class="secondary" :disabled="busy" @click="updateSettings = true">检查更新</button>
  </footer>
  <footer v-else-if="!serviceSettings && !updateSettings" class="actions">
    <button class="secondary" :disabled="busy" @click="serverInput = apiOrigin; serverError = ''; serviceSettings = true">仓库服务设置</button>
    <button v-if="windows" class="secondary" :disabled="busy" @click="updateSettings = true">检查更新</button>
  </footer>
</template>
