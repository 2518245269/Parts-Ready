import { readLcscProduct } from './lcscProduct.ts'
import type { LcscProduct } from './lcscProduct.ts'

export type QueueItem = { product: LcscProduct; quantity: number; key: string; id: string; draftId?: string }
const maximumQuantity = 2147483647
const keyText = (text: string) => text.normalize('NFKC').trim().toLowerCase()
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

export function queueKey(scope: string) { return `inventory.market-queue:${scope}` }

export function readQueue(scope: string): QueueItem[] {
  try {
    const stored = JSON.parse(localStorage.getItem(queueKey(scope)) || '[]')
    return Array.isArray(stored) ? stored : []
  } catch {
    return []
  }
}

export function updateQueue(scope: string, edit: (items: QueueItem[]) => QueueItem[]) {
  const result = edit(readQueue(scope))
  localStorage.setItem(queueKey(scope), JSON.stringify(result))
  return result
}

export function clearPosted(scope: string, ids: string[]) {
  if (ids.length) {
    const claimed = new Set(ids)
    updateQueue(scope, items => items.filter(item => !claimed.has(item.id)))
  }
}

export function collectProduct(items: QueueItem[], raw: string, limit: number) {
  const product = readLcscProduct(raw)
  if (!product.model) throw new Error('请在商城点「复制详情」，商品资料需要包含完整型号')
  const code = keyText(product.catalog_code)
  const model = keyText(product.model)
  const brand = keyText(product.manufacturer).split('(')[0].trim()
  const key = code || JSON.stringify([brand, model, keyText(product.footprint)])
  const existing = items.find(item => item.key === key ||
    (!code || !item.product.catalog_code) && model === keyText(item.product.model) &&
    brand === keyText(item.product.manufacturer).split('(')[0].trim() &&
    keyText(product.footprint) === keyText(item.product.footprint))
  if (existing && model !== keyText(existing.product.model)) throw new Error('相同商品编号出现两个型号，请核对后重新复制')
  if (existing) {
    if (!existing.product.catalog_code && code) {
      return { items: items.map(item => item === existing ? { ...item, product, key } : item), key, duplicate: true }
    }
    return { items, key: existing.key, duplicate: true }
  }
  if (items.length >= limit) throw new Error(`当前草稿最多还能放入 ${limit} 种商品，请先移除一项或带回草稿`)
  return { items: [...items, { product, quantity: 1, key, id: crypto.randomUUID() }], key, duplicate: false }
}

export function validQuantity(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= 1 && value <= maximumQuantity
}

export function decodeQueue(payload: string, limit: number): QueueItem[] {
  const data: unknown = JSON.parse(payload)
  if (!Array.isArray(data) || data.length === 0 || data.length > limit) throw new Error('选料列表超出草稿可用行数')
  let items: QueueItem[] = []
  for (const entry of data) {
    if (!entry || typeof entry.raw !== 'string' || !validQuantity(entry.quantity) ||
      typeof entry.id !== 'string' || !uuid.test(entry.id) || items.some(item => item.id === entry.id)) {
      throw new Error('请核对选料列表的商品及数量')
    }
    const result = collectProduct(items, entry.raw, limit)
    if (result.duplicate) throw new Error('选料列表中出现重复商品')
    items = result.items
    Object.assign(items[items.length - 1], { quantity: entry.quantity, id: entry.id })
  }
  return items
}
