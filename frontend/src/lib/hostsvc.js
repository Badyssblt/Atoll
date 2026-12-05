// Services de l'hôte (systemd) : logique pure de l'affichage.

const STATES = {
  active: { label: 'En marche', tone: 'ok' },
  activating: { label: 'Démarrage…', tone: 'warn' },
  reloading: { label: 'Rechargement…', tone: 'warn' },
  deactivating: { label: 'Arrêt…', tone: 'warn' },
  failed: { label: 'En échec', tone: 'bad' },
  inactive: { label: 'Arrêté', tone: 'off' },
}

export function stateOf(s) {
  if (s.missing) return { label: 'Introuvable', tone: 'bad' }
  return STATES[s.state] ?? { label: s.state, tone: 'off' }
}

export const isOn = (s) => s.state === 'active' || s.state === 'activating' || s.state === 'reloading'
export const isBusy = (s) => s.state === 'activating' || s.state === 'deactivating' || s.state === 'reloading'

/** Actions proposées : démarrer si arrêté, sinon redémarrer ou arrêter ; rien si introuvable ou en transition. */
export function actionsOf(s) {
  if (s.missing || isBusy(s)) return []
  return isOn(s) ? ['restart', 'stop'] : ['start']
}

export const VERBS = {
  start: { label: 'Démarrer', done: 'démarré', ask: false },
  stop: { label: 'Arrêter', done: 'arrêté', ask: true },
  restart: { label: 'Redémarrer', done: 'redémarré', ask: true },
}
