class OffsiteStore {
  data = $state(null) // { available, read_only, state, problem } ; null : invité ou pas encore lu
  #timer = null

  async load() {
    try {
      const r = await fetch('/api/offsite')
      this.data = r.ok ? await r.json() : null
    } catch { /* hors ligne : on garde la dernière lecture */ }
    clearTimeout(this.#timer)
    if (this.data?.state?.running) this.#timer = setTimeout(() => this.load(), 10000) // suit la copie en cours
  }

  async save(body) {
    const r = await fetch('/api/offsite/config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    const j = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Enregistrement refusé.')
    await this.load()
    clearTimeout(this.#timer)
    this.#timer = setTimeout(() => this.load(), 3000) // la première copie démarre juste après
  }

  async run() {
    const r = await fetch('/api/offsite/run', { method: 'POST' })
    const j = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Lancement impossible.')
    if (this.data?.state) this.data = { ...this.data, state: { ...this.data.state, running: true } } // le service met un instant à répondre
    clearTimeout(this.#timer)
    this.#timer = setTimeout(() => this.load(), 3000)
  }
}

export const offsite = new OffsiteStore()
