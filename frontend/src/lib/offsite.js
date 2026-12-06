// Copie chiffrée hors site : textes et tons (état : /api/offsite, voir offsite.py).

/** « à l'instant », « il y a 5 min », « il y a 3 h », « il y a 4 j ». `now` en secondes, injectable pour les tests. */
export function ago(ts, now = Date.now() / 1000) {
  if (ts == null) return '—'
  const s = Math.max(0, now - ts)
  if (s < 60) return 'à l’instant'
  if (s < 3600) return `il y a ${Math.floor(s / 60)} min`
  if (s < 48 * 3600) return `il y a ${Math.floor(s / 3600)} h`
  return `il y a ${Math.floor(s / 86400)} j`
}

/** { tone, value, sub } pour une tuile ou une ligne ; null si la copie n'est pas configurée (ou pas lisible : invité). */
export function offsiteView(d, now = Date.now() / 1000) {
  const s = d?.state
  if (!s?.configured) return null
  if (s.running) return { tone: 'warn', value: 'En cours', sub: 'Copie en cours' }
  if (s.ok === false) return { tone: 'bad', value: 'Échec', sub: s.message || 'La dernière copie a échoué' }
  if (d.problem) return { tone: 'warn', value: ago(s.last_success, now), sub: 'Aucune copie récente' }
  return { tone: 'ok', value: ago(s.last_success, now), sub: s.message || 'Dernière copie réussie' }
}

const ENV_LINE = /^([A-Z][A-Z0-9_]{1,60})=(.+)$/

/** Formulaire → corps de POST /api/offsite/config, ou { error }. Variables : une « NOM=valeur » par ligne ; dossiers : un par ligne. */
export function configBody(f) {
  const repo = f.repo.trim()
  const paths = f.paths.split('\n').map((p) => p.trim()).filter(Boolean)
  const env = {}
  for (const line of f.env.split('\n').map((l) => l.trim()).filter(Boolean)) {
    const m = ENV_LINE.exec(line)
    if (!m) return { error: `Variable invalide : « ${line.split('=')[0]} » (format NOM=valeur, nom en majuscules).` }
    env[m[1]] = m[2]
  }
  if (!repo) return { error: 'Indique le dépôt.' }
  if (!f.password && !f.hasPassword) return { error: 'Choisis un mot de passe.' }
  if (!paths.length) return { error: 'Indique au moins un dossier à copier.' }
  const bad = paths.find((p) => !p.startsWith('/'))
  if (bad) return { error: `Chemin absolu attendu : ${bad}` }
  return { body: { repo, password: f.password, env, paths } }
}

/** Valeurs de départ du formulaire : le dépôt et les dossiers déjà enregistrés (les secrets ne reviennent jamais). */
export const configForm = (d) => ({ repo: d?.state?.repo ?? '', password: '', env: '', paths: (d?.state?.paths ?? []).join('\n'), hasPassword: !!d?.state?.configured })
