// Boczny panel przeglądarki z sygnałami. Dane bierze tylko z pamięci dodatku (most.js).
// Dodatek nie działa na stronie XTB i nie ma do niej dostępu (pilnuje tego tests/dodatek.mjs). Zlecenie składa człowiek.
// Do wersji 1.0.1 panel był nakładką na stronie XTB, ale strona go usuwała (28.12.2026).
(() => {
  const STALE = 150e3;      // karta aplikacji w tle odzywa się co najmniej raz na minutę
  const OFF = 5e3;          // przy odświeżaniu widoku aplikacja na chwilę milknie – nie straszymy od razu
  const h = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const body = document.getElementById('b'), msg = document.getElementById('msg');

  const hm = t => new Date(t).toLocaleTimeString('pl-PL', { hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Warsaw' });
  let data = {}, loaded = false, shown = '', msgT = null;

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
  // --- dźwięk: gra panel, bo jest otwarty obok XTB, a karta aplikacji bywa w tle albo zablokowana ---
  // Chromium pozwala dodatkom grać bez kliknięcia. Gdyby jakaś przeglądarka blokowała, pasek prosi o kliknięcie.
  const LOUD = 20 * 60e3, SAME = 10 * 60e3, sndB = document.getElementById('snd');
  let ac = null, sound = true, heard = null;
  const ready = () => !!ac && ac.state === 'running';
  function sndLabel() {
    const t = !sound ? '🔇 Dźwięk wyłączony. Kliknij, żeby włączyć' : ready() ? '🔊 Dźwięk włączony. Kliknij, żeby wyłączyć' : '🔇 Kliknij tutaj, żeby włączyć dźwięk sygnałów';
    if (sndB.textContent !== t) sndB.textContent = t;
    sndB.classList.toggle('need', sound && !ready());
  }
  async function unlock() {
    try { ac = ac || new AudioContext(); if (ac.state !== 'running') await ac.resume(); } catch { /* brak dźwięku w przeglądarce */ }
    sndLabel();
  }
  function chime(up) {
    if (!sound || !ac) return;
    if (!ready()) { ac.resume().catch(() => {}); return; }
    [0, 0.22, 0.6, 0.82].forEach((d, i) => {
      const o = ac.createOscillator(), g = ac.createGain(), t = ac.currentTime + d;
      o.connect(g); g.connect(ac.destination);
      o.frequency.value = up ? (i % 2 ? 1175 : 880) : (i % 2 ? 440 : 660);
      g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.4, t + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, t + 0.2);
      o.start(t); o.stop(t + 0.22);
    });
  }
  sndB.addEventListener('click', async e => {
    e.stopPropagation();
    if (sound && !sndB.classList.contains('need')) sound = false;    // decyduje to, co widać na przycisku
    else { sound = true; await unlock(); chime(true); }
    chrome.storage.local.set({ dzwiek: sound }); sndLabel();
  });
  document.addEventListener('click', () => { if (sound && !ready()) unlock(); });
  // Nowy sygnał albo koniec pozycji = jeden dźwięk. To, co było już przy otwarciu panelu, pomijamy.
  function hear(ms) {
    const first = !heard, now = Date.now(); let play = null;
    heard = heard || [];
    if (!ms.some(m => m.demo)) heard = heard.filter(x => !x.demo);      // tryb próbny można puścić drugi raz
    for (const m of ms) for (const s of m.signals || []) {
      const st = s.done || s.closeNow ? 2 : 1;
      const x = heard.find(y => y.id === m.id && y.demo === m.demo && y.name === s.name && y.dir === s.dir && Math.abs(y.t - s.t) <= SAME);
      if (!x) {
        heard.push({ id: m.id, demo: m.demo, name: s.name, dir: s.dir, t: s.t, st });
        if (!first && st === 1 && (m.demo || now - s.t < LOUD)) play = s.dir > 0 ? 'up' : 'down';
      } else if (st > x.st) { x.st = st; play = play || 'down'; }
    }
    if (heard.length > 200) heard = heard.slice(-100);
    if (play && !first) chime(play === 'up');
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
    if (loaded) hear(ms);
    sndLabel();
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
    sound = all.dzwiek !== false; loaded = true;
    unlock();
    render(); setInterval(render, 1000);
  });
})();
