import { APPS, LAUNCHABLE, DESKS, clampRect, place, snapRect, topWindow } from './wm.js'

const KEY = 'homelab.windows.v1'
const PINS = 'homelab.pinned.v1'
const DESK = 'homelab.desk.v1'

class WindowManager {
  windows = $state([]) // { id, app, props, x, y, w, h, z, min, max, desk, snap, restore }
  desk = $state(0)     // bureau virtuel affiché
  preview = $state(null) // rectangle d'ancrage montré pendant un glissement
  vw = $state(innerWidth)
  vh = $state(innerHeight)
  pinned = $state(LAUNCHABLE)
  #peek = null // fenêtres cachées par « Afficher le bureau »
  #z = 1

  constructor() {
    try {
      const saved = JSON.parse(localStorage.getItem(KEY) ?? '[]')
      this.windows = saved.filter((w) => APPS[w.app]).map((w) => ({ ...w, desk: w.desk ?? 0, ...clampRect(w, this.vw, this.vh) }))
      this.#z = Math.max(1, ...this.windows.map((w) => w.z)) + 1
    } catch { this.windows = [] }
    this.desk = Math.min(DESKS - 1, Math.max(0, Number(localStorage.getItem(DESK)) || 0))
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

  get here() { return this.mobile ? this.windows : this.windows.filter((w) => w.desk === this.desk) }
  get focused() { return topWindow(this.here) }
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
    this.windows.push({ id, app, props, ...rect, z: this.#z++, min: false, max: false, desk: this.desk })
    this.save()
  }

  focus(id) {
    const win = this.get(id)
    if (!win) return
    if (win.desk !== this.desk) this.setDesk(win.desk) // la fenêtre est sur un autre bureau : on y va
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

  /** Active brièvement l'animation de taille/position (agrandir, restaurer) : jamais pendant un glissement. */
  animate(win) {
    win.anim = true
    setTimeout(() => { win.anim = false }, 340)
  }

  toggleMax(id) {
    const win = this.get(id)
    if (win) { this.animate(win); win.max = !win.max; this.focus(id) }
  }

  setRect(id, rect) {
    const win = this.get(id)
    if (win) Object.assign(win, clampRect({ ...win, ...rect }, this.vw, this.vh))
  }

  /** Clic dans le Dock : comme macOS, ouvre l'app ou la ramène (jamais de réduction). */
  activate(app) {
    if (this.get(app)) this.focus(app)
    else this.open(app)
  }

  setDesk(n) {
    this.desk = ((n % DESKS) + DESKS) % DESKS
    localStorage.setItem(DESK, String(this.desk))
  }

  /** Envoie une fenêtre sur un autre bureau (et la suit). */
  sendTo(id, n) {
    const win = this.get(id)
    if (!win) return
    win.desk = ((n % DESKS) + DESKS) % DESKS
    this.save()
    this.focus(id)
  }

  /** Alt+` : passe à la fenêtre la plus en retrait du bureau (appuis répétés = on les parcourt toutes). */
  cycle() {
    const list = [...this.here].sort((a, b) => a.z - b.z)
    if (list.length > 1) this.focus(list[0].id)
  }

  /** Ancre une fenêtre sur une moitié, un quart ou tout l'écran ; sa taille d'avant est gardée pour la décrocher. */
  snap(id, zone) {
    const win = this.get(id)
    if (!win) return
    this.animate(win)
    if (zone === 'max') { win.max = true; return }
    const rect = snapRect(zone, this.vw, this.vh)
    if (!rect) return
    if (!win.snap) win.restore = { x: win.x, y: win.y, w: win.w, h: win.h }
    win.snap = zone
    Object.assign(win, rect)
    this.save()
  }

  /** Décroche une fenêtre ancrée : retrouve sa taille d'avant, centrée sous le pointeur. */
  unsnap(win, pointerX) {
    const r = win.restore
    win.snap = null
    if (!r) return
    win.w = r.w
    win.h = r.h
    win.x = Math.round(pointerX - r.w / 2)
  }

  resetPins() {
    this.pinned = [...LAUNCHABLE]
    localStorage.removeItem(PINS)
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

}

export const wm = new WindowManager()
