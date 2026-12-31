/** Inline the build and check the exact file attached to the GitHub Actions run. */
import { readFile, writeFile } from 'node:fs/promises'
import assert from 'node:assert/strict'
import { pathToFileURL } from 'node:url'
import { resolve } from 'node:path'
import { chromium } from 'playwright-core'

const output = resolve('Rootbit-Airdrop.html')
const css = await readFile('style.css', 'utf8')
const script = await readFile('app.js', 'utf8')
assert(!script.toLowerCase().includes('</script'))
let html = (await readFile('index.html', 'utf8'))
  .replace('<link rel="stylesheet" href="./style.css">', () => '<style>' + css + '</style>')
  .replace('<script type="module" src="./app.js"></script>', () => '<script type="module">' + script + '</script>')
for (const file of ['mark.svg', 'favicon.svg', 'ibm-plex-sans.woff2', 'manrope.woff2']) {
  assert(html.includes('./' + file))
  const type = file.endsWith('.svg') ? 'image/svg+xml' : 'font/woff2'
  html = html.replaceAll('./' + file, 'data:' + type + ';base64,' + await readFile(file, 'base64'))
}
await writeFile(output, html)

const browser = await chromium.launch({ channel: 'chrome' })
const runs = {}
async function rehearse(name, width, first, order) {
  const page = await browser.newPage({ viewport: { width, height: 900 }, acceptDownloads: true })
  page.setDefaultTimeout(7500)
  const errors = []
  page.on('pageerror', error => { console.error(error); errors.push(error.message) })
  page.on('console', item => { if (item.type() === 'error') console.error(item.text()) })
  await page.route(/^https?:/, route => { errors.push(route.request().url()); return route.abort() })
  await page.addInitScript(() => {
    // Observe attempts to discover or use a real wallet.
    window.walletProbes = 0
    window.addEventListener('wallet-standard:app-ready', () => window.walletProbes++)
    Object.defineProperty(window, 'solana', { get() { window.walletProbes++; return undefined } })
  })
  const at = id => page.locator('#' + id)
  const text = id => at(id).textContent()
  const shot = async label => {
    await page.evaluate(() => document.fonts.ready.then(() => true))
    await page.screenshot({ path: 'evidence/' + label + '.png', fullPage: true })
  }
  const layout = async () => {
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth &&
      [...document.querySelectorAll('button')].every(b => {
        const r = b.getBoundingClientRect()
        return !r.width || (r.left >= 0 && r.right <= innerWidth)
      })), name + ' layout')
  }
  const open = async action => {
    await at(action).click()
    await page.locator('dialog[open]').waitFor()
    await layout()
  }
  const accept = async action => {
    await open(action)
    if (action !== 'advance' && action !== 'again') assert.equal(await text('approve'), 'Sign offline')
    await at('approve').click()
    await page.waitForFunction(() => !document.querySelector('dialog').open ||
      document.querySelector('#sign-error').textContent)
    assert.equal(await text('sign-error'), '')
    assert.equal(await text('error'), '')
    await layout()
  }
  await page.goto(pathToFileURL(output).href)
  await page.waitForFunction(() => document.querySelector('#fund') || document.querySelector('#error').textContent)
  assert.equal(await text('error'), '')
  await layout()
  if (name === 'all') await shot('desktop')
  await open('fund')
  await at('cancel').click()
  assert.equal(await text('count'), '0')
  assert(await at('export').isDisabled())
  await accept('fund')
  await at('split').evaluate((slider, value) => {
    slider.value = String(value)
    slider.dispatchEvent(new Event('input'))
  }, first)
  assert.equal(await text('grant-0'), first + ' DROP')
  assert.equal(await text('grant-1'), 1000 - first + ' DROP')
  if (name === 'all') await shot('split')
  await accept('allocate')
  assert.equal(await at('settle').count(), 0)
  if (name === 'partial') {
    await shot('mobile')
    await open('claim-0')
    assert.match(await text('label'), /Avery/)
    await shot('wallet')
    await page.keyboard.press('Escape')
    assert.equal(await text('count'), '2')
  }
  let left = 1000
  for (const index of order) {
    await accept('claim-' + index)
    left -= index === 0 ? first : 1000 - first
    assert.equal(await text('pool'), left.toLocaleString('en-US'))
    assert.equal(await at('claim-' + index).count(), 0)
  }
  await accept('advance')
  assert.equal(await text('slot'), '121')
  assert.equal(await page.locator('button[id^=claim-]').count(), 0)
  assert.equal(await at('retire').count(), 0)
  await accept('settle')
  assert.equal(await text('pool'), '0')
  await accept('retire')
  assert.equal(await text('count'), String(4 + order.length))
  assert.equal(await text('heading'), 'All tokens accounted for')
  const download = page.waitForEvent('download')
  await at('export').click()
  const file = await download
  assert.equal(file.suggestedFilename(), 'Rootbit-Airdrop.json')
  runs[name] = JSON.parse(await readFile(await file.path(), 'utf8'))
  await accept('again')
  assert.equal(await text('count'), '0')
  assert(await at('fund').isVisible())
  assert.equal(await page.evaluate(() => window.walletProbes), 0)
  assert.deepEqual(errors, [])
  console.log(name, 'offline run', width, 'px, paid', 1000 - left, 'returned', left)
  await page.close()
}

try {
  await rehearse('all', 1360, 620, [1, 0])
  await rehearse('partial', 390, 375, [0])
  await rehearse('none', 320, 1, [])
  await writeFile('evidence/browser-wire.json', JSON.stringify(runs, null, 2) + '\n')
} finally {
  await browser.close()
}
