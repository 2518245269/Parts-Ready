import assert from 'node:assert/strict'
import { collectProduct, decodeQueue, validQuantity } from '../frontend/src/lcscQueue.ts'

const product = (model, code) => `名称：方针\n型号：${model}\n品牌：Ckmtw\n封装：插件,P=2.54mm\n编号：${code}`
const twoPin = product('B-2100S02P-A110', 'C124375')
const threePin = product('B-2100S03P-A110', 'C124376')
const first = collectProduct([], twoPin, 2)
assert.equal(first.items[0].quantity, 1)
first.items[0].quantity = 4
const next = collectProduct(first.items, threePin, 2)
assert.equal(next.items.length, 2)
const duplicate = collectProduct(next.items, twoPin, 2)
assert.equal(duplicate.duplicate, true)
assert.equal(duplicate.items[0].quantity, 4)
assert.throws(() => collectProduct(next.items, product('B-2100S03P-A110', 'C124375'), 2), /两个型号/)
assert.throws(() => collectProduct(next.items, product('B-2100S04P-A110', 'C124377'), 2), /最多/)
assert.throws(() => collectProduct(next.items, 'C124375', 2), /完整型号/)
assert.equal(validQuantity(0), false)
assert.equal(validQuantity(4.5), false)
const oneId = next.items[0].id
const twoId = next.items[1].id
const sent = decodeQueue(JSON.stringify([{ raw: twoPin, quantity: 4, id: oneId }, { raw: threePin, quantity: 7, id: twoId }]), 2)
assert.deepEqual(sent.map(item => item.quantity), [4, 7])
assert.throws(() => decodeQueue(JSON.stringify([{ raw: twoPin, quantity: 4, id: oneId }, { raw: twoPin, quantity: 7, id: twoId }]), 2), /重复/)
console.log('LCSC queue passed: multi-product, quantity, deduplication, conflict and batch transport')
