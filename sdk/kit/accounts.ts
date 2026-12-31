/** Offline Solana Kit account helpers. No signing, RPC or Node dependencies. */
import {
  AccountRole, address, getAddressEncoder, getProgramDerivedAddress,
  type Address, type Instruction,
} from '@solana/kit'

export const CLASSIC_TOKEN_PROGRAM = address('TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA')
const ATA_PROGRAM = address('ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL')
const SYSTEM_PROGRAM = address('11111111111111111111111111111111')
const key = getAddressEncoder()

/** Derive [address, bump] from a UTF-8 prefix, the maker's public key and a little-endian u64. */
export async function deriveStatePda(programAddress: Address, prefix: string, maker: Address, id: bigint) {
  if (typeof id !== 'bigint' || id < 0n || id > 0xffffffffffffffffn) throw new RangeError('u64 id')
  const bytes = new Uint8Array(8)
  new DataView(bytes.buffer).setBigUint64(0, id, true)
  return getProgramDerivedAddress({ programAddress, seeds: [prefix, key.encode(maker), bytes] })
}

/** Derive the classic SPL associated token account for a wallet or PDA owner. */
export async function deriveClassicAta(owner: Address, mint: Address) {
  const [account] = await getProgramDerivedAddress({
    programAddress: ATA_PROGRAM,
    seeds: [key.encode(owner), key.encode(CLASSIC_TOKEN_PROGRAM), key.encode(mint)],
  })
  return account
}

/** The payer funds account creation and must sign. The owner can be a PDA. */
export async function createClassicAtaIdempotent(payer: Address, owner: Address, mint: Address) {
  const account = await deriveClassicAta(owner, mint)
  const instruction = {
    programAddress: ATA_PROGRAM,
    accounts: [
      { address: payer, role: AccountRole.WRITABLE_SIGNER },
      { address: account, role: AccountRole.WRITABLE },
      { address: owner, role: AccountRole.READONLY },
      { address: mint, role: AccountRole.READONLY },
      { address: SYSTEM_PROGRAM, role: AccountRole.READONLY },
      { address: CLASSIC_TOKEN_PROGRAM, role: AccountRole.READONLY },
    ],
    data: Uint8Array.of(1),
  } satisfies Instruction
  return { account, instruction }
}
