const el = id => document.getElementById(id)
const element = (name, value, cls) => {
  const node = document.createElement(name)
  if (value !== undefined) node.textContent = value
  if (cls) node.className = cls
  return node
}
let session, busy = false
const statuses = { free: 'No reservation', reserved: 'Reserved', admitted: 'Checked in' }
const past = { reserve: 'reserved', cancel: 'canceled', admit: 'checked in' }
const labels = { reserve: 'Reserve', cancel: 'Cancel', admit: 'Check in' }

function addDetails(node, fields) {
  for (const [key, value] of Object.entries(fields)) {
    node.append(element('dt', key), element('dd', value))
  }
}
function guestRow(guest) {
  const row = element('li', undefined, 'guest ' + guest.status + '-row')
  row.dataset.id = guest.id
  const name = element('div')
  name.append(element('strong', guest.name), element('span', statuses[guest.status], 'badge ' + guest.status))
  const actions = element('div', undefined, 'actions')
  function button(action) {
    const control = element('button', labels[action], action)
    control.setAttribute('aria-label', labels[action] + ' · ' + guest.name)
    control.onclick = () => request({ action, id: guest.id, revision: session.revision })
    actions.append(control)
  }
  if (guest.status === 'free') button('reserve')
  if (guest.status === 'reserved') { button('cancel'); button('admit') }
  if (guest.status === 'admitted') actions.append(element('span', '✓  Admitted', 'done'))
  const letters = guest.name.split(' ').map(word => word[0]).join('')
  row.append(element('span', letters, 'avatar'), name, actions)
  return row
}
function receipt(entry) {
  const box = element('details')
  const summary = element('summary')
  const line = element('span', undefined, 'summary')
  const guest = session.guests.find(person => person.id === entry.id)
  const label = entry.ok ? guest.name + ' · ' + past[entry.action] : guest.name + ' · rejected'
  line.append(element('span', label, entry.ok ? '' : 'failure'),
    element('span', entry.ok ? entry.cu.toLocaleString('en-US') + ' CU' : '#' + entry.error))
  summary.append(line)
  const data = element('dl')
  addDetails(data, { Action: labels[entry.action], Result: entry.message,
    Fee: entry.fee + ' lamports', 'Compute units': entry.cu, Signature: entry.signature,
    'Transaction SHA-256': entry.transaction_sha256 })
  box.append(summary, data)
  return box
}

function render(state) {
  session = state
  el('bank').textContent = 'Local bank'
  el('bank').className = 'bank live'
  el('available').textContent = state.available
  el('total').textContent = '/ ' + state.capacity
  el('counts').textContent = state.reserved + ' reserved · ' + state.admitted + ' checked in'
  el('revision').textContent = 'Revision ' + state.revision
  el('meter').replaceChildren(...Array.from({ length: state.capacity }, (_, i) =>
    element('i', undefined, i < state.capacity - state.available ? 'used' : '')))
  el('guests').replaceChildren(...state.guests.map(guestRow))
  el('history').replaceChildren(...state.history.map(receipt))
  if (!state.history.length) el('history').append(el('empty').content.cloneNode(true))
  el('history').scrollTop = 0
  el('details').replaceChildren()
  addDetails(el('details'), { Bank: 'LiteSVM', Program: state.program, 'ELF SHA-256': state.elf_sha256 })
}
function notice(message, failed = false) {
  el('notice').className = failed ? 'error' : ''
  el('notice').textContent = message
}
async function request(change) {
  if (busy) return
  busy = true
  document.querySelectorAll('button').forEach(b => { b.disabled = true })
  if (change) notice('Updating the local bank…')
  try {
    const response = await fetch('/api', change ? {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(change)
    } : { cache: 'no-store' })
    const result = await response.json()
    if (!response.ok) throw new Error(result.error || 'Request failed.')
    render(result)
    if (!change) return
    if (change.action === 'reset') { notice('Demo reset. All places are available.'); return }
    const first = result.history[0]
    if (!first.ok) {
      const help = { 7204: 'No places left. Cancel a reservation to free one.',
                     7207: 'The list changed in another tab. Review it and try again.' }
      notice((help[first.error] || first.message) + ' (' + first.error + ')', true)
    } else {
      notice(result.guests.find(g => g.id === first.id).name + ' · ' + past[first.action] + '.')
    }
  } catch (error) {
    el('bank').className = 'bank'
    el('bank').textContent = 'Check connection'
    notice(error.message + ' Check the local server and reload.', true)
  } finally {
    busy = false
    document.querySelectorAll('button').forEach(b => { b.disabled = !session })
  }
}
el('reset').onclick = () => request({ action: 'reset' })
request()
