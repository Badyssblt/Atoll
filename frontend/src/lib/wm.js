// Logique pure du gestionnaire de fenêtres (testable sans navigateur).

export let MENU_H = 26 // barre de menus en haut (plus haute dans l'app installée sur PC : voir --menu-h dans app.css)
const wco = globalThis.navigator?.windowControlsOverlay
const fit = (visible, rect) => { MENU_H = visible ? Math.max(26, Math.round(rect.height)) : 26 }
if (wco) {
  fit(wco.visible, wco.getTitlebarAreaRect())
  wco.addEventListener('geometrychange', (e) => fit(e.visible, e.titlebarAreaRect))
}
export const DOCK_H = 84 // espace laissé au Dock en bas
export const TITLE_H = 38
export const MIN_W = 340
export const MIN_H = 220

export const APPS = {
  accueil: { title: 'Accueil', icon: 'home', tint: '#e0653a', about: "Vue d'ensemble : ce qui va bien et ce qui demande de l'attention", w: 860, h: 580 },
  services: { title: 'Services', icon: 'layers', tint: '#2f7de1', about: 'Conteneurs Docker : état, démarrage, journaux', w: 920, h: 580, unified: true },
  moniteur: { title: "Moniteur d'activité", short: 'Moniteur', icon: 'pulse', tint: '#1d9a5b', about: 'Processeur, mémoire, GPU, températures, disques', w: 860, h: 600, unified: true },
  fichiers: { title: 'Fichiers', icon: 'folder', tint: '#3d8fd9', about: 'Dossier partagé du serveur', w: 860, h: 560, unified: true },
  sauvegardes: { title: 'Sauvegardes', icon: 'box', tint: '#1d9a5b', about: 'Archives planifiées du dossier partagé, restauration', w: 900, h: 560, unified: true },
  terminal: { title: 'Terminal', admin: true, icon: 'terminal', tint: '#31363b', about: 'Sessions tmux du serveur', w: 820, h: 520 },
  claude: { title: 'Claude Code', admin: true, short: 'Claude', icon: 'chat', tint: '#c25a12', about: 'Sessions en direct et demandes de permission', w: 980, h: 620, unified: true },
  stockage: { title: 'Stockage', icon: 'box', tint: '#d98a1c', about: "Ce qui prend le plus de place (carte façon WinDirStat), disques USB, RAID et ZFS", w: 960, h: 640, unified: true },
  partages: { title: 'Partages réseau', short: 'Partages', icon: 'link', tint: '#0a84a6', about: 'Partager des dossiers du serveur (SMB) par le VPN ou le réseau local', w: 840, h: 600, unified: true },
  unity: { title: 'Unity', icon: 'game', tint: '#2b3138', about: "L'éditeur Unity du serveur, affiché dans une fenêtre (démarre à la demande)", w: 1180, h: 760, unified: true },
  journaux: { title: 'Journaux', icon: 'logs', tint: '#5d656d', about: "Notifications, actions d'Atoll et journal du système", w: 900, h: 600, unified: true },
  store: { title: "Centre d'apps", admin: true, icon: 'store', tint: '#16a085', about: 'Installer des apps choisies pour le serveur', w: 940, h: 600, unified: true },
  reglages: { title: 'Réglages', icon: 'shield', tint: '#6f7885', about: 'Apparence, Dock, réseau, sécurité, stockage, mises à jour, Claude Code', w: 900, h: 620, unified: true },
  logs: { title: 'Journaux', icon: 'logs', tint: '#5d656d', w: 720, h: 460, hidden: true },
  webapp: { title: 'App', icon: 'store', tint: '#16a085', w: 1040, h: 660, hidden: true },
  apercu: { title: 'Aperçu', icon: 'image', tint: '#7a4fb3', w: 760, h: 560, hidden: true },
}

export const LAUNCHABLE = Object.keys(APPS).filter((k) => !APPS[k].hidden)

/** Garde la barre de titre sous la barre de menus et atteignable, et des tailles raisonnables. */
export function clampRect(r, vw, vh) {
  const w = Math.max(MIN_W, Math.min(r.w, vw))
  const h = Math.max(MIN_H, Math.min(r.h, vh - MENU_H))
  const x = Math.min(Math.max(r.x, 80 - w), vw - 80)
  const y = Math.min(Math.max(r.y, MENU_H), vh - TITLE_H - 4)
  return { x: Math.round(x), y: Math.round(y), w: Math.round(w), h: Math.round(h) }
}

/** Position d'une nouvelle fenêtre : centrée entre la barre de menus et le Dock, en cascade si la place est prise. */
export function place(existing, w, h, vw, vh) {
  const free = vh - MENU_H - DOCK_H
  w = Math.min(w, vw - 40)
  h = Math.min(h, free - 20)
  let x = Math.max(20, (vw - w) / 2)
  let y = MENU_H + Math.max(10, (free - h) / 2)
  for (let i = 0; i < 12 && existing.some((o) => Math.abs(o.x - x) < 8 && Math.abs(o.y - y) < 8); i++) {
    x += 26
    y += 26
  }
  return clampRect({ x, y, w, h }, vw, vh)
}

export const DESKS = 4 // bureaux virtuels

/** Zone d'ancrage sous le pointeur pendant qu'on déplace une fenêtre : contre un bord ou un coin (null ailleurs). */
export function snapZone(x, y, vw, vh, edge = 6) {
  const l = x <= edge, r = x >= vw - edge, t = y <= MENU_H + 2, b = y >= vh - edge
  if (t && l) return 'tl'
  if (t && r) return 'tr'
  if (b && l) return 'bl'
  if (b && r) return 'br'
  if (l) return 'l'
  if (r) return 'r'
  return t ? 'max' : null
}

/** Rectangle d'une zone d'ancrage : moitié ou quart de l'espace libre (entre la barre de menus et le Dock). */
export function snapRect(zone, vw, vh) {
  const gap = 6, top = MENU_H + 4, h = vh - DOCK_H - top
  const w = Math.floor((vw - gap * 3) / 2), hh = Math.floor((h - gap) / 2)
  const left = gap, right = gap * 2 + w
  const rects = {
    l: { x: left, y: top, w, h }, r: { x: right, y: top, w, h },
    tl: { x: left, y: top, w, h: hh }, tr: { x: right, y: top, w, h: hh },
    bl: { x: left, y: top + hh + gap, w, h: hh }, br: { x: right, y: top + hh + gap, w, h: hh },
    max: { x: gap, y: top, w: vw - gap * 2, h },
  }
  return rects[zone] ?? null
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
