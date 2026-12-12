export async function verifyService(origin: string, pinned?: string) {
  const nonce = crypto.randomUUID()
  const response = await fetch(`${origin}/api/service-identity?nonce=${nonce}`, {
    cache: 'no-store', credentials: 'omit', redirect: 'error', signal: AbortSignal.timeout(10000),
  })
  if (response.status === 404 && !pinned) return undefined
  if (!response.ok) throw new Error('无法验证服务身份')
  const proof = await response.json()
  if (proof.origin !== origin || (pinned && proof.key !== pinned)) throw new Error('服务身份或公开地址不符，请检查地址。')
  const bytes = (value: string) => Uint8Array.from(atob(value), c => c.charCodeAt(0))
  const key = await crypto.subtle.importKey('raw', bytes(proof.key), 'Ed25519', false, ['verify'])
  const data = new TextEncoder().encode(`parts-ready/service/1\n${origin}\n${nonce}`)
  if (!await crypto.subtle.verify('Ed25519', key, bytes(proof.signature), data)) throw new Error('服务身份签名无效')
  return proof.key as string
}
