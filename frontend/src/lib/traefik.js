// Adresses Traefik : mêmes règles que backend/app/traefik.py (le serveur revalide tout).
const LABEL = /^[a-z0-9]([a-z0-9-]{0,38}[a-z0-9])?$/
const DOMAIN = /^(?=.{4,100}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$/

/** Début d'adresse proposé pour une app (mêmes règles que `store.py::slug`). */
export const slug = (n) => String(n).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 38).replace(/-+$/, '') || 'app'

export const validHost = (h) => LABEL.test(String(h ?? '').trim().toLowerCase())
export const validDomain = (d) => DOMAIN.test(String(d ?? '').trim().toLowerCase())

/** Erreurs par clé de service : nom invalide ou en double (seulement pour les lignes cochées). */
export function hostErrors(services) {
  const errs = {}
  const seen = new Map()
  for (const s of services) {
    if (!s.on) continue
    const h = String(s.host ?? '').trim().toLowerCase()
    if (!validHost(h)) errs[s.key] = 'Lettres minuscules, chiffres et tirets'
    else if (seen.has(h)) errs[s.key] = errs[seen.get(h)] = 'Nom déjà utilisé'
    else seen.set(h, s.key)
  }
  return errs
}

export const routesPayload = (services) =>
  ({ routes: services.filter((s) => s.on).map((s) => ({ key: s.key, host: String(s.host).trim().toLowerCase() })) })

export const addressOf = (host, domain) => `${String(host).trim().toLowerCase()}.${domain}`
