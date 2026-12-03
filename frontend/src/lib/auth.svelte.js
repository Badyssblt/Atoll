class Session {
  enabled = $state(false) // la connexion est-elle configurée côté serveur ?
  user = $state(null)
  role = $state('guest')
  loaded = $state(false)

  get admin() { return this.role === 'admin' }

  async refresh() {
    try {
      const r = await fetch('/api/auth/me')
      if (r.ok) Object.assign(this, await r.json())
    } catch { /* hors ligne : on garde l'état connu */ }
    this.loaded = true
  }

  async login(username, password) {
    const r = await fetch('/api/auth/login', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username, password }),
    })
    const j = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Connexion impossible.')
    await this.refresh()
  }

  async logout() {
    await fetch('/api/auth/logout', { method: 'POST' }).catch(() => {})
    await this.refresh()
  }
}

export const session = new Session()
