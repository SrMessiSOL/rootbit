/** CI replay only. Keys are public seeds supplied by the offline custody fixture. */
import assert from 'node:assert/strict'
import { createInterface } from 'node:readline'
import {
  address, blockhash, createKeyPairFromPrivateKeyBytes, getAddressEncoder,
  getAddressFromPublicKey, getBase64EncodedWireTransaction, getProgramDerivedAddress,
  isSignerRole, isWritableRole, signTransaction,
} from '@solana/kit'
import { compileLegacy, kitInstruction } from './adapter.ts'
import type { WireInstruction } from './sdk.ts'
import { link } from './custody-clients.ts'

type Call = {
  programId: string
  route: string
  fields: Record<string, number | string>
  accounts: Record<string, string>
}
type Control = { route: null; programId: string; keys: WireInstruction['keys']; data: string }
type Request = {
  program: string
  programId: string
  mint: string
  payer: string
  blockhash: string
  instructions: (Call | Control)[]
  signers: { pubkey: string; seed: number }[]
}
type Layout = {
  program: string
  accounts: readonly { name: string; address: string | null }[]
  inputs: readonly { name: string; type: 'u8' | 'u64' }[]
}
type Keys<A extends Layout> = Record<Extract<A['accounts'][number], { address: null }>['name'], string>
type Args<A extends Layout> = {
  [F in A['inputs'][number] as F['name']]: F['type'] extends 'u8' ? number : bigint
}

function decimal(value: unknown) {
  assert(typeof value === 'string' && /^(0|[1-9]\d{0,19})$/.test(value))
  const amount = BigInt(value)
  assert(amount <= 0xffffffffffffffffn)
  return amount
}

function validate<A extends Layout>(
  idl: A, values: { keys: Record<string, string>; args: Record<string, bigint | number> },
): asserts values is { keys: Keys<A>; args: Args<A> } {
  for (const { name, address: fixed } of idl.accounts) {
    if (fixed === null) assert(typeof values.keys[name] === 'string')
    else assert.equal(values.keys[name], fixed)
  }
  assert.equal(Object.keys(values.args).length, idl.inputs.length)
  for (const { name, type } of idl.inputs) {
    assert.equal(typeof values.args[name], type === 'u8' ? 'number' : 'bigint')
  }
}

// Each imported generated client must satisfy its own literal IDL under strict tsc.
export function bind<const A extends Layout>(client: {
  idl: A
  instruction: (program: string, keys: Keys<A>, args: Args<A>) => WireInstruction
  decodeInstruction: (data: Uint8Array) => Args<A>
}) {
  return (program: string, call: Call): WireInstruction => {
    assert.equal(client.idl.program, program + '_' + call.route)
    const args: Record<string, number | bigint> = {}
    for (const [name, value] of Object.entries(call.fields)) {
      args[name] = typeof value === 'number' ? value : decimal(value)
    }
    const values = { keys: call.accounts, args }
    validate(client.idl, values)
    const wire = client.instruction(call.programId, values.keys, values.args)
    assert.deepEqual(client.decodeInstruction(wire.data), args)
    return wire
  }
}

const clients = link(bind)
const ata = address('ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL')
const spl = address('TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA')
const key = (value: string) => getAddressEncoder().encode(address(value))
const meta = (pubkey: string, isSigner = false, isWritable = false) => ({ pubkey, isSigner, isWritable })
function le64(value: unknown) {
  const bytes = Buffer.alloc(8)
  bytes.writeBigUInt64LE(decimal(value))
  return bytes
}

async function tokenAddress(owner: string, mint: string) {
  const [derived] = await getProgramDerivedAddress({
    programAddress: ata, seeds: [key(owner), key(spl), key(mint)],
  })
  return derived
}

async function build(request: Request, call: Call | Control): Promise<WireInstruction> {
  // Deliberately malformed controls have no typed representation.
  if (call.route === null) {
    return { programId: call.programId, keys: call.keys, data: Buffer.from(call.data, 'hex') }
  }
  const { accounts: a, fields } = call
  if (call.route === 'create_ata') {
    assert.equal(call.programId, ata)
    assert.equal(a.system, '11111111111111111111111111111111')
    assert.equal(a.token, spl)
    assert.equal(a.mint, request.mint)
    const account = await tokenAddress(a.owner, a.mint)
    assert.equal(account, a.ata)
    return {
      programId: ata, data: Uint8Array.of(1),
      keys: [meta(a.payer, true, true), meta(account, false, true), meta(a.owner),
             meta(a.mint), meta(a.system), meta(spl)],
    }
  }
  if (call.route === 'donate') {
    assert.equal(call.programId, spl)
    return {
      programId: spl, data: Uint8Array.of(3, ...le64(fields.amount)),
      keys: [meta(a.wallet, false, true), meta(a.custody, false, true), meta(a.maker, true)],
    }
  }
  assert.equal(call.programId, request.programId)
  const [state] = await getProgramDerivedAddress({
    programAddress: address(request.programId),
    seeds: [request.program, key(a.maker), le64(fields.id)],
  })
  const custody = await tokenAddress(state, request.mint)
  assert.equal(state, a.state)
  assert.equal(custody, a.custody)
  assert(typeof fields.tag === 'number')
  const generate = clients.get(fields.tag)
  assert(generate)
  return generate(request.program, { ...call, accounts: { ...a, state, custody } })
}

async function sign(request: Request) {
  const instructions = await Promise.all(request.instructions.map(async call =>
    kitInstruction(await build(request, call))))
  const keys = await Promise.all(request.signers.map(async ({ pubkey, seed }) => {
    assert(Number.isInteger(seed) && seed >= 0 && seed <= 255)
    const pair = await createKeyPairFromPrivateKeyBytes(new Uint8Array(32).fill(seed))
    assert.equal(await getAddressFromPublicKey(pair.publicKey), pubkey)
    return pair
  }))
  const lifetime = { blockhash: blockhash(request.blockhash), lastValidBlockHeight: 150n }
  const tx = compileLegacy(address(request.payer), lifetime, instructions)
  const signed = await signTransaction(keys, tx)
  return {
    transaction: getBase64EncodedWireTransaction(signed),
    instructions: instructions.map(ix => ({
      programId: ix.programAddress,
      keys: ix.accounts.map(({ address: pubkey, role }) => ({
        pubkey, isSigner: isSignerRole(role), isWritable: isWritableRole(role),
      })),
      data: Buffer.from(ix.data).toString('hex'),
    })),
  }
}

for await (const line of createInterface({ input: process.stdin, crlfDelay: Infinity })) {
  console.log(JSON.stringify(await sign(JSON.parse(line))))
}
