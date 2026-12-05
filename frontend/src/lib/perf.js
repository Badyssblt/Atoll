// Performance du processeur et courbe de température : logique pure de l'affichage.

export const MODE_INFO = {
  quiet: { label: 'Silencieux', hint: 'Turbo coupé, fréquence limitée à 70 % : le serveur chauffe et fait le moins de bruit.' },
  balanced: { label: 'Équilibré', hint: 'Turbo coupé, pleine fréquence normale : bien moins chaud, presque aussi rapide.' },
  full: { label: 'Performance', hint: 'Turbo permis : le plus rapide, le plus chaud (compilations, jeux).' },
}
export const MODE_ORDER = ['quiet', 'balanced', 'full']

export const PERIODS = [
  { hours: 1, label: '1 h' },
  { hours: 6, label: '6 h' },
  { hours: 24, label: '24 h' },
  { hours: 168, label: '7 j' },
]

/** Phrase sous le sélecteur : le mode actuel, ou « personnalisé » si le processeur a été réglé à la main. */
export function modeText(state) {
  if (!state?.driver) return 'Ce processeur ne permet pas de régler sa performance depuis Atoll.'
  if (state.mode === 'custom') return `Réglage personnalisé (turbo ${state.no_turbo ? 'coupé' : 'actif'}, ${state.max_pct ?? '?'} % de la fréquence).`
  return MODE_INFO[state.mode]?.hint ?? ''
}

/** Plus chaud, moyenne et plus froid d'une série (null si vide). */
export function tempStats(series) {
  const v = (series ?? []).map((p) => p.temp).filter((x) => x != null)
  if (!v.length) return null
  return { max: Math.max(...v), min: Math.min(...v), avg: Math.round((v.reduce((a, b) => a + b, 0) / v.length) * 10) / 10 }
}

/** Durée couverte par la série, en texte (« 3 h 20 min »). */
export function covered(series) {
  if (!series || series.length < 2) return ''
  const min = Math.round((series.at(-1).t - series[0].t) / 60)
  return min >= 60 ? `${Math.floor(min / 60)} h${min % 60 ? ` ${min % 60} min` : ''}` : `${min} min`
}
