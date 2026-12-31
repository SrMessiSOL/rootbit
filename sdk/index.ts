/** Adapt any generated Rootbit instruction to Solana clients without RPC or signing. */
export type WireInstruction = {
  programId: string
  keys: readonly { pubkey: string; isSigner: boolean; isWritable: boolean }[]
  data: Uint8Array
}

export function toWeb3<Key, Data extends Uint8Array>(
  ix: WireInstruction, PublicKey: new (address: string) => Key,
  buffer: (bytes: Uint8Array) => Data
) {
  return {
    programId: new PublicKey(ix.programId),
    keys: ix.keys.map(({pubkey, isSigner, isWritable}) => ({
      pubkey: new PublicKey(pubkey), isSigner, isWritable
    })),
    data: buffer(ix.data.slice())
  }
}

// These are the four numeric members of Kit's AccountRole. Keep Kit optional.
function kitRole(signer: boolean, writable: boolean): 0 | 1 | 2 | 3 {
  if (typeof signer !== 'boolean' || typeof writable !== 'boolean') {
    throw new TypeError('Expected boolean account privileges')
  }
  return signer ? (writable ? 3 : 2) : (writable ? 1 : 0)
}

export function toKit<Address extends string>(ix: WireInstruction, address: (s: string) => Address) {
  return {
    programAddress: address(ix.programId),
    accounts: ix.keys.map(({pubkey, isSigner, isWritable}) => ({
      address: address(pubkey),
      role: kitRole(isSigner, isWritable)
    })),
    // Buffer.slice() can expose the caller's mutable bytes through a view.
    data: Uint8Array.from(ix.data)
  }
}

/** Require the expected program owner and address before decoding a fetched account. */
export function decodeOwned<T>(
  expected: { address: string; owner: string },
  account: { address: string; owner: string; data: Uint8Array } | null,
  decode: (data: Uint8Array) => T
): T {
  if (!account) throw new Error('Missing Rootbit account')
  if (!expected.address || account.address !== expected.address)
    throw new Error('Unexpected Rootbit account address')
  if (!expected.owner || account.owner !== expected.owner)
    throw new Error('Unexpected Rootbit account owner')
  return decode(account.data)
}
