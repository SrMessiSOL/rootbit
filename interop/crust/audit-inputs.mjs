// Offline, data-only check of the original 35 pilot inputs. No VM or runtime receipts.
import assert from 'node:assert/strict'
import { createHash, createPublicKey, verify } from 'node:crypto'
import { readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

const directory = process.argv[2]
assert(directory, 'Supply the extracted pilot directory')
const program = 'Fg6PaFpoGXkYsidMpWTK6W2BeZ7FEfcYkg476zPFsLnS'
const pilotHash = 'f83276989e0f932b3a20bd6e2815b12be552efc655deecd5de5a7724c6b6b5b9'
const abiHash = '5e0403671df2250ee5ce96f05740bb9e0979e336c6e620519879ed81519c522b'
const fixtureHash = 'dd55f0dc247f850d844df9c3e41c340a61fa948a83307f10c39b551d92a1e825'
const elfHash = '7d77e39118dcf50ef72cde412f1a39a56f6376180baa54865e9d8f8c05763a46'
const blobs = { ts: '715fdcd394538297be861a8a0144631141756d63', rust: '94ffc31c893e79ec52863e56c71f5b0d86f05b92' }
const sha = bytes => createHash('sha256').update(bytes).digest('hex')
const file = name => readFileSync(join(directory, name))
function pinned(name, hash) {
  const bytes = file(name)
  assert.equal(sha(bytes), hash, name)
  return bytes
}
const pilot = JSON.parse(pinned('pilot-inputs.json', pilotHash))
const inputs = JSON.parse(pinned('peer-inputs.json', fixtureHash))
pinned('vault.so', elfHash)
pinned('vault.json', abiHash)
assert.deepEqual({ ...pilot, cases: pilot.cases.length }, {
  schema: 'rootbit-crust-runtime-v1', profile: 'experimental', vm: 'LiteSVM', solders: '0.29.0',
  program_id: program, elf_sha256: elfHash, abi_sha256: abiHash, peer_inputs_sha256: fixtureHash, cases: 35,
})
assert.equal(inputs.manifest, abiHash)
assert.equal(inputs.cases.length, 32)
const receipts = Object.entries(blobs).map(([lang, blob]) => {
  const bytes = file('peer-receipt-' + lang + '.json')
  assert.equal(createHash('sha1').update('blob ' + bytes.length + '\0').update(bytes).digest('hex'), blob, lang)
  const receipt = JSON.parse(bytes)
  assert.deepEqual({ ...receipt, cases: receipt.cases.length }, {
    profile: 'rootbit-abi-1', manifest: abiHash, cases: 32,
    errors: { unauthorized: 16, insufficient_funds: 17, invalid_amount: 18 },
  })
  return receipt.cases
})

function key(bytes) {
  assert.equal(bytes.length, 32)
  const alphabet = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
  let n = BigInt('0x' + bytes.toString('hex')), text = ''
  for (; n; n /= 58n) text = alphabet[Number(n % 58n)] + text
  for (const b of bytes) {
    if (b !== 0) break
    text = '1' + text
  }
  return text
}

// Every compact length in this fixed legacy fixture is less than 128.
// Require that precise one-byte representation and consume the whole message.
function decode(raw, roles, count) {
  let offset = 0
  function take(length) {
    assert(offset + length <= raw.length, 'truncated transaction')
    const start = offset
    offset += length
    return raw.subarray(start, offset)
  }
  const byte = () => take(1)[0]
  assert.equal(byte(), 2, 'signature count')
  const signatures = [take(64), take(64)]
  const message = raw.subarray(offset)
  assert.deepEqual([...take(3)], [2, 1, 2], 'legacy signing and write privileges')
  assert.equal(byte(), 5, 'static account count')
  const keys = Array.from({ length: 5 }, () => take(32))
  const names = keys.map(key)
  assert.deepEqual(names.slice(0, 3), roles.slice(0, 3), 'payer, delegate and writable vault')
  assert.deepEqual(names.slice(3).sort(), [roles[3], program].sort(), 'readonly mint and program')
  const blockhash = key(take(32))
  assert.equal(byte(), count, 'instruction count')
  const instructions = Array.from({ length: count }, () => {
    assert.equal(names[byte()], program, 'program ID')
    assert.equal(byte(), 4, 'instruction account count')
    const metas = [...take(4)].map(i => [names[i], i < 2, i === 0 || i === 2])
    assert.deepEqual(metas.map(m => m[0]), roles, 'instruction account order')
    assert.equal(byte(), 41, 'payload size')
    return { metas, data: take(41) }
  })
  assert.equal(offset, raw.length, 'trailing bytes')
  signatures.forEach((signature, i) => {
    const signer = createPublicKey({ format: 'jwk', key: {
      kty: 'OKP', crv: 'Ed25519', x: keys[i].toString('base64url'),
    } })
    assert(verify(null, message, signer, signature), 'signature ' + i)
  })
  return { instructions, blockhash }
}

const ordered = ['authority', 'delegate', 'vault', 'mint']
const fixtureKeys = Object.fromEntries(inputs.accounts.map(a => [a.name, a.key]))
const roles = pilot.cases[0].initial_accounts.map(a => a.address)
assert.equal(new Set([...roles, program]).size, 5)
assert.equal(roles[2], key(Buffer.alloc(32, 33)))
assert.equal(roles[3], key(Buffer.alloc(32, 36)))
const zero = inputs.cases.findIndex(a => a.amount === '0')
const one = inputs.cases.findIndex(a => a.amount === '1')
assert(zero >= 0 && one >= 0)

function match(ix, index, receipt) {
  const args = inputs.cases[index]
  const data = Buffer.alloc(41)
  data.writeBigUInt64LE(BigInt(args.amount))
  data.writeUInt8(args.bump, 8)
  assert.match(args.owner, /^[a-f0-9]{64}$/i)
  data.set(Buffer.from(args.owner, 'hex'), 9)
  assert.deepEqual(receipt.args, args, 'Crust arguments')
  assert.equal(receipt.wire, data.toString('hex'), 'Crust payload')
  assert.deepEqual(ix.data, data, 'signed payload')
  const metas = receipt.metas.map(([name, address, signer, writable], i) => {
    assert.equal(name, ordered[i], 'Crust account order')
    assert.equal(address, fixtureKeys[name], 'Crust fixture role')
    return [roles[i], signer, writable]
  })
  assert.deepEqual(metas, ix.metas, 'Crust privileges')
}

function audit(row, id) {
  assert.equal(row.id, id, 'ordinal')
  const indices = id < 32 ? [id] : [[zero], [one], [one, one]][id - 32]
  assert.deepEqual(row.instruction_cases, indices, 'instruction mapping')
  const raw = Buffer.from(row.signed_tx_b64, 'base64')
  assert.equal(raw.toString('base64'), row.signed_tx_b64)
  assert.equal(sha(raw), row.transaction_sha256)
  const { instructions, blockhash } = decode(raw, roles, indices.length)
  instructions.forEach((ix, i) => {
    for (const receipt of receipts) match(ix, indices[i], receipt[indices[i]])
  })
  assert.deepEqual(row.initial_accounts.map(a => a.address), roles, 'initial account roles')
  row.initial_accounts.forEach((a, i) => {
    assert.equal(a.owner, i === 2 ? program : '1'.repeat(32), 'initial owner')
    assert.equal(a.lamports, i === 2 ? '100000000' : '1000000000', 'initial lamports')
    assert.equal(a.executable, false)
    if (i !== 2) assert.equal(a.data_b64, '')
  })
  const vault = Buffer.from(row.initial_accounts[2].data_b64, 'base64')
  assert.equal(vault.length, 41)
  assert.equal(vault[8], 27)
  const holder = key(vault.subarray(9))
  assert.equal(holder, roles[id === 32 ? 1 : 0], 'vault holder')
  const initial = vault.readBigUInt64LE()
  assert.equal(initial, id < 32 ? (1n << 64n) - 1n : id === 34 ? 1n : 0n, 'vault balance')
  // Model only. A failed transaction discards all earlier debits.
  let balance = initial, error = null, failed = null
  for (const [i, ix] of instructions.entries()) {
    const amount = ix.data.readBigUInt64LE()
    error = holder !== roles[0] ? 16 : amount === 0n ? 18 : amount > balance ? 17 : null
    if (error !== null) { failed = i; break }
    balance -= amount
  }
  return { id, indices, transaction_sha256: sha(raw), blockhash, expected_error: error,
    expected_failed_instruction: failed, expected_rollback: failed === 1,
    expected_balance: String(error === null ? balance : initial) }
}

const cases = pilot.cases.map(audit)
assert.equal(new Set(cases.map(c => c.blockhash)).size, 1)
assert.equal(cases.filter(c => c.expected_error === null).length, 28)
assert.equal(cases.filter(c => c.expected_error === 18).length, 4)
assert.deepEqual(cases.slice(32).map(c => [c.expected_error, c.expected_failed_instruction,
  c.expected_balance, c.expected_rollback]), [[16, 0, '0', false], [17, 0, '0', false], [17, 1, '1', true]])

// Exercise the parser, signature checks, role substitution and state model after pinning.
const controls = []
function reject(name, run) {
  assert.throws(run, new RegExp(name))
  controls.push(name)
}
const valid = Buffer.from(pilot.cases[0].signed_tx_b64, 'base64')
for (const [name, offset] of [['signature 0', 1], ['signature 1', 65],
  ['legacy signing and write privileges', 131], ['instruction account order', valid.length - 46]]) {
  const raw = Buffer.from(valid)
  raw[offset] ^= 1
  reject(name, () => decode(raw, roles, 1))
}
reject('trailing bytes', () => decode(Buffer.concat([valid, Buffer.alloc(1)]), roles, 1))
const ix = decode(valid, roles, 1).instructions[0]
const altered = structuredClone(receipts[0][0])
altered.metas[1][3] = true
reject('Crust privileges', () => match(ix, 0, altered))
reject('Crust payload', () => match(ix, 0, { ...receipts[1][0], wire: '00' }))
reject('instruction mapping', () => audit({ ...pilot.cases[34], instruction_cases: [one] }, 34))
reject('vault holder', () => audit({ ...pilot.cases[32], initial_accounts: pilot.cases[33].initial_accounts }, 32))
reject('vault balance', () => audit({ ...pilot.cases[34], initial_accounts: pilot.cases[33].initial_accounts }, 34))

const report = { scope: 'Input audit and expected outcomes only. No runtime comparison.',
  node: process.version, inputs_sha256: pilotHash, elf_sha256: elfHash, abi_sha256: abiHash,
  peer_inputs_sha256: fixtureHash, crust_receipt_blobs: blobs, cases,
  instructions: cases.reduce((n, c) => n + c.indices.length, 0),
  signatures_checked: cases.length * 2, rejected_controls: controls }
writeFileSync(join(directory, 'input-audit.json'), JSON.stringify(report, null, 2) + '\n')
console.log('Crust pilot inputs only:', cases.length, 'transactions,', report.instructions, 'instructions,',
  report.signatures_checked, 'signature checks,', controls.length, 'rejected controls. No runtime comparison.')
