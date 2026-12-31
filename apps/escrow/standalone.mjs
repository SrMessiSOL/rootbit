// Package the same tested, unconfigured site for a local, offline preview.
import { readFile, writeFile } from 'node:fs/promises'
import assert from 'node:assert/strict'
import { chromium } from 'playwright-core'
import { pathToFileURL } from 'node:url'
import { resolve } from 'node:path'

const read = (file, encoding = 'utf8') => readFile('dist/' + file, encoding)
let html = await read('index.html')
const css = await read('style.css')
const script = await read('app.js')
assert(!script.toLowerCase().includes('</script'))
html = html.replace(/<link rel="preload"[^>]+>/g, '')
  .replace('<link rel="stylesheet" href="./style.css">', () => '<style>' + css + '</style>')
  .replace('<script type="module" src="./app.js"></script>', () => '<script type="module">' + script + '</script>')
for (const file of ['manrope.woff2', 'ibm-plex-sans.woff2', 'mark.svg', 'favicon.svg']) {
  const type = file.endsWith('svg') ? 'image/svg+xml' : 'font/woff2'
  const inline = 'data:' + type + ';base64,' + await read(file, 'base64')
  assert(html.includes('./' + file))
  html = html.replaceAll('./' + file, inline)
}
html = html.replace('class="brand" href="./"', 'class="brand" href="#"')
const output = resolve('Rootbit-Escrow.html')
await writeFile(output, html)
const browser = await chromium.launch({ channel: 'chrome' })
try {
  const page = await browser.newPage()
  const errors = []
  page.on('pageerror', e => errors.push(e.message))
  await page.route(/^https?:/, route => { errors.push(route.request().url()); return route.abort() })
  await page.goto(pathToFileURL(output).href)
  await page.waitForFunction(() => [...document.querySelectorAll('input')].some(i => i.value.length > 30))
  await page.locator('#help').click()
  await page.locator('dialog[open]').waitFor({timeout: 3000})
  assert.deepEqual(errors, [])
  console.log('Standalone offline HTML opened in Chrome without HTTP requests.')
} finally {
  await browser.close()
}
