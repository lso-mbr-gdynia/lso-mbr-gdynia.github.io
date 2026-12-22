// Service worker: działanie offline (ostatnio widziana wersja) i powiadomienia push.
const V = 'lso-v2', SHELL = ['./', 'manifest.webmanifest', 'icon-192.png', 'icon-512.png'];
const WAIT = 4000; // przy słabym zasięgu po 4 s pokazujemy zapisaną wersję, a nowa pobiera się w tle
self.addEventListener('install', e => { e.waitUntil(caches.open(V).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())); });
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(k => Promise.all(k.filter(x => x !== V).map(x => caches.delete(x)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const r = e.request, u = new URL(r.url);
  // Muzyki i zapytań z zakresem nie ruszamy (przeglądarka obsłuży je sama); cudze serwery też nie.
  if (r.method !== 'GET' || u.origin !== location.origin || /\.mp4$/.test(u.pathname) || r.headers.has('range')) return;
  if (/\.(png|webmanifest)$/.test(u.pathname)) {
    e.respondWith(caches.match(r).then(m => m || fetch(r).then(x => { if (x.ok) { const c = x.clone(); caches.open(V).then(ch => ch.put(r, c)); } return x; })));
    return;
  }
  // Strona główna ma jeden wpis w pamięci, niezależnie od dopisków w adresie (?tab=…, ?chat=1).
  const home = new URL('./', self.registration.scope).href;
  const key = u.origin + u.pathname === home || u.pathname.endsWith('/index.html') ? home : r;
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
  e.waitUntil(self.registration.showNotification(d.title || 'LSO MBR Gdynia', { body: d.body || '', icon: 'icon-192.png', badge: 'icon-192.png', data: { url: d.url || './' } }));
});
self.addEventListener('notificationclick', e => {
  e.notification.close();
  const url = new URL((e.notification.data && e.notification.data.url) || './', self.registration.scope).href;
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(cs => {
    for (const c of cs) if (c.url.startsWith(self.registration.scope) && 'focus' in c) { if (c.navigate) c.navigate(url); return c.focus(); }
    return self.clients.openWindow(url);
  }));
});
