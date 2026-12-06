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

/** Formulaire « Ajouter une app » (texte libre) → modèle envoyé au serveur, ou { error }. Le serveur revérifie tout. */
export function parseCustomForm(f) {
  const lines = (t) => (t ?? '').split(/\r?\n/).map((l) => l.trim()).filter(Boolean)
  const name = (f.name ?? '').trim(), image = (f.image ?? '').trim()
  if (!name) return { error: 'Donne un nom à l’app.' }
  if (!/^[a-z0-9][a-z0-9./_-]*(:[A-Za-z0-9._-]+)?$/.test(image)) return { error: 'Image invalide : en minuscules, comme nginx:1.27 ou ghcr.io/proprio/app:latest.' }
  const ports = []
  for (const tok of (f.ports ?? '').split(/[\s,;]+/).filter(Boolean)) {
    const m = /^(\d{1,5})(\/(tcp|udp))?$/.exec(tok)
    if (!m || +m[1] < 1 || +m[1] > 65535) return { error: `Port « ${tok} » invalide (exemples : 80, 53/udp).` }
    ports.push({ container: +m[1], ...(m[3] === 'udp' ? { udp: true } : {}) })
  }
  if (!ports.length) return { error: 'Indique au moins un port du conteneur (par exemple 80).' }
  const web = f.web ? +f.web : null
  if (web && !ports.some((p) => p.container === web)) return { error: `Le port web ${web} n’est pas dans la liste des ports.` }
  if (web) ports.find((p) => p.container === web).web = true
  const volumes = [], used = new Set()
  for (const path of lines(f.volumes)) {
    if (!/^\/[A-Za-z0-9._/-]*$/.test(path) || path === '/') return { error: `Dossier « ${path} » invalide : un chemin dans le conteneur, comme /data.` }
    let sub = path.split('/').filter(Boolean).pop().toLowerCase().replace(/[^a-z0-9_-]/g, '-').replace(/^-+/, '') || 'data'
    for (let i = 2; used.has(sub); i++) sub = `${sub.replace(/-\d+$/, '')}-${i}`
    used.add(sub)
    volumes.push({ container: path, sub })
  }
  const { env, error } = parseEnv(f.env)
  if (error) return { error }
  return { payload: { name, image, summary: (f.summary ?? '').trim(), ports, volumes, env } }
}

/** Variables « NOM=valeur », une par ligne → { env } ou { error }. Le serveur revérifie. */
export function parseEnv(text) {
  const env = {}
  for (const l of (text ?? '').split(/\r?\n/).map((x) => x.trim()).filter(Boolean)) {
    const m = /^([A-Z_][A-Z0-9_]*)=(.*)$/.exec(l)
    if (!m) return { error: `Variable « ${l.slice(0, 30)} » invalide : écris NOM=valeur, avec un nom en MAJUSCULES.` }
    env[m[1]] = m[2]
  }
  return { env }
}

export const envText = (env) => Object.entries(env ?? {}).map(([k, v]) => `${k}=${v}`).join('\n')

/** Ports d'une app pour un formulaire : ceux qu'elle publie si elle est installée, sinon ceux que propose le serveur. */
export const portsOf = (app) => Object.fromEntries(app.ports.map((p, i) => [p.container, app.installed?.map?.[p.container] ?? app.installed?.ports?.[i] ?? p.suggested]))

/** Validation du formulaire « Modifier » (ports libres vérifiés par le serveur). */
export function validateEdit(app, ports) {
  const errors = validateInstall(app, ports, 'x')
  delete errors.folder
  return errors
}
