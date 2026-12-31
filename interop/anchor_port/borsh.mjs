// Bridge for the signed Anchor replay. The Python model supplies independent
// bytes and values. Return SDK bytes only for messages the SDK accepts.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { decode, decodePrefix, encode, struct, u64, utf8, vector } from '../../sdk/borsh.ts'

const favorites = struct({ number: u64, color: utf8(50), hobbies: vector(utf8(50), 5) })
const lever = struct({ name: utf8(64) })
const inputs = JSON.parse(readFileSync(0, 'utf8'))

const results = inputs.map(({ program, hex, args, policy }) => {
  const prefs = program === 'favorites'
  const type = prefs ? favorites : lever
  const budget = prefs ? 336 : 68
  const raw = Buffer.from(hex, 'hex')
  if (args === null) {
    assert.throws(() => decode(type, raw, budget))
    return null
  }
  const value = prefs ? { ...args, number: BigInt(args.number) } : args
  if (policy) {
    assert.throws(() => encode(type, value, budget), RangeError)
    assert.throws(() => decode(type, raw, budget), RangeError)
    return null
  }
  const body = Buffer.from(encode(type, value, budget))
  assert.deepEqual(body, raw)
  assert.deepEqual(decode(type, raw, budget), value)
  if (prefs) {
    const allocation = Buffer.alloc(336, 0x71)
    body.copy(allocation)
    assert.deepEqual(decodePrefix(type, allocation, 336), { value, bytesRead: body.length })
  }
  return body.toString('hex')
})
process.stdout.write(JSON.stringify(results))
