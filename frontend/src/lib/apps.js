// Centre d'apps : fonctions pures.
export const appUrl = (app, host = location.hostname) => (app.web_port ? `http://${host}:${app.web_port}/` : null)

/** Atoll en https ne peut pas encadrer une app en http (contenu mixte bloqué par le navigateur). */
export const embeddable = (url, protocol = location.protocol) => !(protocol === 'https:' && url.startsWith('http:'))

export const CATEGORY_ALL = 'Toutes'
export const CATEGORY_INSTALLED = 'Installées'

export function categories(apps) {
  return [CATEGORY_ALL, CATEGORY_INSTALLED, ...[...new Set(apps.map((a) => a.category))].sort((a, b) => a.localeCompare(b, 'fr'))]
}

export function filterApps(apps, category, query = '') {
  const q = query.trim().toLowerCase()
  return apps.filter((a) =>
    (category === CATEGORY_ALL || (category === CATEGORY_INSTALLED ? a.installed : a.category === category)) &&
    (!q || a.name.toLowerCase().includes(q) || a.summary.toLowerCase().includes(q)))
}

/** Vérifie le formulaire d'installation comme le fera le serveur, pour afficher l'erreur au bon champ. */
export function validateInstall(app, ports, folder) {
  const errors = {}
  const seen = new Set()
  for (const p of app.ports) {
    const v = Number(ports[p.container])
    // Un port imposé par l'app (fixed, ex. 53 pour le DNS) peut être sous 1024 : le serveur l'accepte, l'utilisateur ne le choisit pas.
    if (!p.fixed && (!Number.isInteger(v) || v < 1024 || v > 65535)) errors[p.container] = 'Entre 1024 et 65535'
    else if (seen.has(v)) errors[p.container] = 'Déjà choisi pour un autre port'
    seen.add(v)
  }
  if (!/^[a-z0-9][a-z0-9_-]{0,40}$/.test(folder)) errors.folder = 'Minuscules, chiffres, - et _ (41 caractères au plus)'
  return errors
}

export function stateOf(app) {
  if (app.job?.state === 'installing') return { label: app.job.step ?? 'Installation…', tone: '' }
  if (app.job?.state === 'updating') return { label: app.job.step ?? 'Mise à jour…', tone: '' }
  if (app.job?.state === 'error') return { label: app.installed ? 'La mise à jour a échoué' : "L'installation a échoué", tone: 'bad' }
  if (!app.installed) return null
  if (app.update) return { label: 'Mise à jour disponible', tone: 'warn' }
  return app.installed.state === 'running' ? { label: 'En marche', tone: 'ok' } : { label: 'Arrêtée', tone: '' }
}

/** Adresse d'une page de l'app à partir de son adresse de base et d'un chemin du catalogue (« /merge-pdfs »). */
export const menuUrl = (base, path) => base.replace(/\/+$/, '') + path
