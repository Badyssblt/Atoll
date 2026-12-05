// Processus de l'hôte et tâches planifiées : logique pure de l'affichage.

export const SORTS = {
  cpu: { label: 'Processeur', by: (p) => p.cpu },
  mem: { label: 'Mémoire', by: (p) => p.rss },
  age: { label: 'Ancienneté', by: (p) => p.age },
}

/** Processus filtrés (texte dans le nom, la commande ou le propriétaire ; « mine » : les miens) puis triés, les plus gros d'abord. */
export function shownProcs(procs = [], { query = '', sort = 'cpu', onlyMine = false, limit = 60 } = {}) {
  const q = query.trim().toLowerCase()
  const by = (SORTS[sort] ?? SORTS.cpu).by
  return procs
    .filter((p) => (!onlyMine || p.mine) && (!q || `${p.name} ${p.cmd} ${p.user} ${p.pid}`.toLowerCase().includes(q)))
    .sort((a, b) => by(b) - by(a))
    .slice(0, limit)
}

/** Une durée en secondes : « 3 j », « 2 h 05 », « 12 min », « 40 s ». */
export function formatAge(s) {
  if (s == null) return '—'
  if (s >= 86400) return `${Math.floor(s / 86400)} j`
  if (s >= 3600) return `${Math.floor(s / 3600)} h ${String(Math.floor((s % 3600) / 60)).padStart(2, '0')}`
  if (s >= 60) return `${Math.floor(s / 60)} min`
  return `${Math.round(s)} s`
}

export const CRON_HELP = 'minute heure jour mois jour-de-semaine — ex. « 30 3 * * * » : tous les jours à 3 h 30 ; « */15 * * * * » : toutes les 15 min ; ou @hourly, @daily, @weekly, @monthly'

export const SCHEDULE_PRESETS = [
  { label: 'Toutes les heures', value: '@hourly' },
  { label: 'Chaque nuit à 3 h', value: '0 3 * * *' },
  { label: 'Chaque lundi à 8 h', value: '0 8 * * 1' },
  { label: 'Toutes les 15 min', value: '*/15 * * * *' },
]

/** Texte de la dernière exécution d'une tâche. */
export function lastText(t) {
  if (t.running) return 'En cours…'
  if (!t.last) return 'Jamais lancée'
  return `${t.last.ok ? 'Réussie' : `Échec (code ${t.last.code})`} · ${t.last.secs} s`
}
