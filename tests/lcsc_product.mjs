import assert from 'node:assert/strict'
import { readLcscProduct } from '../frontend/src/lcscProduct.ts'

const rows = [
  '名称：1x2P 间距:2.54mm 方针 直插',
  '型号：B-2100S02P-A110',
  '品牌：Ckmtw(灿科盟)',
  '封装：插件,P=2.54mm',
  '编号：C124375',
]
for (const separator of ['\n', '\r\n', '\\', ' ']) {
  const parsed = readLcscProduct(rows.join(separator))
  assert.equal(parsed.name, '1x2P 间距:2.54mm 方针 直插')
  assert.equal(parsed.model, 'B-2100S02P-A110')
  assert.equal(parsed.manufacturer, 'Ckmtw(灿科盟)')
  assert.equal(parsed.footprint, '插件,P=2.54mm')
  assert.equal(parsed.catalog_code, 'C124375')
}
assert.throws(() => readLcscProduct([...rows, '编号：C124376'].join('\n')), /多个/)
console.log('Copied LCSC product parsing passed')
