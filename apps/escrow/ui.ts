import { DEMO, model, type State, type Review, type Position, type Action } from './model.ts'

const get = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T
const input = (id: string) => get<HTMLInputElement>(id)
const button = (id: string) => get<HTMLButtonElement>(id)
const dialog = (id: string) => get<HTMLDialogElement>(id)
const value = (id: string) => input(id).value.trim()
const short = (key: string) => key.length > 16 ? key.slice(0, 6) + '…' + key.slice(-6) : key
const format = (text: string) => /^\d{1,20}$/.test(text) ? BigInt(text).toLocaleString('en-US') : '—'
const text = (id: string, content: string) => { get(id).textContent = content }
const visible = (id: string, show: boolean) => { get(id).hidden = !show }
const pressed = (id: string, on: boolean) => button(id).setAttribute('aria-pressed', String(on))
const message = (id: string, content: string) => { text(id, content); visible(id, !!content) }
let managing = false
let state = model.state

function actionButton(label: string, onClick: () => void) {
  const b = document.createElement('button')
  b.textContent = label
  b.type = 'button'
  b.className = 'secondary'
  b.onclick = onClick
  return b
}

function row(name: string, content: string, copy = false, compact = false) {
  const line = document.createElement('div')
  const label = document.createElement('dt')
  const detail = document.createElement('dd')
  const span = document.createElement('span')
  label.textContent = name
  span.textContent = (compact ? short(content) : content) || '—'
  detail.append(span)
  if (content && copy) {
    span.title = content
    const b = actionButton('', async () => {
      try {
        await navigator.clipboard.writeText(content)
        icon.setAttribute('href', '#tick')
        b.setAttribute('aria-label', 'Copied')
        setTimeout(() => {
          b.setAttribute('aria-label', 'Copy ' + name)
          icon.setAttribute('href', '#copy')
        }, 1400)
      } catch {
        span.textContent = content
        const range = document.createRange()
        range.selectNodeContents(span)
        window.getSelection()?.removeAllRanges()
        window.getSelection()?.addRange(range)
      }
    })
    b.className = 'icon'
    b.setAttribute('aria-label', 'Copy ' + name)
    const glyph = document.createElementNS('http://www.w3.org/2000/svg', 'svg')
    const icon = document.createElementNS(glyph.namespaceURI!, 'use')
    icon.setAttribute('href', '#copy')
    glyph.append(icon)
    b.append(glyph)
    detail.append(b)
  }
  line.append(label, detail)
  return line
}

function next(p: Position): 'pay' | 'refund' | 'close' {
  if (p.remaining === '0') return 'close'
  return BigInt(state.slot || '0') >= BigInt(p.until) ? 'refund' : 'pay'
}

function selected() {
  const p = state.position
  return managing && p && p.id === value('lookup-id') && p.maker === value('maker') ? p : null
}

function preview() {
  const p = selected()
  const amount = p ? p.remaining : managing ? '' : value('amount')
  const until = p ? p.until : managing ? '' : value('until')
  const maker = managing ? value('maker') : state.wallet
  const payee = p ? p.payee : managing ? '' : value('payee')
  const mint = p ? p.mint : managing ? '' : value('mint')
  const status = p ? { close: 'Settled', refund: 'Refundable', pay: 'Funded' }[next(p)] : managing ? 'Lookup' : 'Draft'
  text('phase', status)
  text('summary-title', p ? 'Remaining balance' : managing ? 'Escrow details' : 'Escrow preview')
  text('total', format(amount))
  get('total').classList.toggle('long', amount.length > 13)
  get('details').replaceChildren(
    row('Maker', maker, true, true), row('Recipient', payee, true, true),
    row('Token mint', mint, true, true), row('Expiry slot', format(until)))
  if (p) {
    get('details').append(row('Custody', p.custody, true, true), row('Surplus', format(p.surplus) + ' units'))
  }
  visible('position', !!p)
  visible('find-guide', !p)
  if (!p) return
  const action = next(p)
  const mine = p.maker === state.wallet
  text('position-title', 'Escrow #' + p.id)
  text('position-status', status)
  text('position-note', !mine ? 'Only the maker can manage this escrow. Connect the matching wallet.' : {
    pay: 'Release all ' + format(p.remaining) + ' raw units to the recipient before slot ' + format(p.until) + '.',
    refund: 'The deadline has passed. Return all ' + format(p.remaining) + ' raw units to your wallet.',
    close: 'Recover the account rent and return any surplus tokens to your wallet.',
  }[action])
  text('position-action', { pay: 'Pay recipient', refund: 'Refund deposit', close: 'Close escrow' }[action])
  button('position-action').disabled = !mine || state.busy
  visible('advance', action === 'pay' && state.mode === 'demo')
}

function task(manage: boolean) {
  managing = manage
  pressed('new', !manage)
  pressed('manage', manage)
  visible('open-form', !manage)
  visible('management', manage)
  preview()
}

const titles: Record<Action, string> = {
  open: 'Review deposit', pay: 'Review payment', refund: 'Review refund', close: 'Review closure',
}
function review(r: Review) {
  const demo = state.mode === 'demo'
  const d = dialog('review')
  text('review-title', titles[r.action])
  const explanation = {
    open: 'The maker can pay this recipient before expiry or sign a refund from the expiry slot onward.',
    pay: 'Release the entire unpaid balance to the fixed recipient before expiry.',
    refund: 'Return the unpaid balance to the maker. The original recipient receives no tokens.',
    close: 'Close both accounts and return rent and any surplus to the maker.',
  }[r.action]
  text('review-copy', explanation + (demo ? ' This demo stays in this tab.' :
    ' The maker funds any missing token account. The network fee excludes rent.'))
  const lines = [
    row('Network', demo ? 'Local demo' : 'Solana Devnet'), row('Escrow ID', r.id),
    row(r.action === 'close' ? 'Surplus' : 'Amount', format(r.action === 'close' ? r.surplus : r.amount) + ' raw units'),
    r.action === 'refund' || r.action === 'close'
      ? row('Return to maker', r.maker, true) : row('Recipient', r.payee, true),
    row('Token mint', r.mint, true), row('Slot / expiry', format(state.slot) + ' / ' + format(r.until)),
  ]
  if (r.fee) lines.push(row('Network fee', format(r.fee) + ' lamports'))
  get('review-details').replaceChildren(...lines)
  get('wire-details').replaceChildren(
    row('Program', state.programId, true), row('Maker', r.maker, true), row('State', r.state, true),
    row('Custody', r.custody, true), row(r.action === 'open' ? 'Source account' : 'Destination', r.wallet, true),
    row('Remaining', format(r.remaining)), row('Balance', format(r.balance)), row('Surplus', format(r.surplus)),
    row('Unsigned transaction · Base64', r.wire, true))
  text('simulate', r.simulated ? 'Simulated' : state.busy ? 'Simulating…' : 'Simulate')
  text('confirm', demo ? 'Confirm demo' : state.busy && r.simulated ? 'Awaiting wallet…' : 'Sign and send')
  const expired = (r.action === 'open' || r.action === 'pay') && BigInt(state.slot) >= BigInt(r.until)
  button('simulate').disabled = state.busy || r.simulated || expired
  button('confirm').disabled = state.busy || !r.simulated || expired
  button('cancel').disabled = state.busy
  message('review-error', state.error)
  const cost = r.units ? ' · ' + format(r.units) + ' CU' : ''
  message('simulation', r.simulated ? demo ? 'Local simulation passed.' : 'Devnet simulation passed' + cost : '')
  if (!d.open) {
    d.querySelector('details')!.open = false
    d.showModal()
    d.scrollTop = 0
  }
}

function wallets() {
  const demo = state.mode === 'demo'
  const d = dialog('connection')
  const choices = get('wallet-options')
  choices.replaceChildren()
  text('wallet-title', demo ? 'Demo wallet' : state.wallet ? 'Devnet wallet' : 'Connect wallet')
  if (state.wallet) {
    text('wallet-note', demo ? 'Public example address. Resetting the demo clears all local escrows.' :
      'Use a disposable Solana Devnet wallet with test tokens only.')
    const code = document.createElement('code')
    code.textContent = state.wallet
    choices.append(code, actionButton(demo ? 'Reset demo' : 'Disconnect wallet', () => {
      d.close()
      if (demo) switchMode('demo')
      else void model.disconnect()
    }))
  } else {
    text('wallet-note', state.wallets.length ? 'Choose a wallet for Solana Devnet.' :
      'No compatible wallet detected. Enable a Solana Wallet Standard extension and try again.')
    for (const name of state.wallets) {
      choices.append(actionButton(name, () => {
        d.close()
        void model.connect(name)
      }))
    }
  }
}

function render(current: State) {
  const previous = state.wallet
  state = current
  const demo = state.mode === 'demo'
  const online = !demo && !!state.programId
  pressed('demo', demo)
  pressed('devnet', !demo)
  text('slot-label', state.busy ? 'Working…' : demo ? 'Demo slot' : 'Devnet slot')
  text('slot', format(state.slot))
  text('scope', demo ? 'Local demo. No wallet or network required.' : 'Devnet only. Use disposable accounts and test tokens.')
  text('wallet-label', demo ? 'Demo wallet' : state.wallet ? short(state.wallet) : 'Connect wallet')
  message('network-info', demo ? '' : online ? 'Devnet program · ' + state.programId :
    'Devnet program ID is not configured. You can connect a wallet or switch to Demo.')
  message('alert', state.review ? '' : state.error)
  message('notice', state.notice)
  visible('submitted', !!state.signature)
  text('signature', state.signature)
  if (state.wallet !== previous && (!value('maker') || value('maker') === previous)) {
    input('maker').value = state.wallet
  }
  for (const control of document.querySelectorAll<HTMLInputElement | HTMLButtonElement>('main input, main button, header button')) {
    control.disabled = state.busy
  }
  button('mine').disabled = !state.wallet || state.busy
  button('find').disabled = state.busy || (!demo && !online)
  button('deposit').disabled = state.busy || (!demo && !online)
  visible('deposit', demo || !!state.wallet || !online)
  visible('open-connect', !demo && !state.wallet && online)
  if (state.review) review(state.review)
  else dialog('review').close()
  if (dialog('connection').open) wallets()
  preview()
}

function fill(demo: boolean) {
  for (const key of ['id', 'amount', 'mint', 'payee', 'until'] as const) {
    input(key).value = demo ? DEMO[key] : ''
  }
  input('maker').value = demo ? DEMO.maker : ''
  input('lookup-id').value = demo ? DEMO.id : ''
}

function switchMode(mode: 'demo' | 'devnet') {
  fill(mode === 'demo')
  model.setMode(mode)
  task(false)
}

function showWallet() {
  wallets()
  dialog('connection').showModal()
}
button('help').onclick = () => dialog('guide').showModal()
button('wallet').onclick = button('open-connect').onclick = showWallet
for (const b of document.querySelectorAll<HTMLButtonElement>('.dismiss')) {
  b.onclick = () => b.closest('dialog')!.close()
}
button('demo').onclick = () => { if (state.mode !== 'demo') switchMode('demo') }
button('devnet').onclick = () => { if (state.mode !== 'devnet') switchMode('devnet') }
button('new').onclick = () => task(false)
button('manage').onclick = () => task(true)
button('mine').onclick = () => { input('maker').value = state.wallet; preview() }
for (const form of document.forms) form.oninput = preview
get<HTMLFormElement>('open-form').onsubmit = event => {
  event.preventDefault()
  if (!state.wallet) return showWallet()
  void model.review({ action: 'open', id: value('id'), mint: value('mint'),
    payee: value('payee'), amount: value('amount'), until: value('until') })
}
get<HTMLFormElement>('find-form').onsubmit = event => {
  event.preventDefault()
  void model.inspect({ id: value('lookup-id'), maker: value('maker') })
}
button('position-action').onclick = () => {
  const p = selected()
  if (p && p.maker === state.wallet) void model.review({ action: next(p), id: p.id })
}
button('advance').onclick = () => {
  const p = selected()
  if (!p) return
  model.advanceDemo(p.until)
  if (value('until') === p.until) {
    const future = BigInt(p.until) + 17n
    input('until').value = future < 1n << 64n ? String(future) : ''
  }
}
dialog('review').oncancel = event => {
  event.preventDefault()
  if (!state.busy) model.cancel()
}
button('cancel').onclick = () => model.cancel()
button('simulate').onclick = () => { void model.simulate() }
button('confirm').onclick = async () => {
  const r = state.review
  if (!r?.simulated) return
  await model.confirm()
  if (state.review || state.error || state.wallet !== r.maker) return
  input('maker').value = r.maker
  input('lookup-id').value = r.id
  task(true)
  if (state.mode === 'demo' && r.action === 'open') {
    const nextId = BigInt(r.id) + 1n
    input('id').value = nextId < 1n << 64n ? String(nextId) : ''
  }
  get('notice').scrollIntoView({ block: 'nearest' })
}

fill(true)
model.subscribe(render)
