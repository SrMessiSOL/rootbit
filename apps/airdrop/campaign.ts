import {
  blockhash, getAddressDecoder, getAddressEncoder, getProgramDerivedAddress,
  type Instruction,
} from '@solana/kit'
import { createClassicAtaIdempotent, deriveClassicAta, deriveStatePda } from './accounts.ts'
import { compileLegacy, kitInstruction } from './adapter.ts'
import { instructions } from './generated/index.ts'
import { approve, type Wallet } from './wallet.ts'
import { VM_HASH } from './fixture.ts'

export const TOTAL = 1000
export const START = 90, END = 121
export const NAMES = ['Avery', 'Riley'] as const
export type Action = 'fund' | 'allocate' | 'claim' | 'settle' | 'retire'
type Receipt = { action: Action; slot: number; wire: string; signer: string; title: string }
const key = getAddressEncoder()
const fixture = (i: number) => getAddressDecoder().decode(new Uint8Array(32).fill(i))
const program = fixture(146), mint = fixture(147)
const id = (1n << 55n) + 1n
const args = (amount: number) => ({ id, amount: BigInt(amount) * 1_000_000n, until: BigInt(END) })
const lifetime = { blockhash: blockhash(VM_HASH), lastValidBlockHeight: 150n }

export async function campaign(creator: Wallet, people: readonly [Wallet, Wallet]) {
  const maker = creator.address
  const [state] = await deriveStatePda(program, 'drop', maker, id)
  const { account: custody, instruction: create } = await createClassicAtaIdempotent(maker, state, mint)
  const wallet = await deriveClassicAta(maker, mint)
  const grants = await Promise.all(people.map(async ({ address: payee }) => {
    const [ticket] = await getProgramDerivedAddress({
      programAddress: program, seeds: ['grant', key.encode(state), key.encode(payee)],
    })
    return { maker, state, payee, ticket }
  }))
  const targets = await Promise.all(people.map(person => deriveClassicAta(person.address, mint)))
  const receipts: Receipt[] = []
  let funded = false, allocated = false, settled = false, retired = false
  let split = [600, 400], paid = [0, 0], slot = START
  let signing = false
  const locked = () => !funded || settled ? 0 : TOTAL - paid[0] - paid[1]
  const active = () => allocated && slot < END

  function snapshot() {
    return { maker, state, custody, program, mint, id: String(id), slot, funded, allocated,
      settled, retired, locked: locked(), split: [...split], paid: [...paid],
      payees: grants.map(row => row.payee), receipts: [...receipts] }
  }

  function advance() {
    if (signing || !active()) throw new Error('Allocate the grants first.')
    slot = END
  }

  function review(action: Action, index: 0 | 1 = 0, first = 600) {
    const signer = action === 'claim' ? people[index] : creator
    const steps: Instruction[] = []
    let commit: () => void
    let title: string
    let detail: string
    const keys = { maker, state, custody, wallet }
    switch (action) {
      case 'fund':
        if (funded) throw new Error('The campaign already exists.')
        title = 'Fund 1,000 DROP'
        detail = 'Create custody and deposit 1,000 demo tokens. The maker pays account rent.'
        steps.push(create, kitInstruction(instructions.fund(program, { ...keys, mint }, args(TOTAL))))
        commit = () => { funded = true }
        break
      case 'allocate': {
        if (!funded || allocated || slot >= END) throw new Error('Allocation is unavailable.')
        if (!Number.isSafeInteger(first) || first <= 0 || first >= TOTAL) {
          throw new Error('Choose a whole amount between 1 and 999.')
        }
        const amounts = [first, TOTAL - first]
        title = 'Allocate both grants'
        detail = 'Avery receives ' + first + ' DROP and Riley receives ' + amounts[1] +
          ' DROP. The split is final once signed.'
        grants.forEach((grant, i) => steps.push(kitInstruction(
          instructions.allocate(program, grant, args(amounts[i])))))
        commit = () => { split = amounts; allocated = true }
        break
      }
      case 'claim': {
        if (!active() || paid[index]) throw new Error('This grant is no longer claimable.')
        title = 'Claim ' + split[index] + ' DROP'
        detail = NAMES[index] + ' signs to receive the full grant into their own token account.'
        const account = { ...grants[index], custody, wallet: targets[index] }
        steps.push(kitInstruction(instructions.claim(program, account, args(split[index]))))
        commit = () => { paid[index] = split[index] }
        break
      }
      case 'settle':
        if (!allocated || settled || slot < END) throw new Error('Wait for the deadline.')
        title = 'Return ' + locked().toLocaleString('en-US') + ' DROP'
        detail = 'Return any unclaimed tokens to the maker and close custody. Claims have ended.'
        steps.push(kitInstruction(instructions.settle(program, keys, args(0))))
        commit = () => { settled = true }
        break
      case 'retire':
        if (!settled || retired) throw new Error('Settle the campaign first.')
        title = 'Recover ticket rent'
        detail = 'Close both grant tickets. The campaign record remains closed on the practice ledger.'
        for (const grant of grants) steps.push(kitInstruction(instructions.retire(program, grant, args(0))))
        commit = () => { retired = true }
    }
    const tx = compileLegacy(signer.feePayer, lifetime, steps)
    const count = receipts.length, reviewedSlot = slot
    return {
      title, detail, instructions: steps.length, actor: action === 'claim' ? NAMES[index] : 'Maker',
      address: signer.address, payer: signer.feePayer,
      async sign() {
        if (signing || count !== receipts.length || reviewedSlot !== slot) {
          throw new Error('This review expired. Check the campaign again.')
        }
        signing = true
        try {
          const wire = await approve(signer, tx)
          commit()
          receipts.push({ action, slot, title, signer: signer.address, wire })
        } finally {
          signing = false
        }
      },
    }
  }

  return { review, snapshot, advance }
}
