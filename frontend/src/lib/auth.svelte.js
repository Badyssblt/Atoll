class Session {
  enabled = $state(false) // la connexion est-elle configurée côté serveur ?
  setup = $state(false)   // aucun administrateur : l'assistant de première connexion doit s'afficher
  user = $state(null)
  role = $state('guest')
  loaded = $state(false)
  oidc = $state(false)    // la connexion avec Authentik est-elle activée ?

  get admin() { return this.role === 'admin' }

  async refresh() {
    try {
      const r = await fetch('/api/auth/me')
      if (r.ok) Object.assign(this, await r.json())
    } catch { /* hors ligne : on garde l'état connu */ }
    this.loaded = true
  }

  async login(username, password, code = '') {
    const r = await fetch('/api/auth/login', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username, password, code }),
    })
    const j = await r.json().catch(() => ({}))
    if (j.detail === 'code_required') throw Object.assign(new Error('Entre le code de ton application d\'authentification.'), { needsCode: true })
    if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Connexion impossible.')
    await this.refresh()
  }

  async createAdmin(code, username, password) {
    const r = await fetch('/api/auth/setup', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code, username, password }),
    })
    const j = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Création impossible.')
    await this.refresh()
  }

  async logout() {
    await fetch('/api/auth/logout', { method: 'POST' }).catch(() => {})
    await this.refresh()
  }
}

export const session = new Session()
