/** GitHub Actions only. Route all external traffic to in-process fixtures. */
import assert from 'node:assert/strict'
import { mkdir, writeFile } from 'node:fs/promises'
import { chromium } from 'playwright-core'
import {
  address, getAddressDecoder, getAddressEncoder, getBase58Decoder, getProgramDerivedAddress,
} from '@solana/kit'

const host = 'http://127.0.0.1:8080'
const endpoint = 'https://api.devnet.solana.com/'
const blockhash = process.env.LITESVM_BLOCKHASH
assert(blockhash, 'Use the blockhash of the offline LiteSVM replay')
const encode = key => getAddressEncoder().encode(address(key))
const decode = bytes => getAddressDecoder().decode(bytes)
const fixture = n => decode(new Uint8Array(32).fill(n))
const program = fixture(91), mint = fixture(83), payee = fixture(84)
const token = address('TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA')
const ata = address('ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL')
const payload = { amount: '1000000', id: '1', mint, payee, until: '217' }
const errors = [], requests = []
let transactions, settlement, slot
let stateKey, custodyKey, simulated, rejectSimulation = true

async function accounts(maker) {
  const id = Buffer.alloc(8)
  id.writeBigUInt64LE(BigInt(payload.id))
  ;[stateKey] = await getProgramDerivedAddress({ programAddress: program, seeds: ['escrow', encode(maker), id] })
  ;[custodyKey] = await getProgramDerivedAddress({ programAddress: ata,
    seeds: [encode(stateKey), encode(token), encode(mint)] })
}

function accountInfo(key) {
  if (key === program) return { executable: true }
  assert([stateKey, custodyKey].includes(key), 'unexpected account ' + key)
  if (!transactions.length || transactions.length === 3) return null
  const remaining = transactions.length === 1 ? BigInt(payload.amount) : 0n
  const state = key === stateKey
  const data = Buffer.alloc(state ? 80 : 165)
  data.set(encode(state ? custodyKey : mint), 0)
  data.set(encode(state ? payee : stateKey), 32)
  data.writeBigUInt64LE(remaining, 64)
  if (state) data.writeBigUInt64LE(BigInt(payload.until), 72)
  else data[108] = 1
  return { owner: state ? program : token, executable: false, data: [data.toString('base64'), 'base64'] }
}

function rpc(method, params) {
  requests.push(method)
  const context = { slot }
  switch (method) {
    case 'getSlot': return slot
    case 'getBlockHeight': return 100
    case 'getAccountInfo': return { context, value: accountInfo(params[0]) }
    case 'getLatestBlockhash': return { context, value: { blockhash, lastValidBlockHeight: 99999 } }
    case 'getFeeForMessage': return { context, value: 5000 }
    case 'simulateTransaction':
      assert.equal(params[1].sigVerify, false)
      assert.equal(params[1].replaceRecentBlockhash, false)
      simulated = rejectSimulation ? null : Buffer.from(params[0], 'base64')
      return { context, value: { err: rejectSimulation ? { InstructionError: [1, { Custom: 7003 }] } : null,
        unitsConsumed: 1234 } }
    case 'sendTransaction': {
      const [wire, opts] = params
      assert.equal(opts.skipPreflight, false)
      const tx = Buffer.from(wire, 'base64')
      assert.equal(tx[0], 1)
      assert(simulated && tx.subarray(65).equals(simulated.subarray(65)), 'sent an unreviewed message')
      simulated = null
      const action = ['open', settlement, 'close'][transactions.length]
      assert(action, 'unexpected submission')
      transactions.push({ action, wire, slot: String(context.slot) })
      return getBase58Decoder().decode(tx.subarray(1, 65))
    }
    case 'getSignatureStatuses': return { context, value: [{ confirmationStatus: 'confirmed', err: null }] }
    default: throw new Error('unexpected RPC ' + method)
  }
}

async function intercept(route) {
  const req = route.request()
  if (new URL(req.url()).origin === host) return route.continue()
  try {
    assert.equal(req.url(), endpoint)
    const headers = { 'access-control-allow-origin': host, 'access-control-allow-methods': 'POST, OPTIONS',
      'access-control-allow-headers': 'content-type' }
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers })
    assert.equal(req.method(), 'POST')
    const { method, params, id } = req.postDataJSON()
    await route.fulfill({ headers, json: { jsonrpc: '2.0', id, result: rpc(method, params) } })
  } catch (e) {
    errors.push(String(e))
    console.error(e)
    await route.abort()
  }
}

async function mockWallet(page) {
  const raw = await page.evaluate(async () => {
    const pair = await crypto.subtle.generateKey('Ed25519', false, ['sign', 'verify'])
    const publicKey = new Uint8Array(await crypto.subtle.exportKey('raw', pair.publicKey))
    const account = { publicKey, chains: ['solana:devnet'] }
    window.testWallet = { account, attempts: 0, failure: 'decline' }
    window.addEventListener('wallet-standard:app-ready', event => {
      event.detail.register({ name: 'Offline wallet', accounts: [account], features: {
        'standard:connect': { connect: async () => ({ accounts: [account] }) },
        'standard:disconnect': { disconnect: async () => {} },
        'standard:events': { on: (_, cb) => {
          window.testWallet.change = cb
          return () => { window.testWallet.change = null }
        } },
        'solana:signTransaction': { signTransaction: async ({ chain, transaction }) => {
          if (chain !== 'solana:devnet' || transaction[0] !== 1) throw new Error('Unexpected wallet request')
          window.testWallet.attempts++
          if (window.testWallet.failure === 'decline') throw new Error('Wallet declined the request.')
          const copy = Uint8Array.from(transaction)
          if (window.testWallet.failure === 'mutate') copy[copy.length - 1] ^= 1
          const signature = await crypto.subtle.sign('Ed25519', pair.privateKey, copy.slice(65))
          copy.set(new Uint8Array(signature), 1)
          return [{ signedTransaction: copy }]
        } },
      } })
    })
    return [...publicKey]
  })
  const maker = decode(Uint8Array.from(raw))
  await page.evaluate(key => { window.testWallet.account.address = key }, maker)
  await accounts(maker)
  return maker
}

async function shot(page, name) {
  await page.evaluate(() => document.fonts.ready.then(() => true))
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), name + ' overflows')
  await page.screenshot({ path: 'screenshots/' + name + '.png', fullPage: true, animations: 'disabled' })
}

async function visible(page, selector, pattern) {
  const target = page.locator(selector)
  await target.waitFor({ state: 'visible' })
  if (pattern) assert.match(await target.innerText(), pattern)
}

async function approve(page, id) {
  if (id) await page.click(id)
  await visible(page, '#review')
  assert(await page.isDisabled('#confirm'))
  await page.click('#simulate')
  await visible(page, '#simulation', /passed/i)
  await page.click('#confirm')
  await page.locator('#review').waitFor({ state: 'hidden' })
}

async function demo(page) {
  await page.goto(host)
  await page.waitForFunction(() => document.querySelector('#amount').value === '1000000')
  await shot(page, 'desktop')
  await page.click('#help')
  await visible(page, '#guide')
  await page.keyboard.press('Escape')
  await page.fill('#amount', '0')
  await page.click('#deposit')
  await visible(page, '#alert', /greater than zero/i)
  await page.fill('#amount', '18446744073709551616')
  await page.click('#deposit')
  await visible(page, '#alert', /64-bit/)
  await page.fill('#amount', '9007199254740993')
  await page.click('#deposit')
  await visible(page, '#review-details', /9,007,199,254,740,993/)
  await page.click('#cancel')
  await page.fill('#amount', payload.amount)
  await page.click('#deposit')
  await visible(page, '#review')
  await shot(page, 'review')
  await approve(page)
  await visible(page, '#position-action', /Pay recipient/)
  await page.click('#find')
  await visible(page, '#position-status', /Funded/)
  await shot(page, 'funded')
  await approve(page, '#position-action')
  await visible(page, '#position-action', /Close escrow/)
  await approve(page, '#position-action')
  await page.click('#find')
  await visible(page, '#alert', /No escrow found/)
  await page.click('#devnet')
  await visible(page, '#network-info', /not configured/)
  assert(await page.isDisabled('#deposit'))
  await page.click('#demo')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.evaluate(() => window.scrollTo(0, 0))
  await shot(page, 'mobile')
  await approve(page, '#deposit')
  await page.click('#advance')
  await visible(page, '#slot', /^217$/)
  await visible(page, '#position-action', /Refund deposit/)
  await shot(page, 'mobile-refund')
  await approve(page, '#position-action')
  await visible(page, '#position-action', /Close escrow/)
  await approve(page, '#position-action')
  assert.deepEqual(requests, [], 'demo should never make RPC calls')
}

async function refusals(page) {
  await page.click('#simulate')
  await visible(page, '#review-error', /Simulation failed.*7003.*expiry/)
  assert(await page.isDisabled('#confirm'))
  assert.equal(await page.evaluate(() => window.testWallet.attempts), 0)
  rejectSimulation = false
  // An account change event invalidates even a successfully simulated review.
  await page.click('#simulate')
  await visible(page, '#simulation', /1,234 CU/)
  await page.evaluate(() => window.testWallet.change({ accounts: [window.testWallet.account] }))
  await page.locator('#review').waitFor({ state: 'hidden' })
  assert.equal(await page.evaluate(() => window.testWallet.attempts), 0)
  await page.click('#deposit')
  await visible(page, '#review')
  assert(await page.isDisabled('#confirm'))
  for (const [failure, pattern] of [['decline', /declined/], ['mutate', /changed the reviewed/]]) {
    await page.evaluate(value => { window.testWallet.failure = value }, failure)
    await page.click('#simulate')
    await visible(page, '#simulation', /1,234 CU/)
    await page.click('#confirm')
    await visible(page, '#review-error', pattern)
    assert(await page.isDisabled('#confirm'))
    assert.equal(transactions.length, 0)
  }
}

async function expireReview(page) {
  await page.click('#find')
  await visible(page, '#position-action', /Pay recipient/)
  await page.click('#position-action')
  await visible(page, '#review-details', /216 \/ 217/)
  await page.click('#simulate')
  await visible(page, '#simulation', /passed/i)
  const attempts = await page.evaluate(() => window.testWallet.attempts)
  slot = 217
  await page.click('#confirm')
  await visible(page, '#review-error', /Payment expired at slot 217.*Find escrow/)
  assert(await page.isDisabled('#confirm'))
  assert(await page.isDisabled('#simulate'))
  assert.equal(await page.evaluate(() => window.testWallet.attempts), attempts)
  assert.equal(transactions.length, 1)
  await page.click('#cancel')
}

async function devnet(page, outcome) {
  transactions = []
  settlement = outcome
  slot = 200
  simulated = null
  rejectSimulation = outcome === 'pay'
  await page.setViewportSize({ width: 1440, height: 960 })
  await page.goto(host + '/mock/')
  await page.waitForFunction(() => document.querySelector('#amount').value === '1000000')
  const maker = await mockWallet(page)
  await page.click('#devnet')
  assert((await page.innerText('#network-info')).includes(program), 'wrong mock build')
  await page.click('#wallet')
  await page.getByRole('button', { name: 'Offline wallet' }).click()
  await page.waitForFunction(() => document.querySelector('#slot').textContent === '200')
  for (const [name, value] of Object.entries(payload)) await page.fill('#' + name, value)
  await page.click('#deposit')
  await visible(page, '#review-details', /5,000 lamports/)
  if (outcome === 'pay') await refusals(page)
  await page.evaluate(() => { window.testWallet.failure = '' })
  for (const action of ['open', outcome, 'close']) {
    if (action !== 'open') {
      slot = action === 'close' ? 217 : 216
      if (action === 'refund') await expireReview(page)
      await page.click('#find')
      const labels = { pay: /Pay recipient/, refund: /Refund deposit/, close: /Close escrow/ }
      await visible(page, '#position-action', labels[action])
      await page.click('#position-action')
      await visible(page, '#review-details', new RegExp(slot + ' / 217'))
      const details = await page.textContent('#review-details')
      assert(details.includes(action === 'pay' ? payee : maker), 'incorrect recipient in wallet review')
      if (action === 'refund') {
        assert(!details.includes(payee), 'unexpected original recipient in refund review')
        await shot(page, 'wallet-refund')
      }
    }
    await approve(page)
    await page.waitForFunction(() => document.querySelector('#notice').textContent.includes('confirmed'))
    assert.equal(transactions.at(-1).action, action)
    await visible(page, '#signature', /\w{30}/)
  }
  assert.equal(transactions.length, 3)
  await page.click('#wallet')
  await page.getByRole('button', { name: 'Disconnect wallet' }).click()
  await visible(page, '#wallet-label', /Connect wallet/)
  return transactions
}

await mkdir('screenshots', { recursive: true })
const browser = await chromium.launch({ channel: 'chrome', headless: true })
const context = await browser.newContext({ viewport: { width: 1440, height: 960 }, serviceWorkers: 'block' })
await context.route('**/*', intercept)
const page = await context.newPage()
page.setDefaultTimeout(9000)
page.on('pageerror', e => { errors.push(String(e)); console.error(e) })
try {
  await demo(page)
  const pay = await devnet(page, 'pay')
  const refund = await devnet(page, 'refund')
  assert.deepEqual(errors, [])
  await writeFile('browser-wire.json', JSON.stringify({ pay, refund }, null, 2) + '\n')
  console.log('Escrow UI passed. Offline signatures for LiteSVM', pay.length + refund.length)
  console.log('Expired payment stopped before signing. Refund reviewed at the expiry slot.')
} catch (e) {
  console.error(await page.locator('body').innerText())
  await page.screenshot({ path: 'screenshots/failure.png', fullPage: true })
  throw e
} finally {
  await browser.close()
}
