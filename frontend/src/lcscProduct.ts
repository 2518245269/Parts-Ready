export type LcscProduct = {
  name: string; model: string; manufacturer: string; footprint: string
  catalog_code: string; catalog_url: string; raw: string
}

const labels = {
  '名称': 'name', '商品名称': 'name', '型号': 'model', '厂家型号': 'model', '品牌': 'manufacturer',
  '封装': 'footprint', '封装规格': 'footprint', '编号': 'catalog_code', '商品编号': 'catalog_code',
  '立创编号': 'catalog_code', 'C编号': 'catalog_code', '商品链接': 'catalog_url', '链接': 'catalog_url',
} as const
const limits = { name: 120, model: 160, manufacturer: 120, footprint: 80, catalog_code: 21, catalog_url: 500 }
const separator = new RegExp(`(?:^|[\\r\\n\\\\\\t]+|\\s+)\\s*(${Object.keys(labels).sort((a, b) => b.length - a.length).join('|')})\\s*[:：]\\s*`, 'g')

export const blankProduct = (): LcscProduct => ({
  name: '', model: '', manufacturer: '', footprint: '', catalog_code: '', catalog_url: '', raw: '',
})

export function readLcscProduct(input: string): LcscProduct {
  const raw = input.trim()
  if (!raw || raw.length > 2000) throw new Error('请粘贴一件商品的完整资料，最多 2000 字')
  const product = blankProduct()
  product.raw = raw
  const markers = [...raw.matchAll(separator)]
  if (!markers.length) {
    const code = /^C\d{1,20}$/i.exec(raw)?.[0] ||
      /^https:\/\/www\.lcsc\.com\/product-detail\/(C\d{1,20})\.html(?:[?#][^\s]*)?$/i.exec(raw)?.[1]
    if (!code) throw new Error('未识别商品资料，请粘贴商城复制的整段信息')
    product.catalog_code = code.toUpperCase()
    return product
  }
  for (let i = 0; i < markers.length; i++) {
    const match = markers[i]
    const key = labels[match[1] as keyof typeof labels]
    const value = raw.slice(match.index + match[0].length, markers[i + 1]?.index).trim()
    if (product[key] && product[key] !== value) throw new Error(`发现多个「${match[1]}」，请每次粘贴一件商品`)
    if (value.length > limits[key]) throw new Error(`「${match[1]}」超过可录入长度`)
    product[key] = value
  }
  if (product.catalog_code && !/^C\d{1,20}$/i.test(product.catalog_code)) throw new Error('商品编号格式有误')
  if (product.catalog_url && !/^https:\/\/(?:item\.szlcsc\.com\/\d+\.html|www\.lcsc\.com\/product-detail\/C\d+\.html)(?:[?#][^\s]*)?$/.test(product.catalog_url)) {
    throw new Error('请使用立创商品详情页链接')
  }
  if (!product.model && !product.catalog_code) throw new Error('商品资料中需要包含型号或编号')
  product.catalog_code = product.catalog_code.toUpperCase()
  return product
}

