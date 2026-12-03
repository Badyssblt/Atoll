// Logique pure de l'app Sauvegardes (testée sans navigateur).

export const WEEKDAYS = ['lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi', 'dimanche']

/** « Tous les jours à 03:00 », « Chaque lundi à 02:30 », « Manuel ». */
export function describeSchedule(s) {
  if (s?.type === 'daily') return `Tous les jours à ${s.time}`
  if (s?.type === 'weekly') return `Chaque ${WEEKDAYS[s.weekday] ?? '?'} à ${s.time}`
  return 'Manuel'
}

export const STATUS = {
  running: { label: 'En cours', tone: 'warn' },
  ok: { label: 'Réussie', tone: 'ok' },
  skipped: { label: 'Aucun changement', tone: 'off' },
  failed: { label: 'Échec', tone: 'bad' },
}
export const statusOf = (s) => STATUS[s] ?? { label: s, tone: 'off' }

/** Date lisible : « aujourd'hui 03:00 », « hier 03:00 », sinon « 12 mars 03:00 ». `now` injectable pour les tests. */
export function whenText(ts, now = new Date()) {
  if (ts == null) return '—'
  const d = new Date(ts * 1000)
  const hm = d.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime()
  const diff = Math.round((day(d) - day(now)) / 86400000)
  if (diff === 0) return `aujourd’hui ${hm}`
  if (diff === -1) return `hier ${hm}`
  if (diff === 1) return `demain ${hm}`
  return `${d.toLocaleDateString('fr-FR', { day: 'numeric', month: 'short' })} ${hm}`
}

/** Durée d'une exécution : « 12 s », « 3 min 05 s ». */
export function durationText(run) {
  if (!run?.finished) return ''
  const s = Math.max(0, Math.round(run.finished - run.started))
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, '0')} s`
}

/** Corps de requête depuis le formulaire (valeurs saisies en texte). */
export function jobBody(f) {
  const schedule = f.kind === 'manual' ? { type: 'manual' } : f.kind === 'daily' ? { type: 'daily', time: f.time } : { type: 'weekly', time: f.time, weekday: Number(f.weekday) }
  return { name: f.name.trim(), sources: f.sources, dest: f.dest, schedule, keep: Number(f.keep), enabled: f.enabled }
}

export function formFromJob(j) {
  return { name: j.name, sources: [...j.sources], dest: j.dest, kind: j.schedule.type, time: j.schedule.time ?? '03:00', weekday: j.schedule.weekday ?? 0, keep: j.keep, enabled: j.enabled }
}

/** Texte d'erreur de formulaire, ou '' si valide. */
export function validateForm(f) {
  if (!f.name.trim()) return 'Donne un nom à la sauvegarde.'
  if (!f.sources.length) return 'Choisis au moins un dossier à sauvegarder.'
  if (!f.dest) return 'Choisis le dossier de destination.'
  if (f.sources.includes(f.dest)) return 'La destination ne peut pas être un des dossiers sauvegardés.'
  if (!Number.isInteger(Number(f.keep)) || f.keep < 1 || f.keep > 365) return 'Archives à garder : de 1 à 365.'
  if (f.kind !== 'manual' && !/^([01]\d|2[0-3]):[0-5]\d$/.test(f.time)) return 'Heure invalide.'
  return ''
}
