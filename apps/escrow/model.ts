import { blockhash, getTransactionDecoder } from '@solana/kit'
import { PROGRAM_ID } from './config.ts'
import { accountInfo, build, DEMO, demoLifetime, MAX, positionAt, rpc, rpcNumber, timing,
  u64, validKey, type Position, type Proposal, type Review } from './escrow.ts'
import { WalletBridge, unbase64 } from './wallet.ts'

export { DEMO }
export type { Action, Position, Proposal, Review } from './escrow.ts'
export type Mode = 'demo' | 'devnet'
export type State = {
  mode: Mode; programId: string; wallet: string; wallets: string[]; slot: string
  position: Position | null; review: Review | null; busy: boolean
  error: string; notice: string; signature: string
}

function initial(mode: Mode): State {
  const demo = mode === 'demo'
  return { mode, programId: demo ? DEMO.programId : PROGRAM_ID, wallet: demo ? DEMO.maker : '',
    wallets: [], slot: demo ? DEMO.slot : '', position: null, review: null, busy: false,
    error: '', notice: '', signature: '' }
}

async function devnetSlot() {
  return rpcNumber(await rpc<number>('getSlot', { commitment: 'confirmed' }))
}

function simulationFailure(error: unknown) {
  // Instruction 0 creates an ATA. Only interpret the escrow handler's codes.
  const issue = error && typeof error === 'object' && 'InstructionError' in error
    ? error.InstructionError : null
  if (Array.isArray(issue) && issue[0] === 1) {
    const code = issue[1]?.Custom
    const reasons = new Map([
      [7001, 'The expiry differs from the stored deadline. Look up the escrow again.'],
      [7002, 'Check the amount in raw token units.'],
      [7003, 'Check the current slot against the expiry and review the available action again.'],
      [7004, 'Check the remaining balance before settling or closing.'],
    ])
    if (reasons.has(code)) return 'Simulation failed. Escrow ' + code + '. ' + reasons.get(code)
  }
  return 'Simulation failed. ' + JSON.stringify(error)
}

async function confirmation(signature: string, check: () => void) {
  type Status = { confirmationStatus: string | null; err: unknown }
  for (let attempt = 0; attempt < 4; attempt++) {
    if (attempt) await new Promise(resolve => setTimeout(resolve, 1000))
    check()
    // An RPC outage after submission leaves the signature available for lookup.
    const result = await rpc<{ value: (Status | null)[] }>('getSignatureStatuses', [signature])
      .catch(() => null)
    check()
    if (!result) break
    const status = result.value[0]
    if (status?.err != null) return 'failed'
    if (status?.confirmationStatus === 'confirmed' || status?.confirmationStatus === 'finalized') {
      return 'confirmed'
    }
  }
  return 'pending'
}

class EscrowModel {
  private data = Object.freeze(initial('demo'))
  private listeners = new Set<(state: State) => void>()
  private bridge?: WalletBridge
  private generation = 0
  private positions = new Map<string, Position>()
  private balances = new Map<string, bigint>()

  get state() { return this.data }

  subscribe(listener: (state: State) => void) {
    this.listeners.add(listener)
    listener(this.data)
    return () => this.listeners.delete(listener)
  }

  private patch(change: Partial<State>) {
    if (change.position) Object.freeze(change.position)
    if (change.review) Object.freeze(change.review)
    this.data = Object.freeze({ ...this.data, ...change })
    for (const listener of this.listeners) listener(this.data)
  }

  // A mode switch, cancellation or wallet change invalidates every pending approval.
  private reset(change: Partial<State>) {
    this.generation++
    this.patch({ busy: false, review: null, error: '', notice: '', signature: '', ...change })
  }

  private async task(run: (check: () => void) => Promise<void>, change: Partial<State> = {}) {
    if (this.data.busy) return
    const generation = ++this.generation
    const check = () => {
      if (generation !== this.generation) throw new Error('Request cancelled.')
    }
    this.patch({ busy: true, error: '', notice: '', signature: '', ...change })
    try {
      await run(check)
    } catch (error) {
      if (generation === this.generation) this.patch({
        error: error instanceof Error ? error.message : 'Operation failed.',
        review: this.data.review ? { ...this.data.review, simulated: false, units: '' } : null,
      })
    } finally {
      if (generation === this.generation) this.patch({ busy: false })
    }
  }

  setMode(mode: Mode) {
    this.bridge?.dispose()
    this.bridge = undefined
    this.positions.clear()
    this.balances.clear()
    this.reset(initial(mode))
    if (mode === 'devnet') {
      this.bridge = new WalletBridge(wallets => this.patch({ wallets }), wallet =>
        this.reset({ wallet, position: null, notice: wallet ? 'Wallet account changed.' : 'Wallet disconnected.' }))
    }
  }

  async connect(name?: string) {
    const bridge = this.bridge
    if (!bridge) return
    await this.task(async check => {
      const wallet = await bridge.connect(name)
      check()
      this.patch({ wallet })
      if (PROGRAM_ID) {
        const slot = await devnetSlot()
        check()
        this.patch({ slot })
      }
    }, { wallet: '', review: null, position: null })
  }

  async disconnect() {
    const bridge = this.bridge
    if (!bridge) return
    this.reset({ wallet: '', position: null })
    await this.task(async () => bridge.disconnect())
  }

  cancel() { this.reset({}) }

  advanceDemo(slot: string) {
    if (this.data.mode !== 'demo') return
    try {
      if (u64(slot, 'Slot') <= BigInt(this.data.slot)) throw new Error('Choose a later slot.')
      this.reset({ slot })
    } catch (error) {
      this.patch({ error: error instanceof Error ? error.message : 'Invalid slot.' })
    }
  }

  private async program() {
    if (this.data.mode === 'demo') return DEMO.programId
    if (!PROGRAM_ID) throw new Error('Devnet program ID is not configured.')
    const key = validKey(PROGRAM_ID, 'program')
    if (!(await accountInfo(key, true))?.executable) throw new Error('No executable program at this devnet address.')
    return key
  }

  async inspect({ maker, id }: { maker: string; id: string }) {
    await this.task(async check => {
      const program = await this.program()
      check()
      const key = validKey(maker, 'maker')
      u64(id, 'ID')
      const demo = this.data.mode === 'demo'
      const position = demo ? this.positions.get(key + '/' + id) : await positionAt(program, key, id)
      check()
      const slot = demo ? this.data.slot : await devnetSlot()
      check()
      this.patch({ slot })
      if (!position) throw new Error('No escrow found for this maker and ID.')
      this.patch({ position })
    }, { review: null, position: null })
  }

  async review(proposal: Proposal) {
    const input = { ...proposal }
    await this.task(async check => {
      const program = await this.program()
      check()
      const live = this.data.mode === 'devnet'
      if (!this.data.wallet) throw new Error('Connect the maker wallet first.')
      const maker = validKey(this.data.wallet, 'maker')
      u64(input.id, 'ID')
      const current = live ? await positionAt(program, maker, input.id) :
        this.positions.get(maker + '/' + input.id) ?? null
      check()
      let slot = this.data.slot
      let lifetime = demoLifetime
      if (live) {
        const latest = await rpc<{ context: { slot: number }; value: {
          blockhash: string; lastValidBlockHeight: number
        } }>('getLatestBlockhash', { commitment: 'confirmed' })
        check()
        slot = rpcNumber(latest.context.slot)
        lifetime = { blockhash: blockhash(latest.value.blockhash),
          lastValidBlockHeight: BigInt(rpcNumber(latest.value.lastValidBlockHeight)) }
      }
      this.patch({ slot, position: current })
      const review = await build(input, program, maker, slot, current, lifetime, live)
      check()
      this.patch({ review })
    }, { review: null })
  }

  // Local preview only. No wallet discovery, RPC, signature or transaction broadcast.
  private preview(review: Review) {
    const { action, amount, maker, id, mint, until, state, custody, payee, surplus } = review
    timing(action, until, this.data.slot)
    const key = maker + '/' + id
    const balance = this.balances.get(mint) ?? MAX
    const deposit = action === 'open' ? BigInt(amount) : 0n
    const returned = action === 'refund' ? BigInt(amount) : action === 'close' ? BigInt(surplus) : 0n
    if (balance < deposit) throw new Error('Insufficient demo token balance.')
    const position = action === 'close' ? null : {
      maker, id, mint, state, custody, payee, until, surplus,
      remaining: String(deposit), balance: String(deposit + BigInt(surplus)),
    }
    return { key, balance: balance - deposit + returned, position }
  }

  async simulate() {
    await this.task(async check => {
      const review = this.data.review
      if (!review) throw new Error('Review a transaction first.')
      let units = ''
      if (this.data.mode === 'demo') {
        const unsigned = getTransactionDecoder().decode(unbase64(review.wire))
        if (unsigned.signatures[DEMO.maker] !== null) throw new Error('Expected unsigned demo transaction.')
        this.preview(review)
      } else {
        const result = await rpc<{ value: { err: unknown; unitsConsumed?: number } }>(
          'simulateTransaction', review.wire, {
            encoding: 'base64', commitment: 'confirmed', sigVerify: false, replaceRecentBlockhash: false,
          })
        check()
        if (result.value.err !== null) {
          throw new Error(simulationFailure(result.value.err))
        }
        if (result.value.unitsConsumed !== undefined) units = rpcNumber(result.value.unitsConsumed)
      }
      this.patch({ review: { ...review, units, simulated: true } })
    })
  }

  async confirm() {
    await this.task(async check => {
      const review = this.data.review
      if (!review?.simulated) throw new Error('Simulate the reviewed transaction before confirming.')
      if (this.data.mode === 'demo') {
        const { key, balance, position } = this.preview(review)
        this.balances.set(review.mint, balance)
        if (position) this.positions.set(key, position)
        else this.positions.delete(key)
        this.patch({ position, review: null, notice: 'Demo updated. No transaction was sent.' })
        return
      }
      const bridge = this.bridge
      if (!bridge || !PROGRAM_ID || this.data.wallet !== review.maker) throw new Error('Reconnect the maker wallet.')
      const [slot, height] = await Promise.all([
        devnetSlot(), rpc<number>('getBlockHeight', { commitment: 'confirmed' }),
      ])
      check()
      this.patch({ slot })
      timing(review.action, review.until, slot)
      if (BigInt(rpcNumber(height)) > BigInt(review.lastValidBlockHeight)) {
        throw new Error('Blockhash expired. Start a new review.')
      }
      check()
      const signed = await bridge.sign(review.maker, review.wire)
      check()
      const signature = await rpc<string>('sendTransaction', signed.wire, {
        encoding: 'base64', skipPreflight: false, preflightCommitment: 'confirmed',
      })
      check()
      if (signature !== signed.signature) throw new Error('Unexpected transaction signature from devnet.')
      this.patch({ signature, review: null, position: null, notice: 'Submitted to devnet. Confirmation pending.' })
      const status = await confirmation(signature, check)
      check()
      if (status === 'confirmed') this.patch({ notice: 'Transaction confirmed on devnet.' })
      if (status === 'failed') this.patch({ notice: '', error: 'Transaction failed on devnet.' })
    })
  }
}

export const model = new EscrowModel()
