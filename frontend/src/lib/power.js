// Batterie et onduleur : textes et tons pour Accueil et Moniteur (données : snapshot.power du serveur, voir power.py).

/** Seuils proposés pour limiter la charge d'une batterie (100 = sans limite). */
export const LIMITS = [60, 70, 80, 90, 100]

export const kindLabel = (u) => (u.kind === 'ups' ? 'Onduleur' : 'Batterie')

/** « 25 min », « 1 h 05 », ou '' si l'autonomie n'est pas connue. */
export function minutesText(m) {
  if (m == null || m <= 0) return ''
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')}`
}

/** ok : sur secteur ; warn : charge basse ; bad : coupure de courant (fonctionne sur batterie). */
export function powerTone(u) {
  if (u.on_battery) return 'bad'
  if (u.low || (u.percent != null && u.percent <= 15 && u.state === 'décharge')) return 'warn'
  return 'ok'
}

export function powerText(u) {
  const left = minutesText(u.minutes)
  if (u.on_battery) return `Coupure de courant : sur batterie${left ? `, ~${left}` : ''}`
  return u.kind === 'ups' ? (u.low ? 'Batterie faible' : 'Sur secteur') : u.state.charAt(0).toUpperCase() + u.state.slice(1)
}
