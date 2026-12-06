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
