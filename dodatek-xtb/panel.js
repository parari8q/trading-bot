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
    note(ok ? `✓ Skopiowano ${v}` : `Nie udało się skopiować. Przepisz: ${v}`);
  }
  function note(t) { msg.textContent = t; clearTimeout(msgT); msgT = setTimeout(() => { msg.textContent = ''; }, 3500); }
  const open = new Set();      // rozwinięte opisy nie zwijają się przy każdej nowej cenie
  const nr = v => (v == null || v === '' ? null : +String(v).replace(',', '.'));
  const pt = v => Math.abs(v).toLocaleString('pl-PL', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  // Za późno: cena uciekła o ponad ćwierć ryzyka w stronę zysku albo od sygnału minął kwadrans (tyle samo co w porównaniu w dzienniku)
  function late(s, price) {
    const e = nr(s.entry), risk = Math.abs(e - nr(s.line)), gone = price && s.line ? s.dir * (nr(price) - e) : 0;
    if (risk > 0 && gone > risk / 4) return `Za późno, odpuść: cena uciekła już o ${pt(gone)} pkt od wejścia.`;
    if (s.age > 15) return `Za późno, odpuść: od sygnału minęło ${s.age} min.`;
    return '';
  }

  // --- własna pozycja („Wszedłem”): zapisana w pamięci dodatku, a stamtąd w dzienniku aplikacji ---
  let mine = [], hold = 0;
  const posB = document.getElementById('poz'), form = document.getElementById('f');
  const same = (p, s, m) => p.market === m.id && !!p.demo === !!m.demo && p.sid === s.sid && p.dir === s.dir && Math.abs(p.sigT - s.t) <= 10 * 60e3;
  const put = p => chrome.storage.local.set({ [`poz:${p.id}`]: p });
  const wpis = (p, op, x) => (p.demo ? null : chrome.storage.local.set({ [`wpis:${p.id}:${op}`]: { id: p.id, op, at: Date.now(), t: Date.now(), ...x } }));
  function ask(title, fields, save, label) {
    form.textContent = ''; form.hidden = false;
    form.append(h('div', 'd', title));
    const ins = fields.map(([name, v, need]) => {
      const l = h('label', '', name), i = h('input'); i.inputMode = 'decimal'; i.value = v || ''; i.required = need; l.append(i); form.append(l); return i;
    });
    const err = h('div', 'warn'), b = h('button', 'a', label), c = h('button', 'a l', 'Anuluj'); c.type = 'button';
    c.addEventListener('click', () => { form.hidden = true; });
    form.append(err, b, c);
    form.onsubmit = e => {
      e.preventDefault();
      const v = ins.map(i => (i.value.trim() === '' ? null : nr(i.value.replace(/\s/g, ''))));
      const bad = v.some((x, i) => (x == null ? fields[i][2] : !(x > 0))) ? 'Wpisz poprawną cenę.' : save(v);
      if (bad) err.textContent = bad; else form.hidden = true;
    };
    ins[0].focus(); form.scrollIntoView({ block: 'nearest' });
  }
  function askIn(s, m) {
    const now = data[m.key] && data[m.key].price;      // cena z chwili kliknięcia
    ask(`${m.id} ${s.dir > 0 ? 'kupno' : 'sprzedaż'}: ceny z XTB`, [['Cena wejścia', now || s.entry, true], ['Stop', s.stop || s.line, true], ['Cel (może być pusty)', s.target, false]], ([entry, stop, target]) => {
      if (s.dir * (entry - stop) <= 0) return s.dir > 0 ? 'Przy kupnie stop musi być poniżej wejścia.' : 'Przy sprzedaży stop musi być powyżej wejścia.';
      if (target != null && s.dir * (target - entry) <= 0) return s.dir > 0 ? 'Przy kupnie cel musi być powyżej wejścia.' : 'Przy sprzedaży cel musi być poniżej wejścia.';
      const p = { id: `x${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`, market: m.id, demo: !!m.demo, sid: s.sid, name: s.name, dir: s.dir, sigT: s.t, entry, stop, target, t: Date.now(), closeT: m.closeT, until: s.until || m.closeT, typ: s.hold, rang: {} };
      hold = 0; put(p); wpis(p, 'in', { market: p.market, sid: p.sid, sigT: p.sigT, dir: p.dir, entry, stop, target });
      return '';
    }, 'Zapisz wejście');
  }
  const drop = p => { hold = 0; return chrome.storage.local.remove(`poz:${p.id}`); };
  const askOut = (p, price) => ask(`${p.market}: cena wyjścia z XTB`, [['Cena wyjścia', price, true]], ([exit]) => {
    wpis(p, 'out', { exit }); drop(p);
    const r = p.dir * (exit - p.entry);
    note(`Zapisane: ${r >= 0 ? '+' : '−'}${pt(r)} pkt${p.demo ? ' (próba, bez dziennika)' : ', wpis trafi do dziennika w aplikacji'}`);
    return '';
  }, 'Zapisz wyjście');
  // Co się dzieje z pozycją. Zdarzenie dzwoni raz, a „zamknij teraz” co minutę (do 10 razy), aż do kliknięcia „Wyszedłem”.
  // Raz zauważone wyjście zostaje na karcie, także gdy sygnał zniknie z listy albo panel był w tym czasie zamknięty.
  const mins = n => (n < 60 ? `${Math.max(0, n)} min` : `${Math.floor(n / 60)} godz.${n % 60 ? ` ${n % 60} min` : ''}`);
  function guard(ms) {
    let ring = false;
    const now = Date.now(), rows = mine.map(p => {
      const m = ms.find(x => x.id === p.market && !!x.demo === !!p.demo && x.state === 'live');
      const old = !m || (!m.demo && (!m.tickAt || now - m.tickAt > 60e3)), px = m && !old ? nr(m.price) : null, w = [], z = p.rang;
      const s = m && m.signals.find(x => same(p, x, m)), was = JSON.stringify(z);
      if (s && (s.done || s.closeNow) && !z.wyj) z.wyj = s.done ? `Strategia wyszła${s.out ? ` o ${hm(s.out)}` : ''}: ${s.reason || 'wyjście'}.` : 'Strategia kończy zagranie.';
      // „until”: o tej godzinie strategia zamyka się najpóźniej; w trybie próbnym liczymy czasem starej sesji
      const left = p.demo ? (m ? m.left - (p.closeT - p.until) / 60e3 : null) : Math.ceil((p.until - now) / 60e3);
      if (left != null && left <= 0 && !z.wyj) z.wyj = 'Minął czas strategii.';
      if (px != null && p.dir * (px - p.stop) <= 0) z.stop = 1;
      if (px != null && p.target != null && p.dir * (px - p.target) >= 0) z.cel = 1;
      if (left != null && left > 0 && left <= 15) z.blisko = 1;
      if (z.wyj && (z.razy || 0) < 10 && now - (z.at || 0) >= 60e3) { z.at = now; z.razy = (z.razy || 0) + 1; }
      if (JSON.stringify(z) !== was) { ring = true; put(p); }
      if (z.stop) w.push('Cena doszła do stopa. Sprawdź, czy XTB zamknęło pozycję.');
      if (z.cel) w.push('Cena doszła do celu. Sprawdź, czy XTB zamknęło pozycję.');
      if (!z.wyj && left != null && left <= 15) w.push(`Zostało ${left} min. Potem strategia zamyka pozycję.`);
      if (!z.wyj && m && !old && !s) w.push('Strategia nie pokazuje już tego sygnału. Sprawdź go w aplikacji.');
      return { p, px, w, out: z.wyj || '', held: Math.floor((now - p.t) / 60e3) };
    });
    if (ring) chime(false);
    return rows;
  }
  let posShown = '';
  function drawPos(rows) {
    const k = JSON.stringify(rows); if (k === posShown) return; posShown = k;
    posB.textContent = '';
    for (const { p, px, w, out, held } of rows) {
      const e = h('div', `p${out ? ' now' : w.length ? ' hot' : ''}`), risk = Math.abs(p.entry - p.stop);
      if (out) e.append(h('div', 'zam', '⏹ ZAMKNIJ TERAZ'), h('div', '', out));
      e.append(h('div', 'd', `📌 Twoja pozycja: ${p.market} ${p.dir > 0 ? 'long' : 'short'}${p.demo ? ' 🎬 próba' : ''}`), h('div', 'mu', `${p.name} · wejście ${p.entry} o ${hm(p.t)}`));
      e.append(h('div', 'mu', `Trwa ${mins(held)}${p.typ ? `, ta strategia zwykle trzyma ok. ${mins(p.typ)}` : ''}. Najpóźniej do ${hm(p.until)}.`));
      if (px == null) e.append(h('div', 'warn', 'Brak świeżej ceny. Sprawdź pozycję w XTB.'));
      else {
        const r = p.dir * (px - p.entry);
        e.append(h('div', r >= 0 ? 'up' : 'dn', `Teraz ${r >= 0 ? '+' : '−'}${pt(r)} pkt (${r >= 0 ? '+' : '−'}${(Math.abs(r) / risk).toFixed(1).replace('.', ',')} R)`));
        const ds = p.dir * (px - p.stop), dt = p.target != null ? p.dir * (p.target - px) : null;
        e.append(h('div', '', `${ds > 0 ? `Do stopa ${pt(ds)} pkt` : 'Stop osiągnięty'}${dt == null ? '' : dt > 0 ? ` · do celu ${pt(dt)} pkt` : ' · cel osiągnięty'}`));
      }
      w.forEach(x => e.append(h('div', 'warn', x)));
      const b = h('button', 'a', '✓ Wyszedłem'), d = h('button', 'a l', 'Pomyłka, usuń'); b.type = d.type = 'button';
      b.addEventListener('click', () => askOut(p, px == null ? '' : String(px)));
      d.addEventListener('click', () => { if (!d.dataset.ok) { d.dataset.ok = 1; d.textContent = 'Na pewno usunąć?'; return; } wpis(p, 'del', {}); drop(p); });
      e.append(b, d); posB.append(e);
    }
  }
  function soonRow(s, m) {
    const gap = s.dir * (nr(s.level) - nr(m.price)), side = s.dir > 0 ? 'kupno' : 'sprzedaż';
    const e = h('div', 'z');
    e.append(h('div', '', `${s.dir > 0 ? '⬆' : '⬇'} ${gap > 0 ? `Do sygnału (${side}) brakuje ${pt(gap)} pkt` : `Cena jest już za linią (${side})`}`));
    e.append(h('div', 'mu', `${s.name}: ${s.touch ? `gdy cena dotknie ${s.level}` : `jeśli o ${hm(s.at)} cena będzie ${s.dir > 0 ? 'powyżej' : 'poniżej'} ${s.level}`}${s.grade === 'fail' ? ' · ✗ nie przeszła testu' : ''}`));
    return e;
  }
  document.addEventListener('pointerdown', e => { if (e.target.closest('button, summary')) hold = Date.now() + 1000; }, true);     // nie podmieniamy przycisku w trakcie kliknięcia
  function signal(s, m) {
    const id = m.id;
    const e = h('div', `s ${s.dir > 0 ? 'buy' : 'sell'}${s.done || s.closeNow ? ' done' : ''}`);
    const side = s.dir > 0 ? 'KUP' : 'SPRZEDAJ', pos = s.dir > 0 ? 'long' : 'short';
    const del = h('button', 'x', '✕ Usuń'); del.type = 'button'; del.setAttribute('aria-label', `Usuń z listy: ${s.name}`);
    del.addEventListener('click', () => { setGone([...gone, { id, demo: !!m.demo, name: s.name, dir: s.dir, t: s.t, at: Date.now() }]); note('Usunięte z listy. Zlecenia w XTB to nie zmienia.'); });
    e.append(del);
    e.append(h('div', 'd', s.done ? `⏹ ${id} ${pos}: zagranie zakończone` : s.closeNow ? `⏰ ${id} ${pos}: zamknij pozycję`
      : s.fresh ? `${s.dir > 0 ? '⬆' : '⬇'} ${side} ${id} po rynku` : `${s.dir > 0 ? '⬆' : '⬇'} ${id} ${pos} – pozycja trwa`));
    e.append(h('div', 'mu', `${s.name}${s.t ? ` · ${hm(s.t)}` : ''}`));
    if (s.status) e.append(h('span', `g ${s.grade}`, s.status));
    if (s.done) { e.append(h('div', 'warn', `Powód: ${s.reason || 'wyjście'}. Sprawdź, czy pozycja w XTB jest zamknięta.`)); return e; }
    if (s.grade === 'fail') e.append(h('div', 'warn', 'Ta strategia nie przeszła testów. Lepiej odpuść.'));
    if (s.why) { const d = h('details', 'mu'); d.open = open.has(s.sid); d.append(h('summary', '', 'Skąd ta ocena'), h('div', '', s.why)); d.addEventListener('toggle', () => { if (d.open) open.add(s.sid); else open.delete(s.sid); }); e.append(d); }
    if (!s.closeNow && s.hold) e.append(h('div', 'mu', `Zwykle trwa ok. ${mins(s.hold)}, najpóźniej do ${hm(s.until || m.closeT)}.`));
    const lt = s.closeNow ? '' : late(s, m.price);
    if (lt) e.append(h('div', 'warn', lt));
    const c = h('div', 'c');
    for (const [label, v] of [['Wejście', s.entry], ['Stop', s.stop], ['Cel', s.target]]) {
      if (!v) continue;
      const b = h('button'); b.type = 'button'; b.setAttribute('aria-label', `Kopiuj: ${label} ${v}`);
      b.append(h('span', '', label), h('b', '', v)); b.addEventListener('click', () => copy(v)); c.append(b);
    }
    e.append(c);
    if (!s.stop) e.append(h('div', 'warn', 'Ta strategia gra bez stop lossa.'));
    if (!s.closeNow && s.sid && s.line && !mine.some(p => same(p, s, m))) {
      const b = h('button', 'a', '✓ Wszedłem'); b.type = 'button'; b.addEventListener('click', () => askIn(s, m)); e.append(b);
    }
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
  // „Usuń z listy”: sygnał znika z panelu i milczy, aż do przywrócenia. Własnej pozycji to nie dotyczy, tej panel pilnuje dalej.
  let gone = [];
  const isGone = (s, m) => gone.some(x => x.id === m.id && x.demo === !!m.demo && x.name === s.name && x.dir === s.dir && Math.abs(x.t - s.t) <= SAME);
  const setGone = l => { hold = 0; chrome.storage.local.set({ ukryte: l.filter(x => Date.now() - x.at < 24 * 36e5).slice(-100) }); };
  const recent = m => (m.signals || []).filter(s => !s.done || !(s.gone > 30));
  const vis = m => recent(m).filter(s => !isGone(s, m));      // starsze wyjścia służą tylko pilnowaniu własnej pozycji
  // Nowy sygnał albo koniec pozycji = jeden dźwięk. To, co było już przy otwarciu panelu, pomijamy.
  function hear(ms) {
    const first = !heard, now = Date.now(); let play = null;
    heard = heard || [];
    if (!ms.some(m => m.demo)) {      // tryb próbny można puścić drugi raz
      heard = heard.filter(x => !x.demo);
      if (gone.some(x => x.demo)) setGone(gone.filter(x => !x.demo));
    }
    for (const m of ms) for (const s of vis(m)) {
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
    const now = Date.now(), all = Object.entries(data).filter(x => x[1]).map(([key, m]) => ({ ...m, key })), best = new Map();
    // ten sam rynek w dwóch kartach: liczy się nowszy wpis
    for (const m of all) {
      const k = m.id + (m.demo ? ' demo' : ''), o = best.get(k);
      if (m.state !== 'off' && now - m.at < STALE && (!o || m.at > o.at)) best.set(k, m);
    }
    const ms = [...best.values()].sort((a, b) => (a.id < b.id ? -1 : 1));
    if (loaded) { hear(ms); if (now > hold) drawPos(guard(ms)); }
    sndLabel();
    const view = ms.map(m => ({ ...m, at: 0, tickAt: 0, old: m.state === 'live' && !m.demo && (!m.tickAt || now - m.tickAt > 60e3) }));
    const last = all.filter(m => !m.demo && now - m.at < 12 * 36e5).sort((a, b) => b.at - a.at)[0];
    const why = view.length || !last ? '' : last.state !== 'off' ? 'sleep' : now - last.at < OFF ? 'join' : 'off';
    const key = JSON.stringify([view, why, why === 'sleep' ? hm(last.at) : '']);
    if (key === shown || now < hold) return;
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
      const cut = recent(m).length - vis(m).length;
      if (vis(m).length) vis(m).forEach(s => body.append(signal(s, m)));
      else body.append(h('div', 'mu', cut ? 'Brak innych sygnałów.' : 'Brak otwartych sygnałów.'));
      if (cut) {
        const b = h('button', 'a l', `Usunięte z listy: ${cut}. Przywróć`); b.type = 'button';
        b.addEventListener('click', () => setGone(gone.filter(x => x.id !== m.id || x.demo !== !!m.demo))); body.append(b);
      }
      if (m.soon && m.soon.length && !m.old) { body.append(h('div', 'mu', 'Może być za chwilę:')); m.soon.forEach(s => body.append(soonRow(s, m))); }
    }
  }

  chrome.storage.onChanged.addListener((ch, area) => {
    if (area !== 'local') return;
    for (const [k, v] of Object.entries(ch)) {
      if (k.startsWith('rynek:')) { if (v.newValue) data[k] = v.newValue; else delete data[k]; }
      if (k === 'ukryte') { gone = v.newValue || []; shown = ''; }
      if (k.startsWith('poz:')) { mine = mine.filter(p => `poz:${p.id}` !== k); if (v.newValue) mine.push(v.newValue); mine.sort((a, b) => a.t - b.t); shown = ''; }
    }
    render();
  });
  chrome.storage.local.get(null).then(all => {
    for (const k of Object.keys(all)) if (k.startsWith('rynek:') && !data[k]) data[k] = all[k];
    mine = Object.keys(all).filter(k => k.startsWith('poz:')).map(k => all[k]).sort((a, b) => a.t - b.t);
    gone = all.ukryte || [];
    sound = all.dzwiek !== false; loaded = true;
    unlock();
    render(); setInterval(render, 1000);
  });
})();
