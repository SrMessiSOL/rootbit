// The generated client handles the whole instruction. The SDK codec and
// independent Python model handle the body after the Anchor discriminator.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'
import { decode, decodePrefix, encode, struct, u64, utf8, vector } from '../../sdk/borsh.ts'

const favorites = struct({ number: u64, color: utf8(50), hobbies: vector(utf8(50), 5) })
const lever = struct({ name: utf8(64) })
const client = await import(pathToFileURL(process.argv[2]).href)
const { inputs, header, prefix } = JSON.parse(readFileSync(0, 'utf8'))

const results = inputs.map(({ program, hex, args, policy }) => {
  const prefs = program === 'favorites'
  const type = prefs ? favorites : lever
  const budget = prefs ? 336 : 68
  const raw = Buffer.from(hex, 'hex')
  const instruction = Buffer.concat([Buffer.from(header, 'hex'), raw])
  if (args === null) {
    assert.throws(() => decode(type, raw, budget))
    assert.throws(() => client.decodeInstruction(instruction))
    return null
  }
  const value = prefs ? { ...args, number: BigInt(args.number) } : args
  const fields = prefs ? { ...prefix, ...value } : { ...prefix, visitor: value.name }
  if (policy) {
    assert.throws(() => encode(type, value, budget), RangeError)
    assert.throws(() => decode(type, raw, budget), RangeError)
    assert.throws(() => client.encode(fields))
    assert.throws(() => client.decodeInstruction(instruction))
    return null
  }
  const body = Buffer.from(encode(type, value, budget))
  assert.deepEqual(body, raw)
  assert.deepEqual(decode(type, raw, budget), value)
  assert.deepEqual(Buffer.from(client.encode(fields)), instruction)
  assert.deepEqual({ ...client.decodeInstruction(instruction) }, fields)
  assert.throws(() => client.decodeInstruction(Buffer.concat([instruction, Buffer.of(0)])))
  if (prefs) {
    const allocation = Buffer.alloc(336, 0x71)
    body.copy(allocation)
    assert.deepEqual(decodePrefix(type, allocation, 336), { value, bytesRead: body.length })
  }
  return body.toString('hex')
})
process.stdout.write(JSON.stringify(results))
