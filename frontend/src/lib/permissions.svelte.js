import { subscribe } from './live.js'
class PermissionStore {
  pending = $state([])
  recent = $state([])
  enabled = $state(true)
  readOnly = $state(false)
  live = $state(false)
  error = $state('')
  busy = $state({})
  #es = null // fonction de désabonnement du flux partagé

  #apply(d) {
    this.pending = d.pending
    this.recent = d.recent
  }

  async start() {
    try {
      const r = await fetch('/api/claude/permissions')
      if (r.ok) {
        const d = await r.json()
        this.#apply(d)
        this.enabled = d.enabled
        this.readOnly = d.read_only
      }
    } catch { /* le flux ci-dessous réessaie tout seul */ }
    this.#es = subscribe('permissions', (d) => this.#apply(d), (up) => (this.live = up))
  }

  stop() {
    this.#es?.()
    this.#es = null
  }

  async decide(id, behavior) {
    this.busy = { ...this.busy, [id]: true }
    this.error = ''
    try {
      const r = await fetch(`/api/claude/permissions/${encodeURIComponent(id)}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ behavior, message: behavior === 'deny' ? 'Refusé depuis homelab-ui' : '' }),
      })
      if (r.status === 404) this.error = 'Cette demande a expiré : Claude la repose dans le terminal.'
      else if (!r.ok) this.error = r.status === 403 ? 'Mode lecture seule.' : 'La décision n\'a pas pu être envoyée.'
    } catch {
      this.error = 'L\'API ne répond pas.'
    } finally {
      const { [id]: _, ...rest } = this.busy
      this.busy = rest
    }
  }
}

export const permissions = new PermissionStore()
