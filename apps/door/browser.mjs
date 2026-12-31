import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { chromium } from 'playwright-core'

const dir = process.argv[2]
const origin = 'http://127.0.0.1:8787'
const report = JSON.parse(readFileSync(dir + '/door.json', 'utf8'))
const browser = await chromium.launch({ channel: 'chrome', headless: true })
const context = await browser.newContext({ viewport: { width: 1360, height: 920 } })
const errors = []
await context.route('**/*', route => {
  const url = route.request().url()
  if (new URL(url).origin === origin) return route.continue()
  errors.push(url)
  return route.abort()
})
context.on('page', page => page.on('pageerror', e => errors.push(e.message)))
const page = await context.newPage()
const click = (tab, id, action) => tab.locator('.guest[data-id="' + id + '"] button.' + action).click()
const ready = async tab => {
  await tab.goto(origin)
  await tab.locator('#bank.live').waitFor()
  assert.equal(await tab.locator('#available').textContent(), '2')
  assert.equal(await tab.locator('#guests li').count(), 3)
  assert.ok((await tab.locator('#details').textContent()).includes(report.elf_sha256))
}
async function capture(name) {
  await page.evaluate(() => document.fonts.ready.then(() => window.scrollTo(0, 0)))
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  await page.screenshot({ path: dir + '/' + name + '.png', fullPage: true })
}
try {
  await ready(page)
  await capture('desktop')
  const other = await context.newPage()
  await ready(other)
  await click(page, 0, 'reserve')
  await page.locator('.reserved-row[data-id="0"]').waitFor()
  await click(other, 1, 'reserve')
  await other.locator('#notice.error').filter({ hasText: '7207' }).waitFor()
  assert.equal(await other.locator('#available').textContent(), '1')
  await other.close()
  await click(page, 1, 'reserve')
  await page.locator('.reserved-row[data-id="1"]').waitFor()
  await click(page, 2, 'reserve')
  await page.locator('#notice.error').filter({ hasText: '7204' }).waitFor()
  assert.equal(await page.locator('#revision').textContent(), 'Revision 2')
  assert.equal(await page.locator('#available').textContent(), '0')
  await click(page, 0, 'cancel')
  await page.locator('.free-row[data-id="0"]').waitFor()
  await click(page, 2, 'reserve')
  await page.locator('.reserved-row[data-id="2"]').waitFor()
  await click(page, 1, 'admit')
  await page.locator('.admitted-row[data-id="1"]').waitFor()
  assert.equal(await page.locator('#revision').textContent(), 'Revision 5')
  assert.equal(await page.locator('#counts').textContent(), '1 reserved · 1 checked in')
  assert.equal(await page.locator('#history details').count(), 7)
  await capture('activity')
  await page.setViewportSize({ width: 375, height: 812 })
  await capture('mobile')
  const receipt = page.locator('#history details').first()
  await receipt.locator('summary').click()
  await receipt.locator('dl').waitFor()
  assert.match(await receipt.locator('dd').last().textContent(), /^[a-f0-9]{64}$/)
  await capture('receipt')
  await page.locator('#reset').click()
  await page.locator('#history .empty').waitFor()
  assert.equal(await page.locator('#available').textContent(), '2')
  assert.deepEqual(errors, [])
  console.log('Door passed on Chrome with signed actions, two tabs, receipts and reset.')
} catch (error) {
  console.error(errors)
  await page.screenshot({ path: dir + '/failure.png', fullPage: true })
  throw error
} finally {
  await browser.close()
}
