import assert from 'node:assert/strict'
import { applyMarketDefault, collectProduct, decodeQueue, editItemLocation, editQueueQuantity,
  settleDraftLocations, settleDraftQuantities, validQuantity } from '../frontend/src/lcscQueue.ts'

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
const linked = sent.map(item => ({ ...item, draftId: 'current' }))
const fromSidebar = editQueueQuantity(linked, oneId, 6, 'current')
assert.equal(fromSidebar[0].quantity, 6)
const sentSix = new Map([[oneId, fromSidebar[0].quantityEdit]])
const laterEdit = editQueueQuantity(fromSidebar, oneId, 8, 'current')
assert.equal(settleDraftQuantities(laterEdit, 'current', [{ market_entry: oneId, quantity: 6 }], sentSix), laterEdit)
assert.equal(laterEdit[0].quantity, 8)
assert.equal(editQueueQuantity(laterEdit, oneId, 10, 'another')[0].quantity, 8)
const saved = settleDraftQuantities(laterEdit, 'current', [{ market_entry: oneId, quantity: 8 }],
  new Map([[oneId, laterEdit[0].quantityEdit]]))
assert.equal(saved[0].quantityEdit, undefined)
assert.equal(settleDraftQuantities(saved, 'current', [{ market_entry: oneId, quantity: 9 }])[0].quantity, 9)
const withDefault = applyMarketDefault(linked, 'current', 1)
assert.deepEqual(withDefault.map(item => item.location), [1, 1])
const changed = [editItemLocation(withDefault[0], 2, true), withDefault[1]]
assert.deepEqual(applyMarketDefault(changed, 'current', 3).map(item => item.location), [2, 3])
const enRoute = new Map([[oneId, changed[0].locationEdit]])
const movedAgain = [editItemLocation(changed[0], 3, true), changed[1]]
const oldReply = settleDraftLocations(movedAgain, 'current', [{ market_entry: oneId, location: 2, location_text: '' }], 1, enRoute)
assert.equal(oldReply[0].location, 3)
assert.equal(oldReply[0].locationEdit, movedAgain[0].locationEdit)
const cleared = [editItemLocation(movedAgain[0], null, true), movedAgain[1]]
assert.deepEqual(applyMarketDefault(cleared, 'current', 1).map(item => item.location), [null, 1])
console.log('LCSC queue passed: multi-product, quantity, deduplication, conflict and batch transport')
