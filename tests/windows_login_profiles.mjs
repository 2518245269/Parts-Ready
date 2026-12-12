import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdtemp } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { once } from 'node:events'
import { setTimeout as delay } from 'node:timers/promises'

const [, , executable, first, second] = process.argv
const profile = await mkdtemp(join(tmpdir(), 'parts-login-test-'))
const username = `profile_${Date.now()}`
const passwords = ['Test-one-' + crypto.randomUUID(), 'Test-two-' + crypto.randomUUID()]
for (const [index, origin] of [first, second].entries()) {
  const response = await fetch(`${origin}/api/accounts`, { method: 'POST',
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username, password: passwords[index] }) })
  assert.equal(response.status, 201)
  if (!index) {
    const { token } = await response.json()
    for (const name of ['验收仓甲', '验收仓乙']) {
      const created = await fetch(origin + '/api/warehouses', { method: 'POST',
        headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }, body: JSON.stringify({ name }) })
      assert.equal(created.status, 201)
    }
  }
}

let child, socket, requestId = 0
async function evaluate(expression) {
  const id = ++requestId
  const result = new Promise((resolve, reject) => {
    const timer = setTimeout(() => { socket.removeEventListener('message', receive); reject(new Error('WebView did not respond')) }, 5000)
    function receive(event) {
      const reply = JSON.parse(event.data)
      if (reply.id !== id) return
      socket.removeEventListener('message', receive)
      clearTimeout(timer)
      if (reply.error || reply.result.exceptionDetails) reject(new Error('WebView expression failed'))
      else resolve(reply.result.result.value)
    }
    socket.addEventListener('message', receive)
  })
  socket.send(JSON.stringify({ id, method: 'Runtime.evaluate', params: { expression, returnByValue: true } }))
  return result
}

async function waitFor(expression) {
  for (let i = 0; i < 60; i++) {
    if (await evaluate(expression)) return
    await delay(200)
  }
  throw new Error('Expected WebView state did not appear')
}

async function start() {
  child = spawn(resolve(executable), [], { env: { ...process.env, WEBVIEW2_USER_DATA_FOLDER: profile,
    INVENTORY_DB: join(profile, 'bundled-test.sqlite3'), INVENTORY_LOCAL_STATE: profile,
    WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: '--remote-debugging-port=18942' }, stdio: 'ignore' })
  for (let i = 0; i < 60; i++) {
    const tabs = await fetch('http://127.0.0.1:18942/json/list').then(r => r.json()).catch(() => [])
    const tab = tabs.find(item => item.url.startsWith('https://inventory.localhost/'))
    if (tab) {
      socket = new WebSocket(tab.webSocketDebuggerUrl)
      await once(socket, 'open')
      await waitFor('document.querySelector("input[autocomplete=username]")')
      return
    }
    await delay(200)
  }
  throw new Error('Windows client did not open')
}

async function stop() {
  socket?.close()
  socket = undefined
  if (child && child.exitCode === null && child.signalCode === null) {
    const exited = once(child, 'exit')
    child.kill()
    await exited
    await delay(800)
  }
}

const button = name => `Array.from(document.querySelectorAll('button')).find(b => b.textContent.trim() === ${JSON.stringify(name)})`
const click = name => evaluate(`${button(name)}.click()`)
const fill = (selector, value) => evaluate(`{ const field = document.querySelector(${JSON.stringify(selector)}); field.value = ${JSON.stringify(value)}; field.dispatchEvent(new Event('input', { bubbles: true })); }`)
const passwordField = 'input[type=password]'

try {
  await start()
  for (const [index, origin] of [first, second].entries()) {
    await click('仓库服务设置')
    await fill('#warehouse-service-address', origin)
    await click('保存并返回登录')
    await fill('input[autocomplete=username]', username)
    await fill(passwordField, passwords[index])
    await evaluate('document.querySelector("input[type=checkbox]").click()')
    await click('登录')
    await waitFor(`${button('退出登录')} && !${button('退出登录')}.disabled`)
    await click('退出登录')
    await waitFor(`${button('登录')}`)
  }
  await stop()
  await start()
  await waitFor(`document.querySelector('${passwordField}').value === ${JSON.stringify(passwords[1])}`)
  const key = JSON.stringify([first, username])
  await evaluate(`{ const select = document.querySelector('select'); select.value = ${JSON.stringify(key)}; select.dispatchEvent(new Event('change')); }`)
  await waitFor(`document.querySelector('${passwordField}').value === ${JSON.stringify(passwords[0])}`)
  assert.equal(await evaluate(`localStorage.getItem('inventory.api-origin')`), first)
  await click('更换服务器地址')
  await fill('#warehouse-service-address', second.replace('127.0.0.1', 'localhost'))
  await click('验证并更新此服务的仓库')
  await waitFor("document.body.textContent.includes('服务身份或公开地址不符')")
  const changed = first.replace('127.0.0.1', 'localhost')
  await fill('#warehouse-service-address', changed)
  await click('验证并更新此服务的仓库')
  await waitFor(`[...document.querySelectorAll('.shortcut')].filter(b => b.textContent.includes(${JSON.stringify(changed)})).length === 2`)
  await evaluate("Array.from(document.querySelectorAll('.shortcut')).find(b => b.textContent.includes('验收仓乙')).click()")
  await waitFor("document.querySelector('h1')?.textContent === '验收仓乙'")
  await waitFor(`!${button('退出登录')}.disabled`)
  await click('退出登录')
  await waitFor(`${button('登录')}`)
  assert.equal(await evaluate(`JSON.stringify(localStorage).includes(${JSON.stringify(passwords[0])})`), false)
  await click('清除保存的密码')
  await waitFor(`document.body.textContent.includes('已清除此设备上的密码')`)
  await stop()
  await start()
  assert.equal(await evaluate(`document.querySelector('${passwordField}').value`), '')
  console.log('Windows profiles passed: same username on two services, different passwords restored after restart, no plaintext in localStorage, individual password removal')
} finally { await stop() }
