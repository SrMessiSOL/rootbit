/** Build unsigned Kit instructions. The caller chooses the fee payer and signers. */
import { getAddressDecoder, type Address } from '@solana/kit'
import { instructions } from '../build/index.ts'
import { decode_state } from '../build/1.ts'
import { createClassicAtaIdempotent, deriveClassicAta, deriveStatePda } from './accounts.ts'
import { kitInstruction } from './adapter.ts'
import { decodeOwned } from './sdk.ts'

type Snapshot = { address: string; owner: string; data: Uint8Array }

function positive(amount: bigint) {
  if (typeof amount !== 'bigint' || amount <= 0n) throw new RangeError('Expected positive token units')
  return amount
}

export async function vaultClient(program: Address, maker: Address, mint: Address, id: bigint) {
  const [state] = await deriveStatePda(program, 'vault', maker, id)
  const wallet = await deriveClassicAta(maker, mint)
  const custody = await deriveClassicAta(state, mint)
  const accounts = { maker, state, custody, wallet }

  return {
    state, wallet, custody,
    async open(amount: bigint) {
      const deposit = instructions.open(program, { ...accounts, mint }, { id, amount: positive(amount) })
      const create = await createClassicAtaIdempotent(maker, state, mint)
      return [create.instruction, kitInstruction(deposit)] as const
    },
    withdraw(amount: bigint) {
      return kitInstruction(instructions.withdraw(program, accounts, { id, amount: positive(amount) }))
    },
    close() {
      return kitInstruction(instructions.close(program, accounts, { id, amount: 0n }))
    },
    remaining(account: Snapshot | null) {
      const decoded = decodeOwned({ address: state, owner: program }, account, decode_state)
      if (getAddressDecoder().decode(decoded.custody) !== custody) {
        throw new Error('Unexpected custody address')
      }
      return decoded.remaining
    },
  }
}
