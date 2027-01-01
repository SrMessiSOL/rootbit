(() => {
  'use strict'
  const byId = id => document.getElementById(id)
  const cover = byId('cover')
  byId('expand').onclick = () => cover.showModal()
  byId('close-cover').onclick = () => cover.close()
  cover.addEventListener('click', e => { if (e.target === cover) cover.close() })
  cover.addEventListener('close', () => byId('expand').focus({preventScroll:true}))
  // Escape closes the native dialog without a custom key handler.
  const nav = [...document.querySelectorAll('nav .links a')]
  function highlight() {
    const current = nav.find(a => a.hash === location.hash) || nav[0]
    for (const link of nav) {
      if (link === current) link.setAttribute('aria-current','location')
      else link.removeAttribute('aria-current')
    }
  }
  addEventListener('hashchange',highlight)
  highlight()
})()
