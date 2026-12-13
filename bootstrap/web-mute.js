(() => {
  const switches = [...document.querySelectorAll('input[data-system-mute]')];
  let revision = 0, pending = false;
  function paint(value) {
    for (const control of switches) {
      control.checked = value;
      control.disabled = pending;
    }
  }
  async function refresh() {
    if (pending || document.hidden || !switches.some(control => control.getClientRects().length)) return;
    const seq = ++revision;
    try {
      const response = await fetch('/api/mute', {cache:'no-store'});
      if (!response.ok) throw Error();
      const state = await response.json();
      if (seq === revision) paint(state.muted);
    } catch {
      if (seq === revision) for (const control of switches) control.disabled = true;
    }
  }
  for (const control of switches) control.onchange = async () => {
    const value = control.checked;
    ++revision; pending = true; paint(value);
    try {
      const response = await fetch('/api/controls', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({action:'mute',value})
      });
      if (!response.ok) throw Error();
    } catch {
      paint(!value);
    } finally {
      pending = false;
      await refresh();
    }
  };
  document.addEventListener('visibilitychange', refresh);
  window.addEventListener('pepisos:tab', refresh);
  refresh();
  setInterval(refresh, 2000);
})();
