// Clé d'API Tailscale : mêmes règles que backend/app/tailnet.py (le serveur revalide).
export const validKey = (k) => /^tskey-[A-Za-z0-9_-]{8,200}$/.test(String(k ?? '').trim())

/** Appareil vu récemment ? (Tailscale ne donne que la dernière connexion.) */
export function seen(iso, now = Date.now()) {
  const t = Date.parse(iso)
  if (!iso || Number.isNaN(t)) return 'jamais vu'
  const min = Math.max(0, Math.round((now - t) / 60000))
  if (min < 5) return 'en ligne'
  if (min < 60) return `vu il y a ${min} min`
  if (min < 1440) return `vu il y a ${Math.round(min / 60)} h`
  return `vu il y a ${Math.round(min / 1440)} j`
}
