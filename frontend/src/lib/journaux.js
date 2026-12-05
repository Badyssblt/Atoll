// Centre de journaux : logique pure de l'affichage (notifications, actions d'Atoll, journal du système).

export const TABS = [
  { id: 'notifs', label: 'Notifications' },
  { id: 'audit', label: "Actions d'Atoll" },
  { id: 'system', label: 'Système' },
]

export const PRIORITIES = [
  { value: '', label: 'Tout' },
  { value: 4, label: 'Avertissements et pire' },
  { value: 3, label: 'Erreurs et pire' },
]

export const SINCE = [
  { value: '', label: 'Depuis toujours' },
  { value: '1h', label: 'Dernière heure' },
  { value: '1d', label: 'Dernières 24 h' },
  { value: '7d', label: '7 jours' },
]

/** Couleur de la pastille d'une ligne du journal système (priorité syslog : 0-3 erreur, 4 avertissement, sinon info). */
export const prioTone = (p) => (p <= 3 ? 'bad' : p === 4 ? 'warn' : 'ok')

export const outcomeTone = (o) => (o === 'ok' ? 'ok' : o === 'refused' ? 'warn' : 'bad')

/** Libellé d'une action d'audit : l'identifiant technique, lisible (« hostsvc-start » → « hostsvc start »). */
export const actionText = (a) => a.replace(/[-_]/g, ' ')

/** Nombre d'événements plus récents que le dernier vu. */
export const unread = (events = [], lastSeen = 0) => events.filter((e) => e.id > lastSeen).length

/** Date courte et lisible, d'après des secondes (Unix) ou une chaîne ISO. */
export function whenText(v, now = Date.now()) {
  const d = new Date(typeof v === 'number' ? v * 1000 : v)
  const same = new Date(now).toDateString() === d.toDateString()
  return d.toLocaleString('fr-FR', same ? { timeStyle: 'short' } : { dateStyle: 'short', timeStyle: 'short' })
}
