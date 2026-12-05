// Préférences d'affichage locales à ce navigateur : couleur d'accentuation, fond d'écran, taille du Dock, loupe.
import { loadWallpaper, saveWallpaper, deleteWallpaper, shrink } from './wallpaperStore.js'

const KEY = 'homelab.prefs.v1'
export const ACCENTS = [
  { id: 'blue', label: 'Bleu', color: '#2f7de1' },
  { id: 'violet', label: 'Violet', color: '#7a4fb3' },
  { id: 'pink', label: 'Rose', color: '#d6477e' },
  { id: 'red', label: 'Rouge', color: '#e5484d' },
  { id: 'orange', label: 'Orange', color: '#e8710a' },
  { id: 'green', label: 'Vert', color: '#1d9a5b' },
  { id: 'graphite', label: 'Graphite', color: '#6f7885' },
]
// Le fond d'écran est un dessin bleu : on le teinte par rotation de teinte (aucune image en plus).
export const WALLPAPERS = [
  { id: 'blue', label: 'Dunes bleues', filter: 'none' },
  { id: 'violet', label: 'Crépuscule', filter: 'hue-rotate(58deg)' },
  { id: 'green', label: 'Sous-bois', filter: 'hue-rotate(-62deg)' },
  { id: 'orange', label: 'Désert', filter: 'hue-rotate(180deg) saturate(1.1)' },
  { id: 'graphite', label: 'Graphite', filter: 'saturate(.08) brightness(.9)' },
]
export const DOCK_MIN = 36, DOCK_MAX = 72, DOCK_DEFAULT = 48
const DEFAULTS = { accent: 'blue', wallpaper: 'blue', dock: DOCK_DEFAULT, magnify: true }

class Prefs {
  #v = $state(load())
  customUrl = $state(null)   // image importée (URL locale), null si aucune
  get accent() { return this.#v.accent }
  get wallpaper() { return this.#v.wallpaper }
  get dock() { return this.#v.dock }
  get magnify() { return this.#v.magnify }
  get wallpaperFilter() { return (WALLPAPERS.find((w) => w.id === this.#v.wallpaper) ?? WALLPAPERS[0]).filter }
  get custom() { return this.#v.wallpaper === 'custom' && !!this.customUrl }

  #show(blob) { if (this.customUrl) URL.revokeObjectURL(this.customUrl); this.customUrl = blob ? URL.createObjectURL(blob) : null }
  async restore() { const b = await loadWallpaper(); if (b) this.#show(b); else if (this.#v.wallpaper === 'custom') this.set({ wallpaper: 'blue' }) }
  async importImage(file) {
    const blob = await shrink(file)
    await saveWallpaper(blob)
    this.#show(blob)
    this.set({ wallpaper: 'custom' })
  }
  async removeImage() {
    await deleteWallpaper()
    this.#show(null)
    if (this.#v.wallpaper === 'custom') this.set({ wallpaper: 'blue' })
  }

  set(patch) {
    this.#v = { ...this.#v, ...patch }
    localStorage.setItem(KEY, JSON.stringify(this.#v))
    this.apply()
  }
  reset() { this.set({ ...DEFAULTS }) }
  apply() {
    const c = (ACCENTS.find((a) => a.id === this.#v.accent) ?? ACCENTS[0]).color
    const s = document.documentElement.style
    s.setProperty('--accent', c)
    s.setProperty('--dock-icon', `${this.#v.dock}px`)
  }
}

function load() {
  try {
    const p = JSON.parse(localStorage.getItem(KEY) ?? '{}')
    const dock = Number(p.dock)
    return {
      accent: ACCENTS.some((a) => a.id === p.accent) ? p.accent : DEFAULTS.accent,
      wallpaper: p.wallpaper === 'custom' || WALLPAPERS.some((w) => w.id === p.wallpaper) ? p.wallpaper : DEFAULTS.wallpaper,
      dock: dock >= DOCK_MIN && dock <= DOCK_MAX ? dock : DOCK_DEFAULT,
      magnify: p.magnify !== false,
    }
  } catch { return { ...DEFAULTS } }
}

export const prefs = new Prefs()
prefs.apply()
prefs.restore()
