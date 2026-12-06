class TraefikState {
  loaded = $state(false)
  enabled = $state(false)
  installed = $state(false)
  domain = $state('')
  services = $state([])
  https = $state({ on: false, expires: '', ca: false })
  error = $state('')

  async refresh() {
    try {
      const r = await fetch('/api/traefik')
      if (!r.ok) throw new Error(r.status === 503 ? 'Docker ne répond pas.' : 'Traefik : le serveur ne répond pas.')
      const d = await r.json()
      Object.assign(this, { enabled: d.enabled, installed: d.installed, domain: d.domain, services: d.services, https: d.https ?? this.https, error: '' })
    } catch (e) {
      this.error = e.message === 'Failed to fetch' ? 'Le serveur Atoll ne répond pas.' : e.message
    }
    this.loaded = true
  }

  async #put(path, body) {
    const r = await fetch(`/api/traefik/${path}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    const j = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Requête refusée par le serveur.')
    await this.refresh()
  }

  /** Vérifie domaine, Traefik, DNS et adresses côté serveur ; renvoie { steps, addresses }. */
  async check() {
    const r = await fetch('/api/traefik/check')
    if (!r.ok) throw new Error(r.status === 503 ? 'Docker ne répond pas.' : 'La vérification a échoué.')
    return r.json()
  }

  setHttps(on) { return this.#put('https', { on }) }
  setDomain(domain) { return this.#put('domain', { domain }) }
  saveRoutes(payload) { return this.#put('routes', payload) }
}

export const traefik = new TraefikState()
