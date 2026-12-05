// Mises à jour du système (apt) : logique pure de l'affichage.

export const securityCount = (s) => (s.upgradable ?? []).filter((p) => p.security).length

const plural = (n, one, many) => `${n} ${n > 1 ? many : one}`

/** Phrase d'état : { text, tone } avec tone ok | warn | bad | off. */
export function headline(s) {
  if (!s || s.state === 'unknown') return { text: 'Pas encore vérifié depuis le dernier démarrage du serveur', tone: 'off' }
  if (s.state === 'running') return { text: s.action === 'upgrade' ? 'Installation en cours…' : 'Recherche en cours…', tone: 'warn' }
  if (s.state === 'failed') return { text: s.action === 'upgrade' ? "L'installation a échoué" : 'La recherche a échoué', tone: 'bad' }
  const n = (s.upgradable ?? []).length
  if (!n) return { text: 'Le système est à jour', tone: 'ok' }
  const sec = securityCount(s)
  return { text: `${plural(n, 'mise à jour disponible', 'mises à jour disponibles')}${sec ? ` dont ${sec} de sécurité` : ''}`, tone: 'warn' }
}

/** Peut-on lancer une opération ? Pas pendant une autre, pas en lecture seule, pas sans service sur l'hôte. */
export const canAct = (s) => !!s && s.available && !s.read_only && s.state !== 'running'

/** Paquets : ceux de sécurité d'abord, puis par nom. */
export const sortedPackages = (s) =>
  [...(s.upgradable ?? [])].sort((a, b) => Number(b.security) - Number(a.security) || a.name.localeCompare(b.name))

export const when = (ts) => (ts ? new Date(ts * 1000).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' }) : '')
