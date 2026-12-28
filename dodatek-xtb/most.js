// Działa tylko na stronie aplikacji. Odbiera od niej sygnały (app.js: xpSend) i odkłada je w pamięci dodatku.
// Przepuszcza wyłącznie znane pola w znanym kształcie; reszta jest odrzucana.
(() => {
  const PRICE = /^\d{1,7}([.,]\d)?$/, ID = /^[A-Z0-9]{2,8}$/;
  const mine = new Set(), tab = Math.random().toString(36).slice(2, 8);      // każda karta aplikacji ma własne wpisy
  const txt = (v, n) => (typeof v === 'string' ? v.slice(0, n) : '');
  const price = v => (typeof v === 'string' && PRICE.test(v) ? v : null);
  const time = v => (Number.isFinite(v) ? v : null);
  function clean(d) {
    return {
      at: Date.now(), id: d.id, demo: d.demo === true, state: ['live', 'off'].includes(d.state) ? d.state : 'wait',
      price: price(d.price), tickAt: time(d.tickAt), openT: time(d.openT),
      signals: (Array.isArray(d.signals) ? d.signals : []).slice(0, 12).filter(s => s && price(s.entry)).map(s => ({
        name: txt(s.name, 60), status: txt(s.status, 40), dir: s.dir === 1 ? 1 : -1, t: time(s.t),
        entry: price(s.entry), stop: price(s.stop), target: price(s.target),
        fresh: s.fresh === true, closeNow: s.closeNow === true, done: s.done === true, reason: txt(s.reason, 40),
      })),
    };
  }
  // po przeładowaniu dodatku stara kopia skryptu traci dostęp do pamięci – wtedy po prostu milknie
  const quiet = f => { try { const p = f(); if (p && p.catch) p.catch(() => {}); } catch { /* dodatek przeładowany */ } };
  window.addEventListener('message', e => {
    const d = e.data;
    if (e.source !== window || e.origin !== location.origin || !d || d.type !== 'xtb-panel' || !ID.test(d.id)) return;
    const key = `rynek:${d.demo === true ? 'demo' : d.id}:${tab}`;
    mine.add(key);
    quiet(() => chrome.storage.local.set({ [key]: clean(d) }));
  });
  // resztki po kartach, które zniknęły bez pożegnania (awaria, zamknięta przeglądarka)
  quiet(() => chrome.storage.local.get(null).then(all => chrome.storage.local.remove(
    Object.keys(all).filter(k => k.startsWith('rynek:') && !(Date.now() - all[k].at < 12 * 36e5)))));
  window.addEventListener('pagehide', () => { if (mine.size) quiet(() => chrome.storage.local.remove([...mine])); });
})();
