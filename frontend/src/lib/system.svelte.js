import { subscribe } from './live.js'
class SystemStore {
  data = $state(null)
  live = $state(false)
  failed = $state(false)
  #es = null

  async start() {
    try {
      const r = await fetch('/api/system')
      if (r.ok) this.data = await r.json()
      else if (r.status !== 503) this.failed = true
    } catch {
      this.failed = true
    }
    this.#es = subscribe('system', (d) => (this.data = d), (up) => { this.live = up; if (up) this.failed = false })
  }

  stop() {
    this.#es?.()
    this.#es = null
  }
}

export const system = new SystemStore()
