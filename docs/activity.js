(() => {
  if (location.hostname !== 'rootbit.org' || navigator.globalPrivacyControl || navigator.doNotTrack === '1') return;
  const send = event => {
    fetch('https://rootbit-adoption.gamesol-shared-limiter-local.workers.dev/event', {
      method: 'POST', credentials: 'omit', referrerPolicy: 'no-referrer',
      keepalive: true, body: event
    }).catch(() => {});
  };
  const guide = location.pathname === '/docs/';
  if (guide) send('docs_view');
  document.addEventListener('click', e => {
    if (!e.isTrusted) return;
    const link = e.target.closest('a[href]');
    if (!link) return;
    if (link.hostname === 'github.com') send('github_click');
    if (guide && link.origin === location.origin && link.pathname === '/playground/') send('docs_play');
  });
  document.addEventListener('rootbit:action', e => {
    if (['compile_ok','compile_error','install_copy','elf_download'].includes(e.detail)) send(e.detail);
  });
  const menu = document.getElementById('example');
  if (location.pathname === '/playground/' && menu) menu.addEventListener('change', e => {
    const name = ['quote','finance','portfolio','fees','orders','claim','quotes'][menu.selectedIndex];
    if (e.isTrusted && name) send(name);
  });
})();
