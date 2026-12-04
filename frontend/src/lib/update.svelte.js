import { subscribe } from './live.js'
import { card, outcome, DISMISS_KEY } from './update.js'
import { session } from './auth.svelte.js'
import { store } from './store.svelte.js'

// Mises à jour d'Atoll : la nouvelle version arrive en direct par le flux partagé (/api/live, événement « update »),
// ainsi que la progression d'une mise à jour lancée ici ou depuis un autre appareil.
class UpdateStore {
  info = $state(null)
  asking = $state(false)     // confirmation demandée (bouton de la carte ou de Réglages)
  busy = $state(false)       // demande en cours d'envoi
  updating = $state(false)   // mise à jour lancée depuis cet onglet
  dismissed = $state(localStorage.getItem(DISMISS_KEY) ?? '')
  live = $state(false)
  #from = null               // version d'Atoll au lancement de la mise à jour
  #es = null

  get card() {
    return card({ info: this.info, dismissed: this.dismissed, asking: this.asking, running: this.updating,
                  allowed: !session.enabled || session.admin })
  }

  async #load() {
    try {
      const r = await fetch('/api/system')
      if (r.ok) this.apply(await r.json())
    } catch { /* le flux ci-dessous réessaie tout seul */ }
  }

  async start() {
    await this.#load()
    this.#es = subscribe('update', (d) => this.apply(d), (up) => {
      this.live = up
      if (up && this.#from != null) this.#load() // Atoll vient de redémarrer : on relit tout de suite la version
    })
  }

  stop() {
    this.#es?.()
    this.#es = null
  }

  apply(d) {
    this.info = { ...this.info, ...d }
    if (d.update_state === 'running' && this.#from == null) this.#from = d.version // lancée ailleurs : on suit quand même
    if (this.#from == null) return
    const o = outcome(this.info, this.#from)
    if (o === 'running') return
    this.#from = null
    this.updating = false
    if (o === 'done') {
      store.toast(`Atoll est à jour (${this.info.version}). L'interface se recharge…`)
      setTimeout(() => location.reload(), 1500) // la nouvelle version de l'interface vient avec l'image
    } else {
      store.toast('La mise à jour d\'Atoll a échoué. Détails sur le serveur : /run/atoll/update.log', 'err')
    }
  }

  ask() { this.dismissed = ''; this.asking = true }

  later() {
    this.asking = false
    this.dismissed = this.info?.latest ?? ''
    localStorage.setItem(DISMISS_KEY, this.dismissed)
  }

  async install() {
    this.busy = true
    try {
      const r = await fetch('/api/system/update', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ confirm: true }) })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Mise à jour refusée par le serveur.')
      this.#from = this.info.version
      this.updating = true
      this.asking = false
    } catch (e) {
      store.toast(e.message, 'err')
    } finally {
      this.busy = false
    }
  }
}

export const update = new UpdateStore()
