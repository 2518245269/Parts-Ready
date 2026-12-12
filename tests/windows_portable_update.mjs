import assert from 'node:assert/strict'
import { execFileSync, spawn } from 'node:child_process'
import { once } from 'node:events'
import { cp, mkdir, mkdtemp, readFile, readdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'

const [archive, mode] = process.argv.slice(2)
assert.ok(archive, 'Pass the portable ZIP built by clients/windows/build.ps1')
const root = await mkdtemp(join(tmpdir(), 'parts-ready-upgrade-'))
const install = join(root, 'Parts Ready')
const source = join(root, 'source')
execFileSync('tar.exe', ['-xf', resolve(archive), '-C', await mkdir(source, { recursive: true })])
await cp(source, install, { recursive: true })
const marker = 'portable-update.version'
const version = (await readFile(join(source, marker), 'utf8')).trim()
await writeFile(join(install, marker), '0.3.7')

async function freePort() {
  const server = createServer().listen(0, '127.0.0.1')
  await once(server, 'listening')
  const port = server.address().port
  await new Promise(resolve => server.close(resolve))
  return port
}

const port = await freePort()
const devtools = await freePort()
const origin = `http://127.0.0.1:${port}`
const env = { ...process.env, INVENTORY_LOCAL_PORT: String(port), INVENTORY_LOCAL_STATE: root,
  INVENTORY_DB: join(root, 'warehouse.sqlite3'), WEBVIEW2_USER_DATA_FOLDER: join(root, 'webview'),
  WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: `--remote-debugging-port=${devtools}` }
const executable = join(install, 'Inventory.Build.exe')
const client = spawn(executable, [], { env, stdio: 'ignore' })
let socket
let request = 0
let pid = client.pid
let helper

async function until(action, message, milliseconds = 20000) {
  const deadline = Date.now() + milliseconds
  while (Date.now() < deadline) {
    const value = await action().catch(() => undefined)
    if (value) return value
    await delay(200)
  }
  throw new Error(message)
}

async function connect() {
  const tab = await until(async () => {
    const tabs = await fetch(`http://127.0.0.1:${devtools}/json/list`).then(r => r.json())
    return tabs.find(item => item.url.startsWith('https://inventory.localhost/'))
  }, 'WebView2 did not open', 40000)
  socket = new WebSocket(tab.webSocketDebuggerUrl)
  await once(socket, 'open')
}

function cdp(method, params = {}) {
  const id = ++request
  return new Promise((resolve, reject) => {
    const connection = socket
    const timer = setTimeout(() => { connection.removeEventListener('message', onMessage); reject(new Error(method)) }, 5000)
    function onMessage(event) {
      const reply = JSON.parse(event.data)
      if (reply.id !== id) return
      clearTimeout(timer)
      connection.removeEventListener('message', onMessage)
      if (reply.error || reply.result.exceptionDetails) reject(new Error(method + ' failed'))
      else resolve(reply.result)
    }
    connection.addEventListener('message', onMessage)
    connection.send(JSON.stringify({ id, method, params }))
  })
}

async function evaluate(expression) {
  return (await cdp('Runtime.evaluate', { expression, returnByValue: true })).result.value
}

const button = label => `[...document.querySelectorAll('button')].find(b => b.textContent.trim() === ${JSON.stringify(label)})`
async function click(label) { await evaluate(`${button(label)}.click()`) }
async function waitFor(expression) { await until(() => evaluate(expression), expression) }

async function installStaged(fail) {
  const work = join(root, '.parts-ready-update-' + crypto.randomUUID().replaceAll('-', ''))
  await cp(source, join(work, 'new'), { recursive: true })
  if (fail) await cp(join(process.env.WINDIR, 'System32', 'where.exe'), join(work, 'new', 'Inventory.Build.exe'))
  const helperPath = join(work, 'Inventory.Update.exe')
  await cp(join(install, 'Inventory.Update.exe'), helperPath)
  helper = spawn(helperPath, [install, String(pid)], { env, stdio: 'ignore', windowsHide: true })
  socket.close()
  process.kill(pid)
  await until(async () => {
    const active = (await readFile(join(install, marker), 'utf8')).trim()
    if (fail) return active === version && (await readdir(work)).includes('failed')
    return active === version && (await readdir(work)).includes('previous')
  }, 'Program directory was not swapped or rolled back', 40000)
  if (!fail) {
    const exitCode = await (helper.exitCode === null ? once(helper, 'exit').then(([code]) => code) : helper.exitCode)
    assert.equal(exitCode, 0)
  }
  await connectToUpdatedClient()
  if (fail && helper.exitCode === null) helper.kill()
  return work
}

async function connectToUpdatedClient() {
  await connect()
  const processes = execFileSync('powershell.exe', ['-NoProfile', '-Command',
    'Get-Process Inventory.Build -ErrorAction SilentlyContinue | ForEach-Object { "$($_.Id)|$($_.Path)" }'], { encoding: 'utf8' })
  const entry = processes.trim().split(/\r?\n/).find(line => line.slice(line.indexOf('|') + 1) === executable)
  if (entry) pid = Number(entry.split('|')[0])
  assert.ok(entry, 'Updated client process was not found')
}

try {
  await connect()
  await waitFor('!!document.querySelector("input[autocomplete=username]")')
  const username = 'upgrade_user'
  const password = 'Test-password-' + crypto.randomUUID()
  const headers = { 'Content-Type': 'application/json' }
  const account = await fetch(origin + '/api/accounts', { method: 'POST', headers,
    body: JSON.stringify({ username, password }) })
  assert.equal(account.status, 201)
  const { token } = await account.json()
  const warehouse = await fetch(origin + '/api/warehouses', { method: 'POST',
    headers: { ...headers, Authorization: 'Bearer ' + token }, body: JSON.stringify({ name: '升级验收仓' }) })
  assert.equal(warehouse.status, 201)
  for (const [selector, value] of [['input[autocomplete=username]', username], ['input[autocomplete=current-password]', password]]) {
    await evaluate(`{const el=document.querySelector(${JSON.stringify(selector)}); el.value=${JSON.stringify(value)}; el.dispatchEvent(new Event('input'));}`)
  }
  await evaluate('document.querySelector("input[type=checkbox]").click()')
  await click('登录')
  await waitFor(`!!${button('退出登录')}`)
  assert.ok(!(await evaluate('JSON.stringify(localStorage)')).includes(password))

  await cdp('Page.enable')
  await cdp('Page.addScriptToEvaluateOnNewDocument', { source: `(() => {
    window.updateTestHooks = true
    const originalFetch = window.fetch.bind(window)
    window.fetch = (url, ...args) => String(url).endsWith('/windows.json')
      ? Promise.resolve(new Response(JSON.stringify({version:'0.3.99',notes:'更新测试',file:'test.zip',url:'./test.zip',bytes:1,sha256:'a'.repeat(64)})))
      : originalFetch(url, ...args)
    const originalInterval = window.setInterval.bind(window)
    window.setInterval = (fn, ms, ...args) => originalInterval(fn, ms === 60000 ? 150 : ms, ...args)
  })()` })
  await evaluate('localStorage.setItem("inventory.update-checked", String(Date.now()))')
  await cdp('Page.reload')
  await waitFor(`window.updateTestHooks && !!${button('检查更新')}`)
  await click('检查更新')
  await evaluate(`{const el = document.querySelector('input[type=number]'); el.value='6'; el.dispatchEvent(new Event('input'))}`)
  await click('保存间隔')
  assert.equal(await evaluate('localStorage.getItem("inventory.update-hours")'), '6')
  await click('返回')
  await evaluate('localStorage.setItem("inventory.update-checked", "0")')
  await waitFor('localStorage.getItem("inventory.update-pending") === "0.3.99"')
  assert.equal(await evaluate(`!!${button('查看更新')}`), false)
  await cdp('Page.reload')
  await waitFor(`!!${button('查看更新')}`)

  let firstBackup
  if (mode === '--official') {
    const manifest = await fetch('https://raw.githubusercontent.com/2518245269/Parts-Ready/refs/heads/codex/windows-updates/windows.json',
      { redirect: 'error', cache: 'no-store' }).then(response => response.json())
    assert.equal(manifest.version, version)
    await evaluate(`window.chrome.webview.postMessage(${JSON.stringify(`update.install:${version}:${manifest.bytes}:${manifest.sha256}`)})`)
    await until(() => Promise.resolve(client.exitCode !== null), 'Official download or handoff failed', 180000)
    socket.close()
    await until(async () => (await readFile(join(install, marker), 'utf8')).trim() === version,
      'Official package did not replace the old directory', 45000)
    await connectToUpdatedClient()
  } else {
    firstBackup = await installStaged(false)
  }
  await waitFor(`!!${button('查看更新')}`)
  await waitFor('document.body.innerText.includes("升级验收仓")')
  await evaluate('[...document.querySelectorAll("button")].find(b => b.textContent.includes("升级验收仓")).click()')
  await waitFor(`!!${button('退出登录')}`)
  const failedUpdate = await installStaged(true)
  await waitFor('document.body.innerText.includes("升级验收仓")')
  await evaluate('[...document.querySelectorAll("button")].find(b => b.textContent.includes("升级验收仓")).click()')
  await waitFor(`!!${button('退出登录')}`)
  if (firstBackup) {
    assert.ok((await readdir(firstBackup)).includes('before-update.sqlite3'), 'Failed update removed the previous backup')
    const otherInstall = join(root, '.parts-ready-update-' + crypto.randomUUID().replaceAll('-', ''))
    await mkdir(join(otherInstall, 'previous'), { recursive: true })
    await writeFile(join(otherInstall, 'completed-installation.txt'), join(root, 'Another installation'))
    const manual = join(root, 'manual.sqlite3')
    await writeFile(manual, 'manual snapshot')
    const newestBackup = await installStaged(false)
    assert.ok(!(await readdir(root)).includes(firstBackup.split('\\').at(-1)), 'Older backup directory remains')
    assert.ok((await readdir(newestBackup)).includes('previous'))
    assert.ok((await readdir(newestBackup)).includes('before-update.sqlite3'))
    assert.ok((await readdir(otherInstall)).includes('previous'))
    assert.ok((await readdir(failedUpdate)).includes('failed'))
    assert.equal(await readFile(manual, 'utf8'), 'manual snapshot')
  }
  console.log('Windows interval, next-launch reminder, directory swap, rollback, and saved login passed')
} finally {
  socket?.close()
  if (helper?.exitCode === null) helper.kill()
  try { process.kill(pid) } catch {}
  execFileSync('powershell.exe', ['-NoProfile', '-Command',
    'Get-Process Inventory.LocalService -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $env:PARTS_TEST_SERVICE } | Stop-Process'],
  { env: { ...process.env, PARTS_TEST_SERVICE: join(install, 'service', 'Inventory.LocalService.exe') } })
}
