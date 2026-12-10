<script setup lang="ts">
import { ref } from 'vue'
import { Capacitor } from '@capacitor/core'

const platform = Capacitor.getPlatform()
const mobileHosts: Record<string, string> = { android: 'Android', ios: 'iPhone' }
const host = location.hostname === 'inventory.localhost'
  ? 'Windows'
  : (mobileHosts[platform] ?? '浏览器')

const endpoint = ref('https://api.nuget.org/v3/index.json')
const connection = ref('待测试')
const checking = ref(false)
const fileStatus = ref('尚未选择 BOM')
const csvPreview = ref('')
let selectedFile = 0

async function checkConnection() {
  checking.value = true
  connection.value = '正在连接…'
  const controller = new AbortController()
  const timeout = window.setTimeout(() => controller.abort(), 12_000)
  try {
    const url = new URL(endpoint.value)
    if (url.protocol !== 'https:') throw new Error('请输入 HTTPS 地址')
    const result = await fetch(url, {
      cache: 'no-store',
      credentials: 'omit',
      redirect: 'error',
      signal: controller.signal,
    })
    connection.value = result.ok ? `连接成功（HTTP ${result.status}）` : `服务返回 HTTP ${result.status}`
  } catch (error) {
    connection.value = error instanceof TypeError
      ? '连接失败，请检查地址、网络及服务的跨域配置'
      : `连接失败（${error instanceof Error ? error.message : '未知原因'}）`
  } finally {
    window.clearTimeout(timeout)
    checking.value = false
  }
}

async function pickBom(event: Event) {
  const input = event.currentTarget as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  const selection = ++selectedFile
  csvPreview.value = ''
  fileStatus.value = '正在读取…'
  try {
    const extension = file.name.split('.').pop()?.toLowerCase()
    if (extension !== 'csv' && extension !== 'xlsx') throw new Error('请选择 CSV 或 XLSX 文件')
    if (file.size === 0) throw new Error('文件是空的')
    if (file.size > 10 * 1024 * 1024) throw new Error('请选择 10 MiB 以内的验证样例')
    const bytes = new Uint8Array(await file.arrayBuffer())
    if (selection !== selectedFile) return
    if (extension === 'xlsx' && ![0x50, 0x4b, 0x03, 0x04].every((byte, index) => bytes[index] === byte)) {
      throw new Error('文件缺少 XLSX 容器标记')
    }
    if (extension === 'csv') csvPreview.value = new TextDecoder().decode(bytes).slice(0, 1200)
    fileStatus.value = `已读取 ${file.name}（${bytes.length} 字节）`
  } catch (error) {
    if (selection !== selectedFile) return
    fileStatus.value = `读取失败（${error instanceof Error ? error.message : '未知原因'}）`
  }
}
</script>

<template>
  <main>
    <header>
      <h1>元件库存与选型助手</h1>
      <p>{{ host }} 构建验证</p>
    </header>
    <section aria-labelledby="network">
      <h2 id="network">HTTPS 连接</h2>
      <form @submit.prevent="checkConnection">
        <label for="endpoint">测试地址</label>
        <input id="endpoint" v-model.trim="endpoint" type="url" required :disabled="checking">
        <button type="submit" :disabled="checking">测试连接</button>
      </form>
      <p id="connection-status" role="status">{{ connection }}</p>
    </section>
    <section aria-labelledby="bom">
      <h2 id="bom">BOM 文件</h2>
      <label for="bom-file">选择 CSV 或 XLSX 文件</label>
      <input id="bom-file" type="file" accept=".csv,.xlsx" @change="pickBom">
      <p id="file-status" role="status">{{ fileStatus }}</p>
      <pre v-if="csvPreview" aria-label="CSV 文本预览">{{ csvPreview }}</pre>
    </section>
  </main>
</template>
