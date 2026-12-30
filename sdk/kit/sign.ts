/** GitHub Actions fixture only. Both key pairs are public test data. Never fund them. */
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  AccountRole,
  blockhash,
  createKeyPairFromPrivateKeyBytes,
  getAddressFromPublicKey,
  getBase64EncodedWireTransaction,
  isSignerRole,
  isWritableRole,
  signTransaction,
} from '@solana/kit'
import { compileLegacy, kitInstruction } from './adapter.ts'
import * as counter from './counter.ts'
import * as move from './move.ts'

type Request = {
  programId: string
  blockhash: string
  amounts: string[]
} & (
  | { program: 'counter'; accounts: counter.Accounts }
  | { program: 'move'; accounts: move.Accounts }
)

function object(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}

function parse(value: unknown): Request {
  if (!object(value) || !object(value.accounts)) throw new TypeError('Expected a fixture with accounts')
  const { program, programId, blockhash, amounts, accounts } = value
  if (typeof programId !== 'string' || typeof blockhash !== 'string') {
    throw new TypeError('Expected a program address and blockhash')
  }
  if (!Array.isArray(amounts) || !amounts.length ||
      !amounts.every(x => typeof x === 'string' && /^(0|[1-9]\d{0,19})$/.test(x))) {
    throw new TypeError('Expected unsigned decimal strings')
  }
  if (program === 'counter' && typeof accounts.state === 'string') {
    return { program, programId, blockhash, amounts, accounts: { state: accounts.state } }
  }
  if (program === 'move' && typeof accounts.source === 'string' && typeof accounts.destination === 'string') {
    return { program, programId, blockhash, amounts,
             accounts: { source: accounts.source, destination: accounts.destination } }
  }
  throw new TypeError('Unexpected program or account layout')
}

function checkAdapter(programId: string, key: string) {
  const roles = [
    AccountRole.READONLY, AccountRole.WRITABLE,
    AccountRole.READONLY_SIGNER, AccountRole.WRITABLE_SIGNER,
  ]
  for (const role of roles) {
    const keys = [{ pubkey: key, isSigner: isSignerRole(role), isWritable: isWritableRole(role) }]
    const data = Buffer.from([1, 2, 3])
    const ix = kitInstruction({ programId, keys, data })
    data.fill(0)
    assert.deepEqual(ix.accounts, [{ address: key, role }])
    assert.deepEqual(Array.from(ix.data), [1, 2, 3])
    assert.throws(() => kitInstruction({ programId: '0', keys, data }))
    assert.throws(() => kitInstruction({ programId, keys: [{ ...keys[0], pubkey: '0' }], data }))
  }
  const max = (1n << 64n) - 1n
  assert.deepEqual(counter.decodeInstruction(counter.encode({ amount: max })), { amount: max })
  assert.throws(() => move.encode({ amount: max + 1n }), RangeError)
  assert.throws(() => move.instruction(programId, { source: key, destination: key }, { amount: 1n }),
                /Duplicate account/)
}

const request = parse(JSON.parse(readFileSync(0, 'utf8')))
const payer = await createKeyPairFromPrivateKeyBytes(new Uint8Array(32))
const actor = await createKeyPairFromPrivateKeyBytes(new Uint8Array(32).fill(1))
const actorAddress = await getAddressFromPublicKey(actor.publicKey)
assert.equal(request.program === 'counter' ? request.accounts.state : request.accounts.source, actorAddress)
checkAdapter(request.programId, actorAddress)

const instructions = request.amounts.map(value => {
  const args = { amount: BigInt(value) }
  const wire = request.program === 'counter'
    ? counter.instruction(request.programId, request.accounts, args)
    : move.instruction(request.programId, request.accounts, args)
  const ix = kitInstruction(wire)
  const decode = request.program === 'counter' ? counter.decodeInstruction : move.decodeInstruction
  assert.deepEqual(decode(ix.data), args)
  return ix
})

// A fixture lifetime is enough for this offline bank. The height is not serialized.
const lifetime = { blockhash: blockhash(request.blockhash), lastValidBlockHeight: 150n }
const tx = compileLegacy(await getAddressFromPublicKey(payer.publicKey), lifetime, instructions)
const signed = await signTransaction([payer, actor], tx)
console.log(JSON.stringify({
  transaction: getBase64EncodedWireTransaction(signed),
  message: Buffer.from(Uint8Array.from(signed.messageBytes)).toString('base64'),
  instructions: instructions.map(ix => ({
    programId: ix.programAddress,
    keys: ix.accounts.map(({ address: pubkey, role }) => ({
      pubkey, isSigner: isSignerRole(role), isWritable: isWritableRole(role),
    })),
    data: Buffer.from(ix.data).toString('hex'),
  })),
}))
