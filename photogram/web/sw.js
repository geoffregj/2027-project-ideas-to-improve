/* Photogram offline cache. Needs https or localhost (browsers disable service workers on plain http). */
const V = 'pg-v1', SHELL = V + '-shell', DATA = V + '-data', IMG = V + '-img';
self.addEventListener('install', e => {
  e.waitUntil(caches.open(SHELL).then(c => c.addAll(['/assets/base.css', '/assets/page.css', '/assets/app.js'])).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(k => Promise.all(k.filter(x => !x.startsWith(V)).map(x => caches.delete(x)))).then(() => self.clients.claim()));
});
async function netFirst(req, name) {
  const c = await caches.open(name);
  try {
    const r = await fetch(req);
    if (r.ok && !r.redirected) c.put(req, r.clone());
    return r;
  } catch (e) {
    const hit = await c.match(req);
    if (hit) return hit;
    throw e;
  }
}
async function swr(req, name) {
  const c = await caches.open(name), hit = await c.match(req);
  const net = fetch(req).then(r => { if (r.ok) c.put(req, r.clone()); return r }).catch(() => hit);
  return hit || net;
}
async function cacheFirst(req, name, max) {
  const c = await caches.open(name), hit = await c.match(req);
  if (hit) return hit;
  const r = await fetch(req);
  if (r.ok) {
    c.put(req, r.clone());
    c.keys().then(k => { if (k.length > max) c.delete(k[0]) });     // keep the photo cache bounded
  }
  return r;
}
self.addEventListener('fetch', e => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== 'GET' || u.origin !== location.origin) return;
  const p = u.pathname;
  if (p.startsWith('/assets/')) e.respondWith(swr(r, SHELL));
  else if (p === '/api/feed' || p === '/api/stories' || /^\/api\/posts\/\d+(\/comments)?$/.test(p)) e.respondWith(netFirst(r, DATA));
  else if (p.startsWith('/thumb/') || p.startsWith('/preview/')) e.respondWith(cacheFirst(r, IMG, 400));
  else if (r.mode === 'navigate' && p === '/') e.respondWith(netFirst(r, SHELL));
});
