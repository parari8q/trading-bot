// Panel z sygnałami na stronie XTB. Dane bierze tylko z pamięci dodatku (most.js).
// Zasady, których pilnuje tests/dodatek.mjs: nie czyta strony XTB, nie słucha klawiatury ani pól,
// nic nie wysyła do sieci, nie klika i nie wypełnia niczego na stronie. Zlecenie składa człowiek.
(() => {
  const STALE = 150e3;      // karta aplikacji w tle odzywa się co najmniej raz na minutę
  const OFF = 5e3;          // przy odświeżaniu widoku aplikacja na chwilę milknie – nie straszymy od razu
  const host = document.createElement('div');
  host.style.cssText = 'all:initial;position:fixed;top:72px;right:16px;z-index:2147483647';
  const root = host.attachShadow({ mode: 'closed' });
  const h = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

  root.append(h('style', '', `
    .p{width:264px;font:13px/1.4 system-ui,sans-serif;color:#e6edf3;background:#12181f;border:1px solid #2d3946;border-radius:10px;box-shadow:0 6px 24px #0008;overflow:hidden}
    .h{display:flex;align-items:center;gap:6px;padding:7px 8px 7px 11px;background:#1b242e;cursor:move;user-select:none;touch-action:none}
    .h b{flex:1}.h button{all:unset;cursor:pointer;padding:0 8px;font-size:16px;border-radius:6px}
    button:focus-visible{outline:2px solid #58a6ff}
    .b{padding:4px 11px 10px;max-height:60vh;overflow:auto}.min .b{display:none}
    .m{display:flex;justify-content:space-between;margin-top:8px}.mu{color:#9aa7b4;font-size:12px}
    .warn{color:#ffb454;font-size:12px;margin-top:4px}
    .s{margin-top:7px;padding:7px 9px;background:#19212a;border-left:4px solid #26a69a;border-radius:6px}.s.sell{border-color:#ef5350}.s.done{border-color:#ffb454}
    .d{font-weight:700}.c{display:flex;gap:5px;margin-top:6px}
    .c button{all:unset;cursor:pointer;flex:1;text-align:center;background:#263341;border-radius:6px;padding:4px 2px}.c button:hover{background:#32445a}
    .c span{display:block;font-size:11px;color:#9aa7b4}.c b{font-size:13px}
    .msg{padding:0 11px 8px;font-size:12px;color:#7ee2b8}.msg:empty{display:none}`));
  const box = h('div', 'p'), head = h('div', 'h'), body = h('div', 'b'), msg = h('div', 'msg');
  msg.setAttribute('role', 'status');
  const min = h('button', '', '–');
  min.type = 'button';
  head.append(h('b', '', 'Sygnały CFD'), min); box.append(head, body, msg); root.append(box);

  const hm = t => new Date(t).toLocaleTimeString('pl-PL', { hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Warsaw' });
  let data = {}, shown = '', msgT = null;

  async function copy(v) {
    let ok = false;
    try { await navigator.clipboard.writeText(v); ok = true; } catch {
      const a = h('textarea'); a.value = v; root.append(a); a.select();
      try { ok = document.execCommand('copy'); } catch { /* bez kopiowania */ }
      a.remove();
    }
    msg.textContent = ok ? `✓ Skopiowano ${v}` : `Nie udało się skopiować. Przepisz: ${v}`;
    clearTimeout(msgT); msgT = setTimeout(() => { msg.textContent = ''; }, 2500);
  }
  function signal(s, id) {
    const e = h('div', `s ${s.dir > 0 ? 'buy' : 'sell'}${s.done || s.closeNow ? ' done' : ''}`);
    const side = s.dir > 0 ? 'KUP' : 'SPRZEDAJ', pos = s.dir > 0 ? 'long' : 'short';
    e.append(h('div', 'd', s.done ? `⏹ ${id} ${pos}: zagranie zakończone` : s.closeNow ? `⏰ ${id} ${pos}: zamknij pozycję`
      : s.fresh ? `${s.dir > 0 ? '⬆' : '⬇'} ${side} ${id} po rynku` : `${s.dir > 0 ? '⬆' : '⬇'} ${id} ${pos} – pozycja trwa`));
    e.append(h('div', 'mu', `${s.name}${s.t ? ` · ${hm(s.t)}` : ''}${s.status ? ` · ${s.status}` : ''}`));
    if (s.done) { e.append(h('div', 'warn', `Powód: ${s.reason || 'wyjście'}. Sprawdź, czy pozycja w XTB jest zamknięta.`)); return e; }
    if (!s.fresh && !s.closeNow) e.append(h('div', 'mu', 'Wejście teraz byłoby po innej cenie.'));
    const c = h('div', 'c');
    for (const [label, v] of [['Wejście', s.entry], ['Stop', s.stop], ['Cel', s.target]]) {
      if (!v) continue;
      const b = h('button'); b.type = 'button'; b.setAttribute('aria-label', `Kopiuj: ${label} ${v}`);
      b.append(h('span', '', label), h('b', '', v)); b.addEventListener('click', () => copy(v)); c.append(b);
    }
    e.append(c);
    if (!s.stop) e.append(h('div', 'warn', 'Ta strategia gra bez stop lossa.'));
    return e;
  }
  function render() {
    const now = Date.now(), all = Object.values(data).filter(Boolean), best = new Map();
    // ten sam rynek w dwóch kartach: liczy się nowszy wpis
    for (const m of all) {
      const k = m.id + (m.demo ? ' demo' : ''), o = best.get(k);
      if (m.state !== 'off' && now - m.at < STALE && (!o || m.at > o.at)) best.set(k, m);
    }
    const ms = [...best.values()].sort((a, b) => (a.id < b.id ? -1 : 1));
    const view = ms.map(m => ({ ...m, at: 0, tickAt: 0, old: m.state === 'live' && !m.demo && (!m.tickAt || now - m.tickAt > 60e3) }));
    const last = all.filter(m => !m.demo && now - m.at < 12 * 36e5).sort((a, b) => b.at - a.at)[0];
    const why = view.length || !last ? '' : last.state !== 'off' ? 'sleep' : now - last.at < OFF ? 'join' : 'off';
    const key = JSON.stringify([view, why, why === 'sleep' ? hm(last.at) : '']);
    if (key === shown) return;
    shown = key; body.textContent = '';
    if (why === 'join') { body.append(h('div', 'mu', 'Łączę z aplikacją…')); return; }
    if (why === 'sleep') {
      body.append(h('div', 'warn', `Karta aplikacji milczy od ${hm(last.at)}.`), h('div', 'mu', 'Przeglądarka mogła ją uśpić. Kliknij kartę aplikacji, żeby się obudziła.'));
      return;
    }
    if (why === 'off') {
      body.append(h('div', 'warn', 'Asystent nie działa.'), h('div', 'mu', 'Sygnały idą tylko z widoku Asystenta albo „Na żywo”. Wróć tam i zostaw tę kartę otwartą.'));
      return;
    }
    if (!view.length) {
      body.append(h('div', 'warn', 'Brak połączenia z aplikacją.'), h('div', 'mu', 'Otwórz ją w drugiej karcie tej samej przeglądarki i włącz Asystenta.'));
      return;
    }
    for (const m of view) {
      const row = h('div', 'm'); row.append(h('b', '', m.id + (m.demo ? ' 🎬 tryb próbny' : '')), h('span', '', m.price || '')); body.append(row);
      if (m.demo) body.append(h('div', 'warn', 'To stara sesja, nie wpisuj tych zleceń.'));
      if (m.state !== 'live') { body.append(h('div', 'mu', m.openT ? `Czeka na sesję (${hm(m.openT)}).` : 'Czeka na pierwsze notowania.')); continue; }
      if (m.old) body.append(h('div', 'warn', 'Notowania stoją od ponad minuty. Sprawdź kartę aplikacji.'));
      if (m.signals.length) m.signals.forEach(s => body.append(signal(s, m.id)));
      else body.append(h('div', 'mu', 'Brak otwartych sygnałów.'));
    }
  }

  // położenie i zwinięcie panelu
  const ui = { x: null, y: null, min: false };
  const place = () => {
    box.classList.toggle('min', ui.min); min.textContent = ui.min ? '+' : '–'; min.setAttribute('aria-label', ui.min ? 'Rozwiń panel' : 'Zwiń panel');
    if (ui.x == null) return;
    host.style.right = 'auto';
    host.style.left = Math.max(0, Math.min(ui.x, innerWidth - 80)) + 'px'; host.style.top = Math.max(0, Math.min(ui.y, innerHeight - 40)) + 'px';
  };
  const save = () => { try { chrome.storage.local.set({ ui }); } catch { /* dodatek przeładowany */ } };
  min.addEventListener('click', () => { ui.min = !ui.min; place(); save(); });
  head.addEventListener('pointerdown', e => {
    if (e.target === min) return;
    const r = host.getBoundingClientRect(), dx = e.clientX - r.left, dy = e.clientY - r.top;
    head.setPointerCapture(e.pointerId);
    const move = v => { ui.x = v.clientX - dx; ui.y = v.clientY - dy; place(); };
    head.addEventListener('pointermove', move);
    head.addEventListener('lostpointercapture', () => { head.removeEventListener('pointermove', move); save(); }, { once: true });
  });
  window.addEventListener('resize', place);

  chrome.storage.onChanged.addListener((ch, area) => {
    if (area !== 'local') return;
    for (const [k, v] of Object.entries(ch)) if (k.startsWith('rynek:')) { if (v.newValue) data[k] = v.newValue; else delete data[k]; }
    render();
  });
  chrome.storage.local.get(null).then(all => {
    Object.assign(ui, all.ui || {});
    for (const k of Object.keys(all)) if (k.startsWith('rynek:') && !data[k]) data[k] = all[k];
    place(); render(); document.documentElement.append(host);
    // XTB potrafi przebudować całą stronę (np. po zalogowaniu) i wyrzucić panel – wtedy wraca na miejsce
    setInterval(() => { if (!host.isConnected && document.documentElement) document.documentElement.append(host); render(); }, 1000);
  });
})();
