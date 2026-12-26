export function serviceWorker(files: string[], version: string) {
  return `
const CACHE = ${JSON.stringify(`krikbuzz-shell-${version}`)};
const SHELL = ${JSON.stringify(files)};
self.addEventListener('install', event => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE);
    await cache.addAll(SHELL.map(path => new Request(path, { cache: 'reload' })));
    await self.skipWaiting();
  })());
});
self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    for (const name of await caches.keys()) {
      if (name.startsWith('krikbuzz-shell-') && name !== CACHE) await caches.delete(name);
    }
    await self.clients.claim();
  })());
});
self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin ||
      url.pathname === '/api' || url.pathname.startsWith('/api/') ||
      url.pathname === '/ws' || url.pathname.startsWith('/ws/') ||
      request.headers.has('Authorization')) return;

  if (request.mode === 'navigate') {
    event.respondWith((async () => {
      try {
        const response = await fetch(request);
        if (response.status < 500) return response;
      } catch { /* Load the installed shell when the network fails. */ }
      const cache = await caches.open(CACHE);
      return await cache.match('/index.html') || Response.error();
    })());
  } else if (SHELL.includes(url.pathname)) {
    event.respondWith((async () => {
      const cache = await caches.open(CACHE);
      return await cache.match(url.pathname) || fetch(request);
    })());
  }
});
self.addEventListener('push', event => {
  event.waitUntil((async () => {
    let payload;
    try { payload = event.data?.json(); } catch { return; }
    if (payload?.type !== 'wicket' || !Number.isInteger(payload.seq)) return;
    await self.registration.showNotification(payload.title, {
      body: payload.body,
      icon: '/icons/icon-192.png',
      badge: '/icons/icon-192.png',
      tag: 'wicket-' + payload.seq,
      data: { seq: payload.seq },
    });
  })());
});
self.addEventListener('notificationclick', event => {
  event.notification.close();
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    const url = new URL('/#top', self.location.origin).href;
    for (const client of windows) {
      if (new URL(client.url).origin === self.location.origin) {
        const match = await client.navigate(url);
        return (match || client).focus();
      }
    }
    return self.clients.openWindow(url);
  })());
});
`;
}
