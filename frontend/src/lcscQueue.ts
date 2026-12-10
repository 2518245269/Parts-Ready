import { readLcscProduct } from './lcscProduct.ts'
import type { LcscProduct } from './lcscProduct.ts'

export type QueueItem = {
  product: LcscProduct; quantity: number; key: string; id: string; draftId?: string; quantityEdit?: string
  location?: number | null; locationOverride?: boolean; locationEdit?: string
}
type DraftQuantity = { market_entry?: string | null; quantity: unknown }
type DraftLocation = { market_entry?: string | null; location: number | ''; location_text: string }
export type MarketLocation = { id: number; name: string }
const maximumQuantity = 2147483647
const keyText = (text: string) => text.normalize('NFKC').trim().toLowerCase()
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

export function queueKey(scope: string) { return `inventory.market-queue:${scope}` }
export function locationCatalogKey(scope: string) { return `inventory.market-locations:${scope}` }
export function defaultLocationKey(scope: string, draft: string) { return `inventory.market-default:${scope}:${draft}` }

export function readLocationCatalog(scope: string): MarketLocation[] {
  try {
    const items = JSON.parse(localStorage.getItem(locationCatalogKey(scope)) || '[]')
    return Array.isArray(items) ? items : []
  } catch { return [] }
}

export function readDefaultLocation(scope: string, draft: string): number | null | undefined {
  const current = localStorage.getItem(defaultLocationKey(scope, draft))
  if (current === null) return undefined
  return /^[1-9]\d*$/.test(current) ? Number(current) : null
}

export function setDefaultLocation(scope: string, draft: string, location: number | null) {
  localStorage.setItem(defaultLocationKey(scope, draft), String(location ?? ''))
}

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

export function editQueueQuantity(items: QueueItem[], id: string, quantity: number, expectedDraft?: string) {
  return items.map(item => {
    if (item.id !== id || item.quantity === quantity || (expectedDraft && item.draftId !== expectedDraft)) return item
    return { ...item, quantity, quantityEdit: item.draftId ? crypto.randomUUID() : undefined }
  })
}

export function editItemLocation(item: QueueItem, location: number | null, override: boolean): QueueItem {
  if (item.location === location && Boolean(item.locationOverride) === override) return item
  return {
    ...item, location, locationOverride: override,
    locationEdit: item.draftId && item.location !== location ? crypto.randomUUID() : item.locationEdit,
  }
}

export function applyMarketDefault(items: QueueItem[], draft: string, location: number | null) {
  return items.map(item => (!item.draftId || item.draftId === draft) && !item.locationOverride
    ? editItemLocation(item, location, false) : item)
}

export function settleDraftLocations(items: QueueItem[], draft: string, rows: DraftLocation[],
  defaultLocation: number | null, sent = new Map<string, string>()) {
  const locations = new Map(rows.filter(row => row.location || !row.location_text)
    .map(row => [row.market_entry, row.location || null]))
  let changed = false
  const next = items.map(item => {
    const location = locations.get(item.id)
    if (item.draftId !== draft || location === undefined) return item
    if (item.locationEdit) {
      if (sent.get(item.id) !== item.locationEdit || item.location !== location) return item
      changed = true
      return { ...item, locationEdit: undefined }
    }
    if (item.location === location) return item
    changed = true
    // Existing explicit allocations should survive a later change to the batch default.
    return { ...item, location, locationOverride: item.locationOverride ||
      (item.location === undefined && location !== null) || location !== defaultLocation }
  })
  return changed ? next : items
}

export function settleDraftQuantities(items: QueueItem[], draftId: string, rows: DraftQuantity[], sent = new Map<string, string>()) {
  const quantities = new Map(rows.map(row => [row.market_entry, row.quantity]))
  let changed = false
  const next = items.map(item => {
    if (item.draftId !== draftId) return item
    const quantity = quantities.get(item.id)
    if (!validQuantity(quantity)) return item
    if (item.quantityEdit) {
      if (sent.get(item.id) !== item.quantityEdit || item.quantity !== quantity) return item
      changed = true
      return { ...item, quantityEdit: undefined }
    }
    if (item.quantity === quantity) return item
    changed = true
    return { ...item, quantity }
  })
  return changed ? next : items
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
