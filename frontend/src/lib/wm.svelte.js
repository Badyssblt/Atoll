import { APPS, LAUNCHABLE, clampRect, place, PANEL_H, taskAction, topWindow } from './wm.js'

const KEY = 'homelab.windows.v1'
const PINS = 'homelab.pinned.v1'

class WindowManager {
  windows = $state([]) // { id, app, props, x, y, w, h, z, min, max }
  vw = $state(innerWidth)
  vh = $state(innerHeight)
  pinned = $state(LAUNCHABLE)
  #peek = null // fenêtres cachées par « Afficher le bureau »
  #z = 1

  constructor() {
    try {
      const saved = JSON.parse(localStorage.getItem(KEY) ?? '[]')
      this.windows = saved.filter((w) => APPS[w.app]).map((w) => ({ ...w, ...clampRect(w, this.vw, this.vh) }))
      this.#z = Math.max(1, ...this.windows.map((w) => w.z)) + 1
    } catch { this.windows = [] }
    try {
      const p = JSON.parse(localStorage.getItem(PINS) ?? 'null')
      if (Array.isArray(p)) this.pinned = p.filter((k) => LAUNCHABLE.includes(k))
    } catch { /* garder l'ordre par défaut */ }
    addEventListener('resize', () => {
      this.vw = innerWidth
      this.vh = innerHeight
    })
    const deep = location.hash.replace(/^#\/?/, '')
    if (APPS[deep] && !APPS[deep].hidden) this.open(deep)
  }

  get focused() { return topWindow(this.windows) }
  get mobile() { return this.vw < 768 }
  get(id) { return this.windows.find((w) => w.id === id) }

  save() {
    localStorage.setItem(KEY, JSON.stringify(this.windows.filter((w) => !APPS[w.app].hidden)))
  }

  open(app, props = {}, id = app) {
    const win = this.get(id)
    if (win) {
      win.min = false
      win.props = props
      this.focus(id)
      return
    }
    const a = APPS[app]
    const rect = place(this.windows, a.w, a.h, this.vw, this.vh)
    this.windows.push({ id, app, props, ...rect, z: this.#z++, min: false, max: false })
    this.save()
  }

  focus(id) {
    const win = this.get(id)
    if (!win) return
    if (win.z !== this.#z - 1) win.z = this.#z++
    win.min = false
    this.save()
  }

  close(id) {
    this.windows = this.windows.filter((w) => w.id !== id)
    this.save()
  }

  minimize(id) {
    const win = this.get(id)
    if (win) { win.min = true; this.save() }
  }

  toggleMax(id) {
    const win = this.get(id)
    if (win) { win.max = !win.max; this.focus(id) }
  }

  setRect(id, rect) {
    const win = this.get(id)
    if (win) Object.assign(win, clampRect({ ...win, ...rect }, this.vw, this.vh))
  }

  /** Clic sur une app dans le panneau ou sur le bureau. */
  activate(app, fromPanel = true) {
    const win = this.get(app)
    const act = fromPanel ? taskAction(win, this.focused?.id) : win ? 'focus' : 'open'
    if (act === 'open') this.open(app)
    else if (act === 'minimize') this.minimize(app)
    else this.focus(app)
  }

  togglePin(app) {
    this.pinned = this.pinned.includes(app) ? this.pinned.filter((k) => k !== app) : [...this.pinned, app]
    localStorage.setItem(PINS, JSON.stringify(this.pinned))
  }

  movePin(app, to) {
    const list = this.pinned.filter((k) => k !== app)
    list.splice(Math.max(0, Math.min(to, list.length)), 0, app)
    this.pinned = list
    localStorage.setItem(PINS, JSON.stringify(this.pinned))
  }

  /** « Afficher le bureau » : réduit tout, puis restaure les mêmes fenêtres au clic suivant. */
  toggleDesktop() {
    const shown = this.windows.filter((w) => !w.min)
    if (shown.length) {
      this.#peek = shown.map((w) => w.id)
      for (const w of shown) w.min = true
    } else if (this.#peek) {
      for (const w of this.windows) if (this.#peek.includes(w.id)) w.min = false
      this.#peek = null
    }
    this.save()
  }

  get desktopShown() { return this.windows.length > 0 && this.windows.every((w) => w.min) }

  home() {
    for (const w of this.windows) w.min = true
    this.save()
  }

  get workArea() { return { w: this.vw, h: this.vh - PANEL_H } }
}

export const wm = new WindowManager()
