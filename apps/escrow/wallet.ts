import { address, getAddressDecoder, getAddressEncoder, getBase64EncodedWireTransaction,
  getSignatureFromTransaction, getTransactionDecoder } from '@solana/kit'

const chain = 'solana:devnet'
type Account = { address: string; publicKey: Uint8Array; chains: readonly string[] }
type Change = { accounts?: readonly Account[] }
type Wallet = {
  name: string
  features: {
    'standard:connect': { connect(): Promise<{ accounts: readonly Account[] }> }
    'standard:disconnect'?: { disconnect(): Promise<void> }
    'standard:events': { on(event: 'change', notify: (value: Change) => void): () => void }
    'solana:signTransaction': {
      signTransaction(input: { account: Account; chain: typeof chain; transaction: Uint8Array }):
        Promise<readonly { signedTransaction: Uint8Array }[]>
    }
  }
}

export function unbase64(value: string) {
  return Uint8Array.from(atob(value), c => c.charCodeAt(0))
}

function accountForDevnet(accounts: readonly Account[]) {
  const account = accounts.find(a => a.chains.includes(chain))
  if (!account || account.publicKey.length !== 32 ||
      getAddressDecoder().decode(account.publicKey) !== account.address) {
    throw new Error('Select a Solana account with devnet support.')
  }
  return account
}

// Wallet Standard registration works for both early and late-loading extensions.
export class WalletBridge {
  private wallets = new Map<string, Wallet>()
  private provider?: Wallet
  private account?: Account
  private off?: () => void
  private disposed = false

  constructor(onList: (names: string[]) => void, onAccount: (key: string) => void) {
    this.onAccount = onAccount
    const register = (...wallets: Wallet[]) => {
      if (this.disposed) return () => {}
      for (const w of wallets) {
        const f = w?.features
        if (w?.name && typeof f?.['standard:connect']?.connect === 'function' &&
            typeof f['standard:events']?.on === 'function' &&
            typeof f['solana:signTransaction']?.signTransaction === 'function' && !this.wallets.has(w.name)) {
          this.wallets.set(w.name, w)
        }
      }
      onList([...this.wallets.keys()])
      return () => {
        if (this.disposed) return
        for (const w of wallets) {
          if (this.wallets.get(w.name) !== w) continue
          this.wallets.delete(w.name)
          if (w === this.provider) {
            this.clear()
            this.onAccount('')
          }
        }
        onList([...this.wallets.keys()])
      }
    }
    const api = Object.freeze({ register })
    this.listen = event => {
      if ('detail' in event && typeof event.detail === 'function') event.detail(api)
    }
    window.addEventListener('wallet-standard:register-wallet', this.listen)
    window.dispatchEvent(new CustomEvent('wallet-standard:app-ready', { detail: api }))
  }

  private readonly listen: (event: Event) => void
  private readonly onAccount: (key: string) => void

  private clear() {
    const off = this.off
    this.off = this.provider = this.account = undefined
    off?.()
  }

  async connect(name?: string) {
    const w = name ? this.wallets.get(name) : this.wallets.values().next().value
    if (!w) throw new Error('Install a Solana Wallet Standard wallet and reload the page.')
    this.clear()
    this.provider = w
    const result = await w.features['standard:connect'].connect()
    if (this.provider !== w) throw new Error('Wallet connection changed.')
    const account = accountForDevnet(result.accounts)
    this.account = account
    this.off = w.features['standard:events'].on('change', ({ accounts }) => {
      if (!accounts || this.provider !== w) return
      try {
        this.account = accountForDevnet(accounts)
        this.onAccount(this.account.address)
      } catch {
        this.clear()
        this.onAccount('')
      }
    })
    return account.address
  }

  async disconnect() {
    const w = this.provider
    this.clear()
    await w?.features['standard:disconnect']?.disconnect()
  }

  dispose() {
    this.disposed = true
    window.removeEventListener('wallet-standard:register-wallet', this.listen)
    this.clear()
  }

  async sign(maker: string, wire: string) {
    const w = this.provider, account = this.account
    if (!w || !account || account.address !== maker) throw new Error('Reconnect the maker wallet.')
    // Give the wallet a copy. The original unsigned transaction remains the approval record.
    const [result] = await w.features['solana:signTransaction'].signTransaction({
      chain, account, transaction: unbase64(wire),
    })
    if (account !== this.account || !result) throw new Error('Signing cancelled or account changed.')
    const codec = getTransactionDecoder()
    const original = codec.decode(unbase64(wire))
    const signed = codec.decode(Uint8Array.from(result.signedTransaction))
    const key = address(maker)
    const signature = signed.signatures[key]
    if (!signature || Object.keys(signed.signatures).length !== 1 ||
        signed.messageBytes.length !== original.messageBytes.length ||
        !signed.messageBytes.every((v, i) => v === original.messageBytes[i])) {
      throw new Error('The wallet changed the reviewed transaction.')
    }
    const publicKey = await crypto.subtle.importKey(
      'raw', Uint8Array.from(getAddressEncoder().encode(key)), 'Ed25519', false, ['verify'])
    if (!await crypto.subtle.verify('Ed25519', publicKey, Uint8Array.from(signature),
                                    Uint8Array.from(signed.messageBytes))) {
      throw new Error('Invalid maker signature.')
    }
    return { wire: getBase64EncodedWireTransaction(signed), signature: getSignatureFromTransaction(signed) }
  }
}
