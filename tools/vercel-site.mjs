// Publish only the static site. Leave GitHub Pages and local builds untouched.
import { cp, readFile, writeFile, readdir } from 'node:fs/promises'
import { join } from 'node:path'

const out = 'vercel-site'
await cp('docs', out, { recursive: true })
const tags = `<script>
window.va = window.va || function () { (window.vaq = window.vaq || []).push(arguments) }
window.si = window.si || function () { (window.siq = window.siq || []).push(arguments) }
</script>
<script defer src="/_vercel/insights/script.js"></script>
<script defer src="/_vercel/speed-insights/script.js"></script>`
for (const path of await readdir(out, { recursive: true })) {
  if (path !== 'index.html' && !path.endsWith('/index.html') && !path.endsWith('\\index.html')) continue
  const file = join(out, path)
  const html = await readFile(file, 'utf8')
  if (!html.includes('</head>')) throw Error('Missing head in ' + path)
  await writeFile(file, html.replace('</head>', tags + '\n</head>'))
  console.log('Enabled Web Analytics and Speed Insights scripts on', path)
}
