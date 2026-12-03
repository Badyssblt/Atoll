import { runAction, errorMessage, VERBS } from './api.js'

class ServicesStore {
  services = $state([])
  totals = $state(null)
  error = $state(null)
  live = $state(false)
  loaded = $state(false)
  readOnly = $state(false)
  pending = $state({}) // nom → action en cours
  toasts = $state([])
  history = $state([]) // dernières notifications, pour le centre de notifications du panneau
  #es = null

  apply(snap) {
    if (snap.services?.length || !snap.error) this.services = snap.services
    this.totals = snap.totals ?? this.totals
    this.error = snap.error
    this.loaded = true
  }

  async start() {
    try {
      const [r, c] = await Promise.all([fetch('/api/services'), fetch('/api/config')])
      if (c.ok) this.readOnly = (await c.json()).read_only
      if (r.ok) this.apply(await r.json())
      else this.error = 'docker_unreachable'
    } catch {
      this.error = 'api_unreachable'
    }
    this.loaded = true
    this.#es = new EventSource('/api/services/stream')
    this.#es.onopen = () => (this.live = true)
    this.#es.onerror = () => (this.live = false)
    this.#es.onmessage = (e) => this.apply(JSON.parse(e.data))
  }

  stop() {
    this.#es?.close()
  }

  toast(text, tone = 'ok') {
    const id = crypto.randomUUID()
    this.toasts = [...this.toasts, { id, text, tone }]
    this.history = [{ id, text, tone, at: new Date() }, ...this.history].slice(0, 20)
    setTimeout(() => (this.toasts = this.toasts.filter((t) => t.id !== id)), tone === 'ok' ? 4000 : 8000)
  }

  async run(name, action, confirm = false) {
    if (this.pending[name]) return
    this.pending[name] = action
    try {
      const svc = await runAction(name, action, confirm)
      this.services = this.services.map((s) => (s.name === name ? svc : s))
      this.toast(`${name} ${VERBS[action].done}`)
    } catch (e) {
      this.toast(`${name} : ${errorMessage(e)}`, 'err')
    } finally {
      delete this.pending[name]
    }
  }
}

export const store = new ServicesStore()
