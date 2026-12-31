/** Offline RootScript fixture. Never fund these public test seeds. */
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  blockhash,
  createKeyPairFromPrivateKeyBytes,
  getAddressFromPublicKey,
  getBase64EncodedWireTransaction,
  isSignerRole,
  isWritableRole,
  signTransaction,
} from '@solana/kit'
import { compileLegacy, kitInstruction } from './adapter.ts'
import { decodeInstruction, instruction, type Accounts } from './token-transfer.ts'

function object(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}

const request: unknown = JSON.parse(readFileSync(0, 'utf8'))
assert(object(request) && object(request.accounts))
const { programId, amounts } = request
const { source, destination, authority } = request.accounts
assert(typeof programId === 'string' && typeof request.blockhash === 'string')
assert(typeof source === 'string' && typeof destination === 'string' && typeof authority === 'string')
assert(Array.isArray(amounts) && amounts.length > 0 && amounts.length <= 8)
const accounts: Accounts = { source, destination, authority }
const payer = await createKeyPairFromPrivateKeyBytes(new Uint8Array(32).fill(37))
const owner = await createKeyPairFromPrivateKeyBytes(new Uint8Array(32).fill(38))
assert.equal(authority, await getAddressFromPublicKey(owner.publicKey))

const instructions = amounts.map((value: unknown) => {
  assert(typeof value === 'string' && /^(0|[1-9]\d{0,19})$/.test(value))
  const args = { amount: BigInt(value) }
  const ix = kitInstruction(instruction(programId, accounts, args))
  assert.deepEqual(decodeInstruction(ix.data), args)
  return ix
})
const lifetime = { blockhash: blockhash(request.blockhash), lastValidBlockHeight: 150n }
const tx = compileLegacy(await getAddressFromPublicKey(payer.publicKey), lifetime, instructions)
const signed = await signTransaction([payer, owner], tx)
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
