// Prosty service worker: aplikacja działa offline, dane zawsze najpierw z sieci (najświeższe).
const SHELL = 'shell-v4';
const FILES = ['./', 'index.html', 'style.css', 'app.js', 'report.js', 'vendor/klinecharts.min.js', 'manifest.webmanifest', 'icons/icon.svg'];
self.addEventListener('install', e => { e.waitUntil(caches.open(SHELL).then(c => c.addAll(FILES))); self.skipWaiting(); });
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== SHELL && k !== 'data').map(k => caches.delete(k)))));
  self.clients.claim();
});
self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin) return;
  // Najpierw sieć (świeże dane i kod), przy braku sieci – ostatnia zapisana wersja.
  e.respondWith(fetch(e.request).then(r => {
    const copy = r.clone();
    caches.open(url.pathname.includes('/data/') ? 'data' : SHELL).then(c => c.put(e.request, copy));
    return r;
  }).catch(() => caches.match(e.request)));
});
