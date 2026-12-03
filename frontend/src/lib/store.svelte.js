class ServicesStore {
  services = $state([])
  totals = $state(null)
  error = $state(null)
  live = $state(false)
  loaded = $state(false)
  #es = null

  apply(snap) {
    if (snap.services?.length || !snap.error) this.services = snap.services
    this.totals = snap.totals ?? this.totals
    this.error = snap.error
    this.loaded = true
  }

  async start() {
    try {
      const r = await fetch('/api/services')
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
}

export const store = new ServicesStore()
