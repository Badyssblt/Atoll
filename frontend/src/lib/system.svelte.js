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
    this.#es = new EventSource('/api/system/stream')
    this.#es.onopen = () => { this.live = true; this.failed = false }
    this.#es.onerror = () => (this.live = false)
    this.#es.onmessage = (e) => (this.data = JSON.parse(e.data))
  }

  stop() {
    this.#es?.close()
  }
}

export const system = new SystemStore()
