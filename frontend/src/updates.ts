export type Release = {
  version: string
  notes: string
  file: string
  url: string
  sha256: string
  bytes: number
}

const MAX_ARTIFACT_BYTES = 100 * 1024 * 1024
const versionFormat = /^(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})$/

export function releaseUrl(input: string) {
  const url = new URL(input)
  if (url.protocol !== 'https:' || url.username || url.password || url.hash) {
    throw new Error('更新源须使用 HTTPS 地址')
  }
  return url
}

export function isNewer(available: string, current: string) {
  if (!versionFormat.test(available) || !versionFormat.test(current)) throw new Error('版本号须为三段数字')
  const a = available.split('.').map(Number)
  const b = current.split('.').map(Number)
  const difference = a.map((value, i) => value - b[i]).find(value => value !== 0)
  return (difference || 0) > 0
}

export function parseRelease(input: unknown, manifest: URL): Release {
  const value = input as Partial<Release> | null
  if (!value || typeof value.version !== 'string' || !versionFormat.test(value.version) ||
    typeof value.notes !== 'string' || value.notes.length > 4000 ||
    typeof value.url !== 'string' || typeof value.file !== 'string' ||
    !/^[a-zA-Z0-9._-]{1,120}\.(zip|msi)$/i.test(value.file) ||
    typeof value.sha256 !== 'string' || !/^[0-9a-f]{64}$/i.test(value.sha256) ||
    typeof value.bytes !== 'number' || !Number.isSafeInteger(value.bytes) ||
    value.bytes < 1 || value.bytes > MAX_ARTIFACT_BYTES) {
    throw new Error('更新清单缺少版本、文件大小或校验值，或格式无效')
  }
  const target = releaseUrl(new URL(value.url, manifest).href)
  if (target.origin !== manifest.origin) throw new Error('更新文件须与清单位于同一 HTTPS 来源')
  return { version: value.version, notes: value.notes, file: value.file, url: target.href,
    sha256: value.sha256.toLowerCase(), bytes: value.bytes }
}

export async function readLimited(response: Response, limit: number) {
  if (!response.ok || !response.body) throw new Error(`无法读取更新文件（HTTP ${response.status}）`)
  const reader = response.body.getReader()
  const chunks: Uint8Array<ArrayBuffer>[] = []
  let length = 0
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    length += value.byteLength
    if (length > limit) {
      await reader.cancel()
      throw new Error('返回内容超过允许的文件大小')
    }
    chunks.push(new Uint8Array(value))
  }
  const data = new Uint8Array(length)
  let offset = 0
  for (const chunk of chunks) {
    data.set(chunk, offset)
    offset += chunk.byteLength
  }
  return data
}

export async function verifyDownload(bytes: Uint8Array<ArrayBuffer>, release: Release) {
  const hash = await crypto.subtle.digest('SHA-256', bytes)
  const actual = Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, '0')).join('')
  if (bytes.byteLength !== release.bytes || actual !== release.sha256) {
    throw new Error('更新文件校验失败')
  }
}
