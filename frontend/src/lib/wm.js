// Logique pure du gestionnaire de fenêtres (testable sans navigateur).

export const PANEL_H = 60 // hauteur réservée au panneau du bas, marges comprises
export const TITLE_H = 34
export const MIN_W = 320
export const MIN_H = 220
export const DESK_ICONS_W = 112

export const APPS = {
  services: { title: 'Services', icon: 'layers', tint: '#2f7de1', about: 'Conteneurs Docker : état, démarrage, journaux', w: 900, h: 580 },
  moniteur: { title: 'Moniteur système', short: 'Moniteur', icon: 'pulse', tint: '#1d9a5b', about: 'Processeur, mémoire, GPU, températures, disques', w: 860, h: 600 },
  fichiers: { title: 'Fichiers', icon: 'folder', tint: '#3d8fd9', about: 'Dossier partagé du serveur', w: 820, h: 540 },
  terminal: { title: 'Terminal', icon: 'terminal', tint: '#31363b', about: 'Sessions tmux du serveur', w: 820, h: 520 },
  claude: { title: 'Claude Code', short: 'Claude', icon: 'chat', tint: '#c25a12', about: 'Sessions en direct et demandes de permission', w: 980, h: 620 },
  store: { title: "Centre d'apps", icon: 'store', tint: '#16a085', about: 'Installer des apps choisies pour le serveur', w: 940, h: 600 },
  logs: { title: 'Journaux', icon: 'logs', tint: '#5d656d', w: 720, h: 460, hidden: true },
  apercu: { title: 'Aperçu', icon: 'image', tint: '#7a4fb3', w: 760, h: 560, hidden: true },
}

export const LAUNCHABLE = Object.keys(APPS).filter((k) => !APPS[k].hidden)

/** Garde la barre de titre atteignable et la fenêtre dans des tailles raisonnables. */
export function clampRect(r, vw, vh) {
  const w = Math.max(MIN_W, Math.min(r.w, vw))
  const h = Math.max(MIN_H, Math.min(r.h, vh - PANEL_H))
  const x = Math.min(Math.max(r.x, 80 - w), vw - 80)
  const y = Math.min(Math.max(r.y, 0), vh - PANEL_H - TITLE_H)
  return { x: Math.round(x), y: Math.round(y), w: Math.round(w), h: Math.round(h) }
}

/** Position d'une nouvelle fenêtre : en cascade depuis le centre, sans recouvrir exactement une autre. */
export function place(existing, w, h, vw, vh) {
  const free = vh - PANEL_H
  let x = Math.max(DESK_ICONS_W, (vw - w) / 2 - 60) // à droite de la colonne d'icônes du bureau
  let y = Math.max(0, (free - h) / 2 - 40)
  for (let i = 0; i < 12 && existing.some((o) => Math.abs(o.x - x) < 8 && Math.abs(o.y - y) < 8); i++) {
    x += 32
    y += 32
  }
  return clampRect({ x, y, w, h }, vw, vh)
}

/** Ce que fait un clic sur l'entrée d'une app dans le panneau (comportement de Plasma). */
export function taskAction(win, focusedId) {
  if (!win) return 'open'
  if (win.min) return 'restore'
  return win.id === focusedId ? 'minimize' : 'focus'
}

/** Fenêtre au premier plan : la plus haute qui n'est pas réduite. */
export function topWindow(windows) {
  let top = null
  for (const w of windows) if (!w.min && (!top || w.z > top.z)) top = w
  return top
}

export function filterApps(query) {
  const q = query.trim().toLowerCase()
  return LAUNCHABLE.filter((k) => !q || APPS[k].title.toLowerCase().includes(q) || APPS[k].about.toLowerCase().includes(q))
}
