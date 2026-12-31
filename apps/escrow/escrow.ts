import { address, blockhash, getAddressDecoder, getBase64EncodedWireTransaction,
  type Address, type BlockhashLifetimeConstraint } from '@solana/kit'
import { CLASSIC_TOKEN_PROGRAM, createClassicAtaIdempotent, deriveClassicAta, deriveStatePda } from './accounts.ts'
import { compileLegacy, kitInstruction } from './adapter.ts'
import { decodeOwned } from './sdk.ts'
import { instruction as open } from './generated/0.ts'
import { instruction as pay, decode_state } from './generated/1.ts'
import { instruction as refund } from './generated/2.ts'
import { instruction as close } from './generated/3.ts'
import { unbase64 } from './wallet.ts'

export type Action = 'open' | 'pay' | 'refund' | 'close'
export type Proposal = {
  action: Action; id: string; amount?: string; until?: string; mint?: string; payee?: string
}
export type Position = {
  id: string; maker: string; payee: string; mint: string; state: string; custody: string
  remaining: string; until: string; balance: string; surplus: string
}
export type Review = Position & {
  action: Action; amount: string; wallet: string; wire: string
  fee: string; units: string; simulated: boolean; lastValidBlockHeight: string
}

const decode = getAddressDecoder()
const fixture = (b: number) => decode.decode(new Uint8Array(32).fill(b))
export const DEMO = Object.freeze({
  programId: fixture(91), mint: fixture(83), payee: fixture(84),
  maker: decode.decode(Uint8Array.from([
    215, 90, 152, 1, 130, 177, 10, 183, 213, 75, 254, 211, 201, 100, 7, 58,
    14, 225, 114, 243, 218, 166, 35, 37, 175, 2, 26, 104, 247, 7, 81, 26,
  ])),
  slot: '200', until: '217', id: '1', amount: '1000000',
})
export const demoLifetime = { blockhash: blockhash(fixture(95)), lastValidBlockHeight: 0n }
export const MAX = 0xffffffffffffffffn

export function u64(value: string | undefined, label: string) {
  if (typeof value !== 'string' || !/^(0|[1-9]\d{0,19})$/.test(value) || BigInt(value) > MAX) {
    throw new Error(label + ' must be an unsigned 64-bit decimal integer.')
  }
  return BigInt(value)
}

export function validKey(value: string | undefined, label: string) {
  try { return address(value?.trim() ?? '') }
  catch { throw new Error('Enter a valid Solana address for ' + label + '.') }
}

export function rpcNumber(value: number) {
  if (!Number.isSafeInteger(value) || value < 0) throw new Error('Unexpected devnet RPC number.')
  return String(value)
}

let request = 0
export async function rpc<T>(method: string, ...params: unknown[]): Promise<T> {
  const id = ++request
  const res = await fetch('https://api.devnet.solana.com', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    credentials: 'omit', redirect: 'error', signal: AbortSignal.timeout(20_000),
    body: JSON.stringify({ jsonrpc: '2.0', id, method, params }),
  })
  if (!res.ok) throw new Error('Devnet RPC returned HTTP ' + res.status + '.')
  const body: { id: number; result?: T; error?: { message: string } } = await res.json()
  if (body.id !== id || body.error || body.result === undefined) {
    throw new Error(body.error?.message || 'Unexpected devnet response.')
  }
  return body.result
}

type RpcAccount = { owner: string; executable: boolean; data: [string, 'base64'] }
export async function accountInfo(key: Address, program = false) {
  const { value } = await rpc<{ value: RpcAccount | null }>('getAccountInfo', key, {
    commitment: 'confirmed', encoding: 'base64',
    ...(program ? { dataSlice: { offset: 0, length: 0 } } : {}),
  })
  return value
}

function data(account: RpcAccount) {
  if (account.executable || account.data[1] !== 'base64') throw new Error('Unexpected account format.')
  return unbase64(account.data[0])
}

async function readCustody(state: Address, custody: Address) {
  const account = await accountInfo(custody)
  if (!account) return null
  const bytes = data(account)
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  if (account.owner !== CLASSIC_TOKEN_PROGRAM || bytes.length !== 165 || bytes[108] !== 1 ||
      decode.decode(bytes.subarray(32, 64)) !== state || view.getUint32(72, true) !== 0 ||
      view.getUint32(129, true) !== 0) throw new Error('Invalid classic SPL custody account.')
  const mint = decode.decode(bytes.subarray(0, 32))
  if (await deriveClassicAta(state, mint) !== custody) throw new Error('Unexpected custody address.')
  return { mint, balance: view.getBigUint64(64, true) }
}

export async function positionAt(program: Address, maker: Address, id: string): Promise<Position | null> {
  const [state] = await deriveStatePda(program, 'escrow', maker, u64(id, 'ID'))
  const account = await accountInfo(state)
  if (!account) return null
  const fields = decodeOwned({ address: state, owner: program },
    { address: state, owner: account.owner, data: data(account) }, decode_state)
  const custody = decode.decode(fields.custody)
  const token = await readCustody(state, custody)
  if (!token || token.balance < fields.remaining) throw new Error('Custody is missing or underfunded.')
  return { state, maker, id, custody, mint: token.mint, payee: decode.decode(fields.payee),
    remaining: String(fields.remaining), until: String(fields.until),
    balance: String(token.balance), surplus: String(token.balance - fields.remaining) }
}

export function timing(action: Action, until: string, current: string) {
  const expired = u64(current, 'Slot') >= u64(until, 'Expiry')
  if (action === 'open' && expired) throw new Error('Choose an expiry after slot ' + current + '.')
  if (action === 'pay' && expired) {
    throw new Error('Payment expired at slot ' + until + '. Cancel this review and select Find escrow to review a refund.')
  }
  if (action === 'refund' && !expired) throw new Error('Refunds are available at or after expiry.')
}

export async function build(
  input: Proposal, program: Address, maker: Address, slot: string, current: Position | null,
  lifetime: BlockhashLifetimeConstraint, live: boolean,
): Promise<Review> {
  const { action, id } = input
  const number = u64(id, 'ID')
  const [state] = await deriveStatePda(program, 'escrow', maker, number)
  let position: Position
  if (action === 'open') {
    if (current) throw new Error('This escrow ID is already in use.')
    const mint = validKey(input.mint, 'mint'), payee = validKey(input.payee, 'payee')
    const amount = u64(input.amount, 'Amount'), until = u64(input.until, 'Expiry')
    if (amount === 0n) throw new Error('Amount must be greater than zero.')
    const custody = await deriveClassicAta(state, mint)
    const existing = live ? await readCustody(state, custody) : null
    const balance = existing?.balance ?? 0n
    if (balance + amount > MAX) throw new Error('Custody balance would exceed u64.')
    position = { id, maker, state, custody, mint, payee, until: String(until),
      remaining: '0', balance: String(balance), surplus: String(balance) }
  } else {
    if (!current || current.maker !== maker || current.state !== state) {
      throw new Error('No escrow found for this maker and ID.')
    }
    if (action === 'close' && current.remaining !== '0') throw new Error('Settle the escrow before closing.')
    if (action !== 'close' && current.remaining === '0') throw new Error('Escrow is already settled.')
    position = current
  }
  timing(action, position.until, slot)
  const mint = address(position.mint)
  const owner = action === 'open' ? state : action === 'pay' ? address(position.payee) : maker
  const create = await createClassicAtaIdempotent(maker, owner, mint)
  const wallet = action === 'open' ? await deriveClassicAta(maker, mint) : create.account
  const amount = action === 'open' ? u64(input.amount, 'Amount') :
    action === 'close' ? 0n : BigInt(position.remaining)
  const args = { id: number, amount, until: BigInt(position.until) }
  const keys = { maker, state, custody: position.custody, wallet }
  const wire = action === 'open'
    ? open(program, { ...keys, mint, payee: position.payee }, { tag: 0, ...args })
    : { pay, refund, close }[action](program, keys, { tag: { pay: 1, refund: 2, close: 3 }[action], ...args })
  const tx = compileLegacy(maker, lifetime, [create.instruction, kitInstruction(wire)])
  const fee = live ? rpcNumber((await rpc<{ value: number }>('getFeeForMessage',
    btoa(String.fromCharCode(...tx.messageBytes)), { commitment: 'confirmed' })).value) : ''
  return { ...position, action, amount: String(amount), wallet, fee, units: '', simulated: false,
    wire: getBase64EncodedWireTransaction(tx), lastValidBlockHeight: String(lifetime.lastValidBlockHeight) }
}
