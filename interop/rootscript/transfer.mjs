// Run from the generated artifact with node transfer.mjs < transfer.json
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { decodeInstruction, encode, idl, instruction } from './token-transfer.mts'
import { toKit, toWeb3 } from './sdk.mts'

const { programId, accounts, amounts } = JSON.parse(readFileSync(0, 'utf8'))
const build = amount => instruction(programId, accounts, { amount })
const hex = bytes => Buffer.from(bytes).toString('hex')

// Keep amounts lossless at the JSON boundary.
assert.deepEqual(idl, JSON.parse(readFileSync(new URL('./token-transfer.idl', import.meta.url))))
assert.equal(hex(encode({ amount: 0x0102030405060708n })), '0807060504030201')
const max = (1n << 64n) - 1n
assert.deepEqual(decodeInstruction(build(max).data), { amount: max })
for (const bad of [-1n, max + 1n, 1]) assert.throws(() => build(bad), /u64/)
assert.throws(() => decodeInstruction(new Uint8Array(7)), /decodeInstruction length/)
assert.throws(() => instruction(programId, { ...accounts, destination: accounts.source },
                                { amount: 1n }), /Duplicate account/)

// Exercise the adapter contracts without pulling in a wallet or RPC client.
class Key {
  constructor(address) { this.address = address }
}
const transfers = amounts.map(value => {
  assert.match(value, /^[0-9]+$/)
  const amount = BigInt(value)
  const ix = build(amount)
  assert.deepEqual(decodeInstruction(ix.data), { amount })
  const web3 = toWeb3(ix, Key, bytes => Buffer.from(bytes))
  const kit = toKit(ix, address => address)
  assert.equal(web3.programId.address, ix.programId)
  assert.equal(kit.programAddress, ix.programId)
  assert.deepEqual(kit.accounts, ix.keys.map(({ pubkey, isSigner, isWritable }) => ({
    address: pubkey,
    role: isSigner ? (isWritable ? 3 : 2) : (isWritable ? 1 : 0)
  })))
  assert.deepEqual(kit.data, ix.data)
  const keys = web3.keys.map(({ pubkey, ...flags }) => ({ pubkey: pubkey.address, ...flags }))
  assert.deepEqual(keys, ix.keys)
  assert.equal(hex(web3.data), hex(ix.data))
  return { programId: web3.programId.address, keys, data: hex(web3.data) }
})
console.log(JSON.stringify(transfers, null, 2))
