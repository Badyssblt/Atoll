// Notifications Web Push de la PWA : abonnement de cet appareil, désabonnement, test.

/** Clé publique VAPID (base64url) → octets attendus par PushManager. */
export function keyBytes(b64url) {
  const b64 = (b64url + '='.repeat((4 - (b64url.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/')
  return Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))
}

/** Pourquoi cet appareil ne peut pas recevoir de notifications, ou '' s'il le peut. */
export function blocker(win = globalThis) {
  if (!win.isSecureContext) return 'Ouvre Atoll par son adresse https (tailscale serve).'
  if (!('serviceWorker' in win.navigator) || !('PushManager' in win)) {
    const ios = /iPhone|iPad/.test(win.navigator.userAgent)
    return ios ? 'Sur iPhone : Partager › Sur l’écran d’accueil, puis ouvre Atoll depuis l’icône.' : 'Ce navigateur ne gère pas les notifications push.'
  }
  return ''
}

const post = (url, body) => fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body ?? {}) })

async function current() {
  const reg = await navigator.serviceWorker.ready
  return { reg, sub: await reg.pushManager.getSubscription() }
}

/** { subscribed, devices } pour cet appareil. */
export async function status() {
  const { sub } = await current()
  const r = await fetch(`/api/push?endpoint=${encodeURIComponent(sub?.endpoint ?? '')}`)
  if (!r.ok) throw new Error('Lecture impossible.')
  return r.json()
}

/** Message lisible pour l'échec de `pushManager.subscribe` (Chrome : « push service error », un AbortError). */
export function pushError(e) {
  if (e?.name === 'AbortError') return "Le navigateur n'a pas joint le service de notifications de Google : services Google du téléphone à jour et sans restriction de batterie, VPN ou filtre DNS coupé."
  return e?.message || "Abonnement impossible."
}

export async function enable() {
  if ((await Notification.requestPermission()) !== 'granted') throw new Error('Notifications refusées dans le navigateur.')
  const { reg, sub: old } = await current()
  const { key } = await (await fetch('/api/push')).json()
  const sub = old ?? await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key) }).catch((e) => { throw new Error(pushError(e)) })
  const r = await post('/api/push/subscribe', sub.toJSON())
  if (!r.ok) throw new Error('Abonnement refusé par le serveur.')
}

export async function disable() {
  const { sub } = await current()
  if (!sub) return
  await post('/api/push/unsubscribe', { endpoint: sub.endpoint })
  await sub.unsubscribe()
}

export const test = () => post('/api/push/test').then((r) => r.json())
