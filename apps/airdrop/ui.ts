import { campaign, END, NAMES, TOTAL, type Action } from './campaign.ts'
import { practiceWallet } from './wallet.ts'

const byId = <E extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as E
const put = (id: string, text: string) => { byId(id).textContent = text }
const dialog = document.querySelector('dialog')!
const confirm = byId<HTMLButtonElement>('approve')
const cancel = byId<HTMLButtonElement>('cancel')
const save = byId<HTMLButtonElement>('export')
const choices = byId('choices')
const short = (s: string) => s.slice(0, 5) + '…' + s.slice(-5)
const message = (error: unknown) => error instanceof Error ? error.message : String(error)
const format = (n: number) => n.toLocaleString('en-US')

function el(tag: string, text = '', style = '') {
  const node = document.createElement(tag)
  node.textContent = text
  node.className = style
  return node
}

async function setup() {
  const [maker, avery, riley] = await Promise.all([practiceWallet(142), practiceWallet(143), practiceWallet(144)])
  let drop = await campaign(maker, [avery, riley])
  let first = 600
  let busy = false
  type Pending = ReturnType<typeof drop.review>
  let pending: (() => Promise<void> | void) | null = null

  function modal(title: string, info: string, label: string, approve: string,
                 run: () => Promise<void> | void, review?: Pending) {
    pending = run
    put('label', label)
    put('title', title)
    put('detail', info)
    put('sign-error', '')
    put('approve', approve)
    const rows = byId('details')
    rows.replaceChildren()
    rows.hidden = !review
    if (review) {
      const state = drop.snapshot()
      for (const [field, value] of [
        ['Signer · ' + review.actor, review.address], ['Fee payer · test sponsor', review.payer],
        ['Campaign', state.state], ['Program', state.program],
        ['Transaction', review.instructions + ' instruction(s) · 2 test signatures · slot ' + state.slot],
      ]) rows.append(el('dt', field), el('dd', value))
    }
    dialog.showModal()
    cancel.focus()
  }

  function review(action: Action, i: 0 | 1 = 0) {
    try {
      const plan = drop.review(action, i, first)
      modal(plan.title, plan.detail, plan.actor + ' · Practice wallet', 'Sign offline', plan.sign, plan)
    } catch (error) {
      put('error', message(error))
    }
  }

  function button(id: string, text: string, run: () => void, primary = true) {
    const b = el('button', text, primary ? 'primary' : '')
    b.id = id
    b.onclick = run
    choices.append(b)
  }

  function restart() {
    modal('Start a new practice run?', 'Save your JSON first if you want to keep the signed transactions.',
      'Reset session', 'Start over', async () => {
        drop = await campaign(maker, [avery, riley])
        first = 600
      })
  }

  function render() {
    const s = drop.snapshot()
    const expired = s.slot >= END
    const claimed = s.paid.filter(Boolean).length
    put('phase', s.settled ? 'Closed' : expired ? 'Expired' : s.allocated ? 'Claims open' :
      s.funded ? 'Funded' : 'Draft')
    put('balance-label', s.funded ? 'In custody' : 'Campaign budget')
    put('pool', format(s.funded ? s.locked : TOTAL))
    put('slot', String(s.slot))
    put('paid', claimed + ' of 2 claimed')
    put('error', '')
    byId<HTMLProgressElement>('progress').value = s.slot
    const people = byId('people')
    people.replaceChildren()
    NAMES.forEach((name, i) => {
      const identity = el('div', '', 'identity')
      const summary = el('div', name)
      summary.append(el('small', s.paid[i] ? 'Claimed' : expired ? 'Expired' :
        s.allocated ? 'Ready to claim' : 'Proposed split'))
      identity.append(el('em', name[0]), summary)
      const row = el('div', '', 'recipient')
      const amount = el('strong')
      amount.id = 'grant-' + i
      row.append(identity, amount)
      people.append(row)
    })
    function amounts() {
      put('grant-0', first + ' DROP')
      put('grant-1', TOTAL - first + ' DROP')
    }
    amounts()
    const wallet = byId('wallet')
    function phase(step: string, title: string, help: string, actor = 'Maker · ' + short(maker.address)) {
      put('step', step)
      put('heading', title)
      put('help', help)
      wallet.replaceChildren(el('b', 'Test wallet  '), document.createTextNode(actor))
    }
    choices.replaceChildren()
    if (!s.funded) {
      phase('01 / 05   ·   Maker', 'Fund the campaign',
        'Deposit 1,000 demo tokens into the campaign account. Next, choose how to split them between Avery and Riley.')
      button('fund', 'Review deposit →', () => review('fund'))
    } else if (!s.allocated) {
      phase('02 / 05   ·   Maker', 'Split the pool', 'Drag the slider to adjust both grants. Each wallet needs at least one token.')
      const label = document.createElement('label')
      const slider = document.createElement('input')
      slider.type = 'range'
      label.htmlFor = slider.id = 'split'
      slider.min = '1'
      slider.max = String(TOTAL - 1)
      slider.value = String(first)
      slider.oninput = () => {
        first = Number(slider.value)
        label.textContent = 'Avery ' + first + '  ·  Riley ' + (TOTAL - first)
        amounts()
      }
      slider.dispatchEvent(new Event('input'))
      choices.append(label, slider)
      button('allocate', 'Review grants →', () => review('allocate'))
    } else if (!expired) {
      phase('03 / 05   ·   Recipients', claimed === 2 ? 'Both grants claimed' : 'Claim a grant',
        claimed === 2 ? 'Advance to the deadline so the maker can close custody.' :
          'Choose a test signer. Each recipient can claim once. Skip a grant to try the refund path.',
        'Signs as the selected recipient')
      for (const i of [0, 1] as const) if (!s.paid[i]) {
        button('claim-' + i, 'Claim ' + s.split[i] + ' as ' + NAMES[i], () => review('claim', i))
      }
      button('advance', 'Advance to slot ' + END, () => modal('End the claim window?',
        'This advances the practice clock. The maker can recover ' + format(s.locked) +
        ' unclaimed DROP. You cannot move the clock back.', 'Deadline', 'Advance', drop.advance), claimed === 2)
    } else if (!s.settled) {
      phase('04 / 05   ·   Maker', 'Close the pool', 'Return ' + format(s.locked) +
        ' unclaimed DROP to the maker and recover the custody account rent.')
      button('settle', 'Review settlement →', () => review('settle'))
    } else if (!s.retired) {
      phase('05 / 05   ·   Maker', 'Retire the tickets',
        'Recover the rent for both tickets. The closed campaign record stays in place to prevent reuse.')
      button('retire', 'Review cleanup →', () => review('retire'))
    } else {
      const paid = s.paid[0] + s.paid[1]
      phase('Practice complete', 'All tokens accounted for',
        format(paid) + ' DROP claimed. ' + format(TOTAL - paid) + ' DROP returned. Both tickets retired.')
      button('again', 'Try another split', restart)
    }
    const log = byId('log')
    log.replaceChildren()
    put('count', String(s.receipts.length))
    save.disabled = !s.receipts.length
    if (!s.receipts.length) log.append(el('p', 'Review an action to get started.'))
    for (const receipt of s.receipts.toReversed()) {
      const row = el('div', '', 'activity line')
      const title = el('div', receipt.title)
      title.append(el('small', 'Signed offline · Slot ' + receipt.slot))
      row.append(title, el('code', short(receipt.signer)))
      log.append(row)
    }
  }

  save.onclick = () => {
    const data = JSON.stringify(drop.snapshot(), null, 2) + '\n'
    const link = document.createElement('a')
    link.href = URL.createObjectURL(new Blob([data], { type: 'application/json' }))
    link.download = 'Rootbit-Airdrop.json'
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  }
  byId('restart').onclick = restart
  dialog.oncancel = event => { if (busy) event.preventDefault() }
  cancel.onclick = () => dialog.close()
  confirm.onclick = async () => {
    if (!pending || busy) return
    busy = confirm.disabled = cancel.disabled = true
    try {
      await pending()
      pending = null
      dialog.close()
      render()
      byId('heading').focus()
    } catch (error) {
      put('sign-error', message(error))
    } finally {
      busy = confirm.disabled = cancel.disabled = false
    }
  }
  render()
}

setup().catch(error => {
  put('heading', 'Wallet unavailable')
  put('error', 'Open this file in a recent Chrome browser with Ed25519 support. ' + message(error))
})
