import {
  createKeyPairFromPrivateKeyBytes, getAddressEncoder, getAddressFromPublicKey,
  getBase64EncodedWireTransaction, signTransaction, type Address, type Transaction,
} from '@solana/kit'

// The application requests signatures only. This interface has no send method.
export interface Wallet {
  readonly address: Address
  readonly feePayer: Address
  signTransaction(transaction: Transaction): Promise<Transaction>
}

// Public seeds from examples/airdrop/replay.py. Never fund these addresses.
export async function practiceWallet(seed: 142 | 143 | 144): Promise<Wallet> {
  const actor = await createKeyPairFromPrivateKeyBytes(new Uint8Array(32).fill(seed))
  const payer = await createKeyPairFromPrivateKeyBytes(new Uint8Array(32).fill(141))
  return {
    address: await getAddressFromPublicKey(actor.publicKey),
    feePayer: await getAddressFromPublicKey(payer.publicKey),
    signTransaction: tx => signTransaction([payer, actor], tx),
  }
}

export async function approve(wallet: Wallet, transaction: Transaction) {
  const reviewed = Uint8Array.from(transaction.messageBytes)
  const signed = await wallet.signTransaction(transaction)
  if (signed.messageBytes.length !== reviewed.length ||
      !reviewed.every((value, i) => value === signed.messageBytes[i])) {
    throw new Error('The signed message differs from your review.')
  }
  const addresses = [wallet.feePayer, wallet.address]
  if (Object.keys(signed.signatures).length !== 2) throw new Error('Expected two signatures.')
  for (const address of addresses) {
    const signature = signed.signatures[address]
    const key = await crypto.subtle.importKey('raw', Uint8Array.from(getAddressEncoder().encode(address)),
      'Ed25519', false, ['verify'])
    if (!signature || !await crypto.subtle.verify('Ed25519', key, Uint8Array.from(signature), reviewed)) {
      throw new Error('Check the signer and try again.')
    }
  }
  return getBase64EncodedWireTransaction(signed)
}
