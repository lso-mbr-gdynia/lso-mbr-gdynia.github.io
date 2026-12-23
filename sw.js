// Praca bez internetu (ostatnio widziana wersja) i powiadomienia. Przy nowej wersji plików podbij numer V.
const V = 'lso-nowa-10', PRE = 'lso-nowa-';
const SHELL = ['./', 'styl.css?v=10', 'ustawienia.js', 'dane.js?v=10', 'app.js?v=10', 'manifest.webmanifest', 'icon-192.png', 'logo.png',
  'inter.woff2', 'inter-pl.woff2', 'gelasio.woff2', 'gelasio-pl.woff2', 'gelasio-i.woff2', 'gelasio-i-pl.woff2',
  'r-aspirant.webp', 'r-ministrant.webp', 'r-lektor.webp', 'r-ceremoniarz.webp', 'r-ksiadz.webp'];
const WAIT = 4000; // przy słabym zasięgu po 4 s pokazujemy zapisaną wersję, a nowa pobiera się w tle
self.addEventListener('install', e => e.waitUntil(caches.open(V).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())));
self.addEventListener('activate', e => e.waitUntil(caches.keys()
  .then(k => Promise.all(k.filter(x => x !== V && (x.startsWith(PRE) || (x.startsWith('lso-v') && !self.registration.scope.endsWith('/nowa/')))).map(x => caches.delete(x))))
  .then(() => self.clients.claim())));
self.addEventListener('fetch', e => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== 'GET' || u.origin !== location.origin || /\.mp4$/.test(u.pathname) || r.headers.has('range')) return;
  // zdjęcia i czcionki nie zmieniają się: najpierw z pamięci
  if (/\.(png|jpg|webp|woff2|webmanifest)$/.test(u.pathname)) {
    e.respondWith(caches.match(r).then(m => m || fetch(r).then(x => { if (x.ok) { const c = x.clone(); caches.open(V).then(h => h.put(r, c)); } return x; })));
    return;
  }
  const home = new URL('./', self.registration.scope).href;
  const key = u.origin + u.pathname === home || u.href.split(/[?#]/)[0] === home + 'index.html' ? home : r;
  const net = fetch(r).then(async x => { if (x.ok) { const c = x.clone(); await (await caches.open(V)).put(key, c); } return x; });
  e.waitUntil(net.catch(() => {}));
  e.respondWith((async () => {
    const old = await caches.match(key);
    if (!old) return net;
    return Promise.race([net.catch(() => old), new Promise(ok => setTimeout(() => ok(old), WAIT))]);
  })());
});
self.addEventListener('push', e => {
  let d = {}; try { d = e.data.json(); } catch (_) { d = { body: e.data ? e.data.text() : '' }; }
  e.waitUntil(Promise.all([
    self.registration.showNotification(d.title || 'LSO MBR Gdynia', { body: d.body || '', icon: 'icon-192.png', badge: 'icon-192.png', data: { url: d.url || './' } }),
    // liczba na ikonie: o jeden więcej, dokładną ustawi aplikacja po otwarciu
    (async () => { try { const c = await caches.open('lso-licznik'), r = await c.match('n'), n = (r ? parseInt(await r.text(), 10) || 0 : 0) + 1; await c.put('n', new Response(String(n))); if (navigator.setAppBadge) await navigator.setAppBadge(n); } catch (_) {} })()
  ]));
});
self.addEventListener('notificationclick', e => {
  e.notification.close();
  const url = new URL((e.notification.data && e.notification.data.url) || './', self.registration.scope).href;
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(cs => {
    for (const c of cs) if (c.url.startsWith(self.registration.scope) && 'focus' in c) { if (c.navigate) c.navigate(url); return c.focus(); }
    return self.clients.openWindow(url);
  }));
});
