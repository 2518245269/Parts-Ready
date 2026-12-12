<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import BuildCheck from './BuildCheck.vue'
import InventoryPanel from './InventoryPanel.vue'
import IntakePanel from './IntakePanel.vue'
import BomPanel from './BomPanel.vue'
import UpdatePanel from './UpdatePanel.vue'
import { verifyService } from './serviceIdentity'
import { startUpdateChecks, updateHost, updateReminder } from './windowsUpdate'

type Role = 'owner' | 'editor' | 'reader'
type Warehouse = { id: number; name: string; role: Role; manager?: boolean; revision?: number; updated_ms?: number }
type Account = { id: number; username: string }
type Member = Account & { role: Role; manager: boolean }
type Invite = { code: string; role: Role; expires: number }
type Session = { token: string; username: string }
type LoginProfile = { origin: string; username: string; anchor?: string; serviceKey?: string; boxes?: (Warehouse & { used: number })[] }
type CredentialBridge = {
  postMessage(message: string): void
  addEventListener(type: 'message', listener: (event: MessageEvent) => void): void
  removeEventListener(type: 'message', listener: (event: MessageEvent) => void): void
}

const roles = { owner: '所有者', editor: '可编辑成员', reader: '只读成员' }
const windows = location.hostname === 'inventory.localhost'
const development = (window as Window & { inventoryDevelopment?: { current: number; previous: number } }).inventoryDevelopment
const servicePort = (window as Window & { inventoryServicePort?: number }).inventoryServicePort
const bundled = 'http://127.0.0.1:8766'
const previous = 'http://127.0.0.1:8765'
const localCurrent = development ? `http://127.0.0.1:${development.current}` : servicePort ? `http://127.0.0.1:${servicePort}` : bundled
const localPrevious = development ? `http://127.0.0.1:${development.previous}` : previous
const defaultApiOrigin = windows ? localCurrent : previous
const savedOrigin = localStorage.getItem('inventory.api-origin')
function runtimeOrigin(origin: string) {
  if (windows && [bundled, 'http://127.0.0.1:8767', 'http://127.0.0.1:8769', localCurrent].includes(origin)) return localCurrent
  if (windows && [previous, 'http://127.0.0.1:8768', 'http://127.0.0.1:8770', localPrevious].includes(origin)) return localPrevious
  return origin
}
const apiOrigin = ref(runtimeOrigin(savedOrigin || defaultApiOrigin))
const profiles = ref<LoginProfile[]>(readProfiles())
const profileStorage = 'inventory.login-profiles'
const host = window as Window & { inventoryCredentials?: boolean; chrome?: { webview?: CredentialBridge } }
const credentialBridge = host.inventoryCredentials ? host.chrome?.webview : undefined
const serviceSettings = ref(false)
const moving = ref<LoginProfile>()
const wanted = ref<number>()
const serverInput = ref(apiOrigin.value)
const serverError = ref('')
const session = ref<Session>()
const username = ref(profiles.value.find(profile => runtimeOrigin(profile.origin) === apiOrigin.value)?.username || '')
const password = ref('')
const rememberPassword = ref(false)
const busy = ref(false)
const status = ref('')
const error = ref(false)
const diagnostic = ref(false)
const updateSettings = ref(false)
let stopUpdateChecks: (() => void) | undefined
onMounted(() => {
  if (!windows) return
  updateHost.chrome?.webview?.postMessage('update.ready')
  stopUpdateChecks = startUpdateChecks()
})
onUnmounted(() => stopUpdateChecks?.())
const registration = ref(false)
const warehouses = ref<Warehouse[]>([])
const selected = ref<Warehouse>()
const warehouseTab = ref<'inventory' | 'intake' | 'members' | 'bom'>('inventory')
const intakeSku = ref('')
const members = ref<Member[]>([])
const invites = ref<Invite[]>([])
const blacklist = ref<Account[]>([])
const warehouseName = ref('')
const inviteCode = ref('')
const preview = ref<Warehouse>()
const selectedPath = computed(() => `/warehouses/${selected.value?.id}`)
const serviceName = computed(() => !windows ? apiOrigin.value : apiOrigin.value === localPrevious ? '旧版工作区仓库'
  : apiOrigin.value === localCurrent ? 'Windows 本机仓库' : apiOrigin.value)
const currentProfile = computed(() => profileKey({ origin: workspaceSource(), username: username.value }))

function readProfiles(): LoginProfile[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem('inventory.login-profiles') || '[]')
    return Array.isArray(saved) ? saved.filter((item): item is LoginProfile => {
      try {
        return typeof item?.username === 'string' && /^[A-Za-z0-9_.-]{3,40}$/.test(item.username) &&
          typeof item.origin === 'string' && serviceUrl(item.origin).origin === item.origin
      } catch { return false }
    }) : []
  } catch { return [] }
}

const shortcuts = computed(() => {
  const rows = profiles.value.flatMap(profile => (profile.boxes || []).map(box => ({ profile, box })))
    .sort((a, b) => b.box.used - a.box.used)
  const seen = new Set<string>()
  return rows.filter(({ profile, box }) => {
    const key = JSON.stringify([profile.serviceKey || profile.origin, box.id])
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
})

function persistProfiles() { localStorage.setItem(profileStorage, JSON.stringify(profiles.value)) }

async function enterBox(profile: LoginProfile, id: number) {
  if (busy.value) return
  busy.value = true
  try { activate(profile); wanted.value = id; await loadPassword() }
  finally { busy.value = false }
  if (password.value) signIn()
  else status.value = '输入密码后进入所选仓库'
}

function profileKey(profile: LoginProfile) {
  return JSON.stringify([profile.anchor || profile.origin, profile.username.toLowerCase()])
}

function credential(action: 'read' | 'write' | 'delete', key: string, secret = ''): Promise<string> {
  const bridge = credentialBridge
  if (!bridge) return Promise.resolve('')
  const id = crypto.randomUUID()
  const prefix = `credential:${id}:`
  return new Promise((resolve, reject) => {
    const failure = new Error('暂时无法读取或保存此设备上的密码')
    const finish = () => {
      window.clearTimeout(timer)
      bridge.removeEventListener('message', receive)
    }
    const receive = (event: MessageEvent) => {
      if (typeof event.data !== 'string' || !event.data.startsWith(prefix)) return
      finish()
      const reply = event.data.slice(prefix.length)
      if (reply.startsWith('ok:')) resolve(decodeURIComponent(reply.slice(3)))
      else reject(failure)
    }
    const timer = window.setTimeout(() => { finish(); reject(failure) }, 3000)
    bridge.addEventListener('message', receive)
    try { bridge.postMessage(`${prefix}${action}:${encodeURIComponent(key)}:${encodeURIComponent(secret)}`) }
    catch { finish(); reject(failure) }
  })
}

async function loadPassword() {
  const key = currentProfile.value
  if (!credentialBridge || !profiles.value.some(profile => profileKey(profile) === key && runtimeOrigin(profile.origin) === apiOrigin.value)) return
  try {
    const value = await credential('read', key)
    if (key === currentProfile.value && !password.value && !registration.value && !session.value) {
      password.value = value
      rememberPassword.value = Boolean(value)
    }
  } catch { /* The manual password field remains available. */ }
}

function chooseProfile(event: Event) {
  const key = (event.target as HTMLSelectElement).value
  const profile = profiles.value.find(item => profileKey(item) === key)
  if (!profile) return
  activate(profile)
  void loadPassword()
}

function activate(profile: LoginProfile) {
  registration.value = false
  wanted.value = undefined
  apiOrigin.value = runtimeOrigin(profile.origin)
  localStorage.setItem('inventory.api-origin', apiOrigin.value)
  username.value = profile.username
  password.value = ''
  rememberPassword.value = false
  status.value = ''
}

function forgetPassword() {
  void run(async () => {
    await credential('delete', currentProfile.value)
    password.value = ''
    rememberPassword.value = false
    status.value = '已清除此设备上的密码'
  })
}

void loadPassword()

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

async function configureService() {
  if (busy.value) return
  busy.value = true
  try {
    const input = serverInput.value.trim()
    const url = serviceUrl(input.includes('://') ? input : `https://${input}`).origin
    const source = moving.value
    if (source) {
      if (!source.serviceKey) throw new Error('请先在原服务登录以登记服务身份')
      if (profiles.value.some(p => runtimeOrigin(p.origin) === url && p.serviceKey !== source.serviceKey)) throw new Error('目标地址已绑定其他服务')
      await verifyService(url, source.serviceKey)
      profiles.value = profiles.value.map(p => p.serviceKey === source.serviceKey ? { ...p, anchor: p.anchor || p.origin, origin: url } : p)
      persistProfiles()
      username.value = source.username
    }
    moving.value = undefined
    wanted.value = undefined
    if (url !== apiOrigin.value) {
      localStorage.setItem('inventory.api-origin', url)
      apiOrigin.value = url
    }
    serverError.value = ''
    serviceSettings.value = false
    registration.value = false
    password.value = ''
    rememberPassword.value = false
    error.value = false
    status.value = ''
  } catch (cause) {
    serverError.value = cause instanceof Error && !(cause instanceof TypeError) ? cause.message : '请输入有效的服务地址'
  } finally { busy.value = false }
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
  blacklist.value = []
  if (id === undefined) return
  const detail = await request<Warehouse>(`/warehouses/${id}`)
  selected.value = detail
  if (session.value) {
    localStorage.setItem(warehouseKey(), String(id))
    const box = profiles.value.find(p => profileKey(p) === currentProfile.value)?.boxes?.find(w => w.id === id)
    if (box) { box.used = Date.now(); persistProfiles() }
  }
  const owner = detail.role === 'owner'
  const [memberList, inviteList, blocked] = await Promise.all([
    owner || detail.manager ? request<Member[]>(`/warehouses/${id}/members`) : [],
    owner ? request<Invite[]>(`/warehouses/${id}/invites`) : [],
    owner ? request<Account[]>(`/warehouses/${id}/blacklist`).catch(cause => {
      if (cause instanceof RequestError && cause.status === 404) return []
      throw cause
    }) : [],
  ])
  members.value = memberList
  invites.value = inviteList
  blacklist.value = blocked
}

async function reload(id = selected.value?.id) {
  warehouses.value = await request<Warehouse[]>('/warehouses')
  const profile = profiles.value.find(p => profileKey(p) === currentProfile.value)
  if (profile) {
    const previous = profile.boxes || []
    profile.boxes = warehouses.value.map(w => ({ ...w, used: previous.find(item => item.id === w.id)?.used || 0 }))
    persistProfiles()
  }
  await showWarehouse(warehouses.value.find(warehouse => warehouse.id === id)?.id)
}

function signIn(register = false) {
  void run(async () => {
    const origin = physicalSource()
    const old = profiles.value.find(p => p.origin === origin && p.username.toLowerCase() === username.value.toLowerCase())
    if (!old && profiles.value.some(p => p.anchor === origin && p.origin !== origin && p.username.toLowerCase() === username.value.toLowerCase())) throw new Error('此账号的服务器地址已更换，请从仓库列表选择。')
    const serviceKey = await verifyService(apiOrigin.value, old?.serviceKey || profiles.value.find(p => p.origin === origin && p.serviceKey)?.serviceKey)
    try {
      session.value = await request<Session>(register ? '/accounts' : '/sessions', 'POST', {
        username: username.value, password: password.value,
      })
    } catch (cause) {
      if (cause instanceof RequestError && cause.status === 401) {
        throw new Error(`当前连接「${serviceName.value}」。请核对原密码；升级后也可以在仓库服务设置中选择原来的服务。`)
      }
      if (register && cause instanceof RequestError && cause.status === 409) {
        password.value = ''
        throw new Error('此服务器已注册该用户名。请返回登录使用原账号，或换一个用户名注册。')
      }
      throw cause
    }
    localStorage.setItem('inventory.api-origin', apiOrigin.value)
    const profile = { ...old, origin, serviceKey, username: session.value.username }
    const key = profileKey(profile)
    profiles.value = [profile, ...profiles.value.filter(item => profileKey(item) !== key)]
    localStorage.setItem(profileStorage, JSON.stringify(profiles.value))
    let passwordError = ''
    if (credentialBridge) {
      try { await credential(rememberPassword.value ? 'write' : 'delete', key, password.value) }
      catch { passwordError = '已登录，密码保存设置未能更新。' }
    }
    password.value = ''
    rememberPassword.value = false
    registration.value = false
    const requested = wanted.value
    wanted.value = undefined
    await reload(requested ?? (Number(localStorage.getItem(warehouseKey())) || undefined))
    if (requested && !selected.value) status.value = '此账号目前无法访问所选仓库，已刷新仓库列表。'
    if (passwordError) { error.value = true; status.value = passwordError }
  })
}

function physicalSource() {
  return windows && apiOrigin.value === localCurrent ? bundled
    : windows && apiOrigin.value === localPrevious ? previous : apiOrigin.value
}

function workspaceSource(): string {
  const origin = physicalSource()
  return profiles.value.find(p => p.origin === origin && p.username.toLowerCase() === username.value.toLowerCase())?.anchor || origin
}

function warehouseKey() {
  const source = workspaceSource()
  return `inventory.warehouse:${source}:${session.value?.username.toLowerCase()}`
}

function signOut() {
  void run(async () => {
    const revocation = request('/session', 'DELETE').catch(() => undefined)
    session.value = undefined
    warehouses.value = []
    inviteCode.value = ''
    preview.value = undefined
    await showWarehouse()
    void revocation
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
  update(`${selectedPath.value}/invites`, 'POST', '邀请码已生成', { role: 'reader', hours: 1 })
}

function updateRole(member: Member, event: Event) {
  const select = event.target as HTMLSelectElement
  const role = select.value
  select.value = member.role
  update(`${selectedPath.value}/members/${member.id}`, 'PATCH', '成员角色已更新', { role })
}

function toggleManager(member: Member) {
  update(`${selectedPath.value}/members/${member.id}`, 'PATCH',
    member.manager ? '已撤销管理员权限' : '已授予管理员权限', { role: member.role, manager: !member.manager })
}

function confirmUpdate(prompt: string, path: string, method: string, message: string) {
  if (window.confirm(prompt)) update(path, method, message)
}
</script>

<template>
  <aside v-if="windows && updateReminder && !updateSettings" class="notice actions" role="status">
    有新版本 {{ updateReminder }}
    <button type="button" class="secondary" :disabled="busy" @click="updateSettings = true">查看更新</button>
    <button type="button" class="secondary" @click="updateReminder = ''">稍后</button>
  </aside>
  <BuildCheck v-if="diagnostic" />
  <UpdatePanel v-else-if="updateSettings" :check-on-open="!!updateReminder" @close="updateSettings = false" />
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
        <label>服务地址<input id="warehouse-service-address" v-model.trim="serverInput" inputmode="url" spellcheck="false" placeholder="例如 parts.example.com" required /></label>
        <div class="actions">
          <button type="submit" :disabled="busy">{{ moving ? '验证并更新此服务的仓库' : '保存并返回登录' }}</button>
          <button type="button" class="secondary" @click="serverInput = defaultApiOrigin">恢复默认地址</button>
          <button type="button" class="secondary" :disabled="busy" @click="serviceSettings = false; moving = undefined">取消</button>
        </div>
      </form>
    </section>
  </main>
  <main v-else-if="!session" class="workspace">
    <section class="login">
      <p class="app-name">元件库存与选型助手</p>
      <h1>{{ registration ? '注册新账号' : shortcuts.length ? '我的仓库' : '账号登录' }}</h1>
      <ul v-if="!registration && shortcuts.length" class="records">
        <li v-for="{ profile, box } in shortcuts" :key="JSON.stringify([profile.serviceKey || profile.origin, box.id])">
          <button class="warehouse shortcut" :disabled="busy" @click="enterBox(profile, box.id)">
            <strong>{{ box.name }}</strong>
            <small>{{ profile.origin.replace(/^https:\/\//, '') }} · {{ profile.username }}</small>
            <small v-if="box.updated_ms">最近同步的变更 {{ new Date(box.updated_ms).toLocaleString() }}</small>
          </button>
          <button v-if="profile.serviceKey" class="secondary" :disabled="busy" @click="moving = profile; serverInput = profile.origin; serverError = ''; serviceSettings = true">更换服务器地址</button>
        </li>
      </ul>
      <p>当前服务 <strong>{{ serviceName }}</strong></p>
      <p v-if="registration">新账号在当前服务下创建。已有账号请返回登录，并连接原仓库服务。</p>
      <p v-if="status" role="status" class="notice" :class="{ error }">{{ status }}</p>
      <form @submit.prevent="signIn(registration)">
        <fieldset :disabled="busy">
          <label v-if="!registration && profiles.length">已保存的登录
            <select :value="currentProfile" @change="chooseProfile">
              <option value="">选择账号与服务器</option>
              <option v-for="profile in profiles" :key="profileKey(profile)" :value="profileKey(profile)">{{ profile.username }} · {{ profile.origin }}</option>
            </select>
          </label>
          <label>用户名<input v-model.trim="username" autocomplete="username" required pattern="[A-Za-z0-9_.\-]{3,40}"
            @input="password = ''; rememberPassword = false; wanted = undefined" /></label>
          <label>密码<input v-model="password" type="password" autocomplete="current-password" minlength="12" maxlength="128" required /></label>
          <div v-if="credentialBridge" class="actions">
            <label><input v-model="rememberPassword" type="checkbox" /> 在此 Windows 记住密码</label>
            <button v-if="!registration && profiles.some(profile => profileKey(profile) === currentProfile)" type="button" class="secondary" @click="forgetPassword">清除保存的密码</button>
          </div>
          <small>用户名使用 3–40 个字母、数字、点、下划线或连字符。密码至少 12 位。</small>
          <div class="actions">
            <button>{{ registration ? '注册并登录' : '登录' }}</button>
            <button type="button" class="secondary" @click="registration = !registration; password = ''; rememberPassword = false; status = ''">{{ registration ? '返回登录' : '注册新账号' }}</button>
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
            <label>邀请码<input v-model.trim="inviteCode" required minlength="6" maxlength="64" @input="preview = undefined" /></label>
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
          <p>我的角色 · {{ roles[selected.role] }}{{ selected.role !== 'owner' && selected.manager ? ' · 管理员' : '' }}</p>
          <button v-if="selected.role !== 'owner'" class="secondary" @click="confirmUpdate('确定退出这个仓库？', selectedPath + '/membership', 'DELETE', '已退出仓库')">退出仓库</button>
        </section>
          <section v-if="selected.role === 'owner'">
            <h2>邀请成员</h2>
            <form class="actions invite-form" @submit.prevent="createInvite">
              <small>新成员先获得只读权限。邀请码有效一小时，可使用一次。</small>
              <button>生成邀请码</button>
            </form>
            <ul v-if="invites.length" class="records">
              <li v-for="invite in invites" :key="invite.code">
                <div><code>{{ invite.code }}</code><small>{{ roles[invite.role] }} · {{ new Date(invite.expires * 1000).toLocaleString() }} 到期</small></div>
                <button class="secondary" @click="update(selectedPath + '/invites/' + invite.code, 'DELETE', '邀请已撤销')">撤销</button>
              </li>
            </ul>
          </section>
          <section v-if="selected.role === 'owner' || selected.manager">
            <h2>仓库成员</h2>
            <ul class="records">
              <li v-for="member in members" :key="member.id">
                <strong>{{ member.username }}</strong>
                <span v-if="member.role === 'owner'">所有者</span>
                <div v-else-if="selected.role === 'owner' || !member.manager" class="actions">
                  <select :value="member.role" :aria-label="member.username + ' 的角色'" @change="updateRole(member, $event)">
                    <option value="editor">可编辑成员</option><option value="reader">只读成员</option>
                  </select>
                  <template v-if="selected.role === 'owner'">
                    <button v-if="member.role === 'editor'" class="secondary" @click="toggleManager(member)">{{ member.manager ? '撤销管理员' : '设为管理员' }}</button>
                    <button class="secondary" @click="confirmUpdate('确定转交仓库所有权？', selectedPath + '/transfer/' + member.id, 'POST', '所有权已转交')">转交所有权</button>
                    <button class="secondary" @click="confirmUpdate('确定移除这个成员？', selectedPath + '/members/' + member.id, 'DELETE', '成员已移除')">移除</button>
                    <button v-if="selected.manager" class="secondary" @click="confirmUpdate('拉黑后将移除该成员，并禁止该账号重新加入。确定继续？', selectedPath + '/blacklist/' + member.id, 'POST', '成员已拉黑')">拉黑</button>
                  </template>
                </div>
                <span v-if="member.role !== 'owner' && member.manager">管理员</span>
              </li>
            </ul>
          </section>
          <section v-if="selected.role === 'owner' && selected.manager">
            <h2>仓库黑名单</h2>
            <p v-if="!blacklist.length">暂无拉黑账号。</p>
            <ul v-else class="records">
              <li v-for="account in blacklist" :key="account.id">
                <strong>{{ account.username }}</strong>
                <button class="secondary" @click="confirmUpdate('解除拉黑后，该账号可凭邀请码重新加入。确定继续？', selectedPath + '/blacklist/' + account.id, 'DELETE', '已解除拉黑')">解除拉黑</button>
              </li>
            </ul>
          </section>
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
<style scoped>
.shortcut { flex: 1; text-align: left; }
.shortcut strong, .shortcut small { display: block; }
.shortcut strong { font-size: 1.1rem; }
</style>
