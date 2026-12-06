import { wm } from './wm.svelte.js'
import { appUrl, embeddable } from './apps.js'

/** Ouvre une app installée dans une fenêtre d'Atoll (nouvel onglet si le navigateur ne permet pas de l'encadrer). */
export function openApp(a) {
  const href = appUrl(a)
  // frame_port : même app via le relais d'encadrement (frame_proxy.py), qui retire X-Frame-Options et frame-ancestors
  const url = a.frame_port ? `http://${location.hostname}:${a.frame_port}/` : href
  if (embeddable(url)) wm.open('webapp', { url, href, title: a.name }, `webapp:${a.id}`)
  else window.open(href, '_blank', 'noopener')
}

/** Ouvre la page « Gérer » d'une app installée dans le Centre d'apps ; then = 'uninstall' ouvre directement la confirmation. */
export const manageApp = (id, then = null) => wm.open('store', { manage: id, then, at: Date.now() })

class StoreState {
  apps = $state([])
  enabled = $state(false)
  loaded = $state(false)
  error = $state('')
  dataRoot = $state('')
  check = $state({ state: 'idle', step: null, at: null, error: null })   // recherche de mises à jour
  #timer = null

  async refresh() {
    try {
      const r = await fetch('/api/store')
      if (!r.ok) throw new Error(r.status === 503 ? 'Docker ne répond pas.' : "Le centre d'apps ne répond pas.")
      const d = await r.json()
      this.apps = d.apps
      this.enabled = d.enabled
      this.dataRoot = d.data_root
      this.check = d.check ?? this.check
      this.error = ''
    } catch (e) {
      this.error = e.message === 'Failed to fetch' ? 'Le serveur Atoll ne répond pas.' : e.message
    }
    this.loaded = true
    // Pendant une installation, on relit l'avancement toutes les 2 secondes.
    clearTimeout(this.#timer)
    if (this.check.state === 'running' || this.apps.some((a) => a.job?.state === 'installing' || a.job?.state === 'updating')) this.#timer = setTimeout(() => this.refresh(), 2000)
  }

  async post(id, action, body) {
    const r = await fetch(`/api/store/${encodeURIComponent(id)}/${action}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    })
    const j = await r.json().catch(() => ({}))
    await this.refresh()
    if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Requête refusée par le serveur.')
    return j
  }

  /** Réglages modifiables d'une app installée (variables choisies : réservées à l'administrateur). */
  async config(id) {
    const r = await fetch(`/api/store/${encodeURIComponent(id)}/config`)
    if (!r.ok) throw new Error('Réglages illisibles.')
    return r.json()
  }

  async saveConfig(id, ports, env) {
    const r = await fetch(`/api/store/${encodeURIComponent(id)}/config`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ports, env, confirm: true }),
    })
    const j = await r.json().catch(() => ({}))
    await this.refresh()
    if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Requête refusée par le serveur.')
  }

  /** Ajoute une app personnalisée (modèle validé par le serveur) ; renvoie son identifiant. */
  async addCustom(payload) {
    const r = await fetch('/api/store/custom', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })
    const j = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Modèle refusé par le serveur.')
    await this.refresh()
    return j.id
  }

  async removeCustom(id) {
    const r = await fetch(`/api/store/custom/${encodeURIComponent(id)}`, { method: 'DELETE', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ confirm: true }) })
    const j = await r.json().catch(() => ({}))
    await this.refresh()
    if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Requête refusée par le serveur.')
  }

  /** Lance la recherche de mises à jour : le serveur télécharge les images des apps installées et compare. */
  async checkUpdates() {
    const r = await fetch('/api/store/check-updates', { method: 'POST' })
    const j = await r.json().catch(() => ({}))
    await this.refresh()
    if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Requête refusée par le serveur.')
  }

  get outdated() { return this.apps.filter((a) => a.installed && a.update) }
  get installed() { return this.apps.filter((a) => a.installed) }
}

export const appStore = new StoreState()
