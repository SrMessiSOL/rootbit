// This clock only displays the public schedule. The wallet checks the sale on Solana.
(() => {
  const clock = document.querySelector('[data-mint-clock]')
  if (!clock) return
  const opens = Date.parse(clock.querySelector('time').dateTime)
  if (!Number.isFinite(opens)) return
  const compact = clock.dataset.mintClock === 'compact'
  const timer = clock.querySelector('[role="timer"]')
  const fields = timer.querySelectorAll('b')
  let timeout

  function tick() {
    clearTimeout(timeout)
    const ms = opens - Date.now()
    if (ms <= 0) {
      if (compact) {
        timer.hidden = true
        clock.querySelector('small').textContent = '1,024 NFTs · View mint details'
      } else {
        clock.hidden = true
      }
      document.removeEventListener('visibilitychange', tick)
      window.removeEventListener('pageshow', tick)
      return
    }
    const s = Math.ceil(ms / 1000)
    const values = [Math.floor(s / 86400), Math.floor(s / 3600) % 24,
      Math.floor(s / 60) % 60, s % 60].map(n => String(n).padStart(2, '0'))
    if (compact) {
      const [d, h, m, sec] = values
      timer.textContent = d + 'd ' + h + 'h ' + m + 'm ' + sec + 's'
    } else {
      fields.forEach((field, i) => {
        if (field.textContent !== values[i]) field.textContent = values[i]
      })
    }
    timer.hidden = false
    if (!document.hidden) timeout = setTimeout(tick, ms % 1000 || 1000)
  }

  document.addEventListener('visibilitychange', tick)
  window.addEventListener('pageshow', tick)
  tick()
})()
