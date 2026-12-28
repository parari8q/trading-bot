// Boczny panel przeglądarki z sygnałami. Dane bierze tylko z pamięci dodatku (most.js).
// Dodatek nie działa na stronie XTB i nie ma do niej dostępu (pilnuje tego tests/dodatek.mjs). Zlecenie składa człowiek.
// Do wersji 1.0.1 panel był nakładką na stronie XTB, ale strona go usuwała (28.12.2026).
(() => {
  const STALE = 150e3;      // karta aplikacji w tle odzywa się co najmniej raz na minutę
  const OFF = 5e3;          // przy odświeżaniu widoku aplikacja na chwilę milknie – nie straszymy od razu
  const h = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const body = document.getElementById('b'), msg = document.getElementById('msg');

  const hm = t => new Date(t).toLocaleTimeString('pl-PL', { hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Warsaw' });
  let data = {}, shown = '', msgT = null;

  async function copy(v) {
    let ok = false;
    try { await navigator.clipboard.writeText(v); ok = true; } catch {
      const a = h('textarea'); a.value = v; document.body.append(a); a.select();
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
  const openApp = () => { const p = h('p'), a = h('a', '', 'Otwórz Asystenta'); a.href = 'https://parari8q.github.io/trading-bot/#/asystent/US100'; a.target = '_blank'; a.rel = 'noopener'; p.append(a); return p; };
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
      body.append(h('div', 'warn', 'Asystent nie działa.'), h('div', 'mu', 'Sygnały idą tylko z widoku Asystenta albo „Na żywo”. Wróć tam i zostaw tę kartę otwartą.'), openApp());
      return;
    }
    if (!view.length) {
      body.append(h('div', 'warn', 'Brak połączenia z aplikacją.'), h('div', 'mu', 'Otwórz ją w karcie tej samej przeglądarki i włącz Asystenta.'), openApp());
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

  chrome.storage.onChanged.addListener((ch, area) => {
    if (area !== 'local') return;
    for (const [k, v] of Object.entries(ch)) if (k.startsWith('rynek:')) { if (v.newValue) data[k] = v.newValue; else delete data[k]; }
    render();
  });
  chrome.storage.local.get(null).then(all => {
    for (const k of Object.keys(all)) if (k.startsWith('rynek:') && !data[k]) data[k] = all[k];
    render(); setInterval(render, 1000);
  });
})();
