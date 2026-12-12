import { ref } from 'vue'
import { isNewer, parseRelease, readLimited, releaseUrl } from './updates'
import type { Release } from './updates'

export const version = import.meta.env.VITE_INVENTORY_VERSION || '0.3.1'
export const officialSource = 'https://raw.githubusercontent.com/2518245269/Parts-Ready/refs/heads/codex/windows-updates/windows.json'
export const configuredSource = import.meta.env.VITE_INVENTORY_UPDATE_MANIFEST || officialSource
const sourceKey = 'inventory.update-manifest'
const scheduleKey = 'inventory.update-hours'
const pendingKey = 'inventory.update-pending'
const checkedKey = 'inventory.update-checked'
export const updateReminder = ref('')
function validInterval(hours: number) {
  return Number.isInteger(hours) && hours >= 0 && hours <= 720
}
const savedInterval = Number(localStorage.getItem(scheduleKey) ?? 24)
export const interval = ref(validInterval(savedInterval) ? savedInterval : 24)

export const updateHost = window as Window & {
  inventoryCanInstallUpdate?: boolean
  chrome?: { webview?: {
    postMessage(message: string): void
    addEventListener(type: 'message', listener: (event: MessageEvent) => void): void
    removeEventListener(type: 'message', listener: (event: MessageEvent) => void): void
  } }
}

export function savedSource() {
  return localStorage.getItem(sourceKey) || configuredSource
}

export function resetSource() {
  localStorage.removeItem(sourceKey)
  clearScheduleHistory()
}

function clearScheduleHistory() {
  localStorage.removeItem(checkedKey)
  localStorage.removeItem(pendingKey)
  updateReminder.value = ''
}

export function setUpdateInterval(hours: number) {
  if (!validInterval(hours)) return
  interval.value = hours
  localStorage.setItem(scheduleKey, String(hours))
  if (!hours) clearScheduleHistory()
}

export async function checkRelease(address: string, manual: boolean): Promise<Release | undefined> {
  const manifest = releaseUrl(address)
  const response = await fetch(manifest, {
    credentials: 'omit', cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(10000)
  })
  const candidate = parseRelease(JSON.parse(new TextDecoder().decode(await readLimited(response, 16 * 1024))), manifest)
  if (manual) {
    if (savedSource() !== manifest.href) clearScheduleHistory()
    localStorage.setItem(sourceKey, manifest.href)
  } else if (!interval.value || savedSource() !== address) {
    return
  }
  localStorage.setItem(checkedKey, String(Date.now()))
  if (isNewer(candidate.version, version)) {
    if (!manual) localStorage.setItem(pendingKey, candidate.version)
    return candidate
  }
  localStorage.removeItem(pendingKey)
  updateReminder.value = ''
}

export function startUpdateChecks() {
  let active = true
  let checking = false
  let retryAfter = 0
  const pending = localStorage.getItem(pendingKey)
  if (interval.value && pending) {
    try { if (isNewer(pending, version)) updateReminder.value = pending } catch { localStorage.removeItem(pendingKey) }
  }
  async function poll(startup = false) {
    const now = Date.now()
    const last = Number(localStorage.getItem(checkedKey))
    if (!interval.value || checking || now < retryAfter ||
        (last <= now && now - last < interval.value * 3600000)) return
    checking = true
    try {
      const release = await checkRelease(savedSource(), false)
      if (active && startup && release) updateReminder.value = release.version
    } catch {
      retryAfter = Date.now() + 5 * 60000
    } finally {
      checking = false
    }
  }
  void poll(true)
  const timer = window.setInterval(() => void poll(), 60000)
  return () => { active = false; window.clearInterval(timer) }
}
