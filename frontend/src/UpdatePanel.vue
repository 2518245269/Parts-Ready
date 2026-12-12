<script setup lang="ts">
import { ref } from 'vue'
import { readLimited, verifyDownload } from './updates'
import type { Release } from './updates'
import { checkRelease, configuredSource, interval, officialSource, resetSource, savedSource, setUpdateInterval, updateHost, version } from './windowsUpdate'

const emit = defineEmits<{ close: [] }>()
const props = defineProps<{ checkOnOpen?: boolean }>()
const source = ref(savedSource())
const release = ref<Release>()
const busy = ref(false)
const error = ref('')
const notice = ref('')
const hours = ref(interval.value || 24)
const bridge = updateHost.chrome?.webview

function canInstall(candidate: Release) {
  const filename = `ComponentInventory-${candidate.version}-windows-x64.zip`
  return !!bridge && updateHost.inventoryCanInstallUpdate && source.value === officialSource &&
    candidate.file === filename && candidate.url === new URL(`./versions/${candidate.version}/${filename}`, officialSource).href
}

async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    await action()
  } catch (failure) {
    error.value = failure instanceof TypeError ? '无法连接更新源，请核对地址、网络和发布站点的跨域配置'
      : failure instanceof Error ? failure.message : '更新操作失败'
  } finally {
    busy.value = false
  }
}

async function check() {
  release.value = undefined
  release.value = await checkRelease(source.value, true)
  source.value = savedSource()
  if (!release.value) notice.value = `当前版本 ${version} 已是最新可用版本`
}

async function install() {
  const candidate = release.value
  if (!candidate || !bridge || !canInstall(candidate) ||
      !window.confirm(`安装 ${candidate.version} 并重启？请先保存正在编辑的内容。`)) return
  notice.value = '正在下载安装包，校验完成后应用会重启。'
  await new Promise<void>((_resolve, reject) => {
    function receive(event: MessageEvent) {
      if (typeof event.data !== 'string' || !event.data.startsWith('update.error:')) return
      bridge?.removeEventListener('message', receive)
      reject(new Error(event.data.slice('update.error:'.length)))
    }
    bridge.addEventListener('message', receive)
    bridge.postMessage(`update.install:${candidate.version}:${candidate.bytes}:${candidate.sha256}`)
  })
}

async function download() {
  const candidate = release.value
  if (!candidate) return
  const response = await fetch(candidate.url, { credentials: 'omit', cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(120000) })
  const bytes = await readLimited(response, candidate.bytes)
  await verifyDownload(bytes, candidate)
  const url = URL.createObjectURL(new Blob([bytes], { type: 'application/octet-stream' }))
  const link = document.createElement('a')
  link.href = url
  link.download = candidate.file
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 30000)
  notice.value = '文件已完成 SHA-256 校验，可以保存到本机'
}

function reset() {
  resetSource()
  source.value = configuredSource
  release.value = undefined
  notice.value = ''
  error.value = ''
}

if (props.checkOnOpen) void run(check)
</script>

<template>
  <main class="workspace">
    <section class="login">
      <div class="toolbar"><h1>Windows 更新</h1><button type="button" class="secondary" :disabled="busy" @click="emit('close')">返回</button></div>
      <p>当前版本 {{ version }}</p>
      <label><input type="checkbox" :checked="interval > 0" @change="setUpdateInterval(($event.target as HTMLInputElement).checked ? hours : 0)" /> 自动检查更新</label>
      <form v-if="interval" class="intake-links" @submit.prevent="setUpdateInterval(hours)">
        <label>检查间隔（小时）<input v-model.number="hours" type="number" required min="1" max="720" step="1" /></label>
        <button type="submit" class="secondary">保存间隔</button>
      </form>
      <form class="intake-links" @submit.prevent="run(check)">
        <label>更新源地址<input v-model.trim="source" type="url" required placeholder="https://发布站点/windows.json" @input="release = undefined" /></label>
        <button type="submit" :disabled="busy">{{ busy ? '处理中' : '检查新版本' }}</button>
        <button v-if="source !== configuredSource" type="button" class="secondary" :disabled="busy" @click="reset">恢复默认更新源</button>
      </form>
      <p v-if="notice" class="notice" role="status">{{ notice }}</p>
      <p v-if="error" class="notice error" role="alert">{{ error }}</p>
      <div v-if="release" class="intake-review">
        <h2>可用版本 {{ release.version }}</h2>
        <p class="release-notes">{{ release.notes }}</p>
        <p>{{ release.file }} · {{ Math.ceil(release.bytes / 1024) }} KB</p>
        <div class="actions">
          <button v-if="canInstall(release)" type="button" :disabled="busy" @click="run(install)">更新并重启</button>
          <button type="button" class="secondary" :disabled="busy" @click="run(download)">校验并下载</button>
        </div>
        <p v-if="!canInstall(release)">解压到新目录并启动新版，登录时沿用原仓库服务。</p>
      </div>
    </section>
  </main>
</template>
