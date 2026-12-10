import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { isNewer, parseRelease, readLimited, releaseUrl, verifyDownload } from '../frontend/src/updates.ts'

const manifest = releaseUrl('https://updates.example.test/releases/windows.json')
const content = new TextEncoder().encode('test zip payload')
const sample = {
  version: '0.4.0',
  notes: 'test release',
  file: 'inventory-0.4.0.zip',
  url: './inventory-0.4.0.zip',
  sha256: createHash('sha256').update(content).digest('hex'),
  bytes: content.length,
}
const release = parseRelease(sample, manifest)
assert.equal(release.url, 'https://updates.example.test/releases/inventory-0.4.0.zip')
assert.equal(isNewer('0.10.0', '0.9.9'), true)
assert.equal(isNewer('0.3.1', '0.3.1'), false)
assert.equal(isNewer('0.2.9', '0.3.1'), false)
assert.throws(() => releaseUrl('http://updates.example.test/windows.json'))
assert.throws(() => parseRelease({ ...sample, url: 'https://other.example.test/update.zip' }, manifest))
assert.throws(() => parseRelease({ ...sample, file: '../other.zip' }, manifest))
await verifyDownload(await readLimited(new Response(content), content.length), release)
await assert.rejects(verifyDownload(new Uint8Array(content.length), release), /校验失败/)
await assert.rejects(readLimited(new Response(content), 1), /超过/)
console.log('Windows update manifest, version ordering and artifact integrity passed')
