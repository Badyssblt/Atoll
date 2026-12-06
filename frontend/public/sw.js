// Service worker d'Atoll : notifications Web Push seulement (pas de cache hors ligne : un panneau de contrôle sans serveur ne sert à rien).

self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()))

self.addEventListener('push', (e) => {
  let d = {}
  try { d = e.data.json() } catch { d = { title: 'Atoll', body: e.data?.text() ?? '' } }
  const actions = d.permission ? [{ action: 'allow', title: 'Autoriser' }, { action: 'deny', title: 'Refuser' }] : []
  e.waitUntil(self.registration.showNotification(d.title || 'Atoll', {
    body: d.body, tag: d.tag || undefined, icon: '/icon-192.png', badge: '/icon-192.png',
    data: { app: d.app, permission: d.permission }, actions, requireInteraction: !!d.permission,
  }))
})

async function show(app) {
  const wins = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
  const win = wins.find((w) => new URL(w.url).origin === self.location.origin)
  if (win) {
    await win.focus()
    if (app) win.postMessage({ open: app })
    return
  }
  await self.clients.openWindow(app ? `/#/${app}` : '/')
}

self.addEventListener('notificationclick', (e) => {
  const { app, permission } = e.notification.data ?? {}
  e.notification.close()
  e.waitUntil((async () => {
    if (permission && (e.action === 'allow' || e.action === 'deny')) {
      const r = await fetch(`/api/claude/permissions/${permission}`, {
        method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ behavior: e.action }),
      }).catch(() => null)
      if (r?.ok) return
      // session expirée, demande déjà traitée ou serveur injoignable : on ouvre Claude pour décider à la main
    }
    await show(app)
  })())
})
