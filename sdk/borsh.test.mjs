import assert from 'node:assert/strict'
import { decode, decodePrefix, encode, struct, u8, u32, u64, utf8, vector } from './borsh.ts'

const packet = struct({ tag: u8, items: vector(u32, 2), name: utf8(4) })
const value = { tag: 2, items: [0x12345678, 0xffffffff], name: '🌱' }
const wire = Buffer.from('02 02000000 78563412 ffffffff 04000000 f09f8cb1'.replaceAll(' ', ''), 'hex')
const padded = Buffer.concat([Buffer.of(7), wire, Buffer.of(99)]).subarray(1)
assert.deepEqual(Buffer.from(encode(packet, value, wire.length)), wire)
assert.deepEqual(decode(packet, padded.subarray(0, wire.length), wire.length), value)
assert.deepEqual(decodePrefix(packet, padded, padded.length), { value, bytesRead: wire.length })
assert.throws(() => decode(packet, padded, padded.length), /Trailing/)
assert.throws(() => decode(packet, wire, wire.length - 1), RangeError)
assert.throws(() => encode(packet, value, wire.length - 1), RangeError)
assert.throws(() => encode(packet, { ...value, extra: 0 }, 100), TypeError)
assert.throws(() => encode(packet, { ...value, items: [1, 2, 3] }, 100), RangeError)
assert.throws(() => encode(packet, { ...value, name: '🌱a' }, 100), RangeError)
assert.throws(() => encode(u64, -1n, 8), RangeError)
assert.throws(() => encode(u64, 1n << 64n, 8), RangeError)
assert.throws(() => encode(u64, 17, 8), RangeError)
assert.throws(() => encode(u8, 256, 1), RangeError)
assert.throws(() => encode(u32, 0.5, 4), RangeError)
assert.throws(() => encode(utf8(8), '\ud800', 12), TypeError)
assert.throws(() => utf8(-1), RangeError)
assert.throws(() => vector(u8, 2 ** 32), RangeError)
for (const type of [utf8(0xffffffff), vector(u8, 0xffffffff), vector(utf8(50), 0xffffffff)])
  assert.throws(() => decode(type, Buffer.from('ffffffff', 'hex'), 4), RangeError)
for (const hex of ['02000000c080', '03000000eda080', '0100000080', '03000000f09f8c'])
  assert.throws(() => decode(utf8(8), Buffer.from(hex, 'hex'), 12), TypeError)
for (let i = 0; i < wire.length; i++)
  assert.throws(() => decode(packet, wire.subarray(0, i), wire.length))
for (const text of ['', 'a\0b', '\ufeff', 'é', 'e\u0301', '🦊']) {
  const type = utf8(4)
  assert.equal(decode(type, encode(type, text, 8), 8), text)
}
