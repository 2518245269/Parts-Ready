<script setup lang="ts">
import { ref } from 'vue'
import { isNewer, parseRelease, readLimited, releaseUrl, verifyDownload } from './updates'
import type { Release } from './updates'

const emit = defineEmits<{ close: [] }>()
const version = import.meta.env.VITE_INVENTORY_VERSION || '0.3.1'
const officialSource = 'https://raw.githubusercontent.com/2518245269/Parts-Ready/refs/heads/codex/windows-updates/windows.json'
const configured = import.meta.env.VITE_INVENTORY_UPDATE_MANIFEST || officialSource
const source = ref(localStorage.getItem('inventory.update-manifest') || configured)
const release = ref<Release>()
const busy = ref(false)
const error = ref('')
const notice = ref('')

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
  const manifest = releaseUrl(source.value)
  const response = await fetch(manifest, { credentials: 'omit', cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(10000) })
  const text = new TextDecoder().decode(await readLimited(response, 16 * 1024))
  const candidate = parseRelease(JSON.parse(text), manifest)
  localStorage.setItem('inventory.update-manifest', manifest.href)
  if (isNewer(candidate.version, version)) release.value = candidate
  else notice.value = `当前版本 ${version} 已是最新可用版本`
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

function resetSource() {
  localStorage.removeItem('inventory.update-manifest')
  source.value = configured
  release.value = undefined
  notice.value = ''
  error.value = ''
}
</script>

<template>
  <main class="workspace">
    <section class="login">
      <div class="toolbar"><h1>Windows 更新</h1><button type="button" class="secondary" :disabled="busy" @click="emit('close')">返回</button></div>
      <p>当前版本 {{ version }}</p>
      <form class="intake-links" @submit.prevent="run(check)">
        <label>更新源地址<input v-model.trim="source" type="url" required placeholder="https://发布站点/windows.json" @input="release = undefined" /></label>
        <button type="submit" :disabled="busy">{{ busy ? '处理中' : '检查新版本' }}</button>
        <button v-if="source !== configured" type="button" class="secondary" :disabled="busy" @click="resetSource">恢复默认更新源</button>
      </form>
      <p v-if="notice" class="notice" role="status">{{ notice }}</p>
      <p v-if="error" class="notice error" role="alert">{{ error }}</p>
      <div v-if="release" class="intake-review">
        <h2>可用版本 {{ release.version }}</h2>
        <p class="release-notes">{{ release.notes }}</p>
        <p>{{ release.file }} · {{ Math.ceil(release.bytes / 1024) }} KB</p>
        <button type="button" :disabled="busy" @click="run(download)">校验并下载</button>
        <p>解压到新目录并启动新版，登录时沿用原仓库服务。</p>
      </div>
    </section>
  </main>
</template>
