// Logique pure des mises à jour d'Atoll : quoi afficher, et où en est une mise à jour lancée depuis l'interface.
// `info` = ce que renvoie /api/system et le flux « update » : { version, latest, update_available, update_state, update_target, power }.

export const DISMISS_KEY = 'homelab.update.dismissed' // dernière version que l'utilisateur a choisi de remettre à plus tard

/**
 * Ce que la carte de notification doit montrer, ou null.
 * 'running' : mise à jour en cours · 'ask' : demande de confirmation · 'offer' : nouvelle version disponible
 * 'manual' : disponible mais le serveur n'a pas le service de mise à jour (relancer l'installation).
 */
export function card({ info, dismissed = '', asking = false, allowed = true, running = false } = {}) {
  if (!allowed || !info) return null
  if (running || info.update_state === 'running') return { kind: 'running', target: info.update_target ?? info.latest }
  if (info.update_available !== true) return null
  if (!info.power) return dismissed === info.latest && !asking ? null : { kind: 'manual', latest: info.latest, version: info.version }
  if (asking) return { kind: 'ask', latest: info.latest, version: info.version }
  if (dismissed === info.latest) return null
  return { kind: 'offer', latest: info.latest, version: info.version }
}

/**
 * Issue d'une mise à jour lancée depuis la version `from` : 'running' | 'done' | 'failed'.
 * Le nouveau conteneur annonce une autre version : c'est le signe le plus sûr que c'est fini (l'ancien est arrêté en cours de route).
 */
export function outcome(info, from) {
  if (info?.update_state === 'failed') return 'failed'
  if (info && (info.update_state === 'done' || (from != null && info.version !== from))) return 'done'
  return 'running'
}
