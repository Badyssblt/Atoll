// État partagé des services de l'hôte : l'app Services s'en sert pour savoir s'il faut afficher le groupe « Serveur ».
class HostSvc {
  services = $state([])
  available = $state(false)
  readOnly = $state(false)
  pending = $state({})   // nom → true pendant un ordre

  async refresh() {
    try {
      const r = await fetch('/api/hostsvc')
      if (!r.ok) return
      const v = await r.json()
      this.available = v.available
      this.readOnly = v.read_only
      this.services = v.services
    } catch { /* hors ligne : on garde le dernier relevé */ }
  }

  /** Renvoie '' si l'ordre est passé, sinon le message d'erreur. */
  async run(name, action, confirm = false) {
    this.pending = { ...this.pending, [name]: true }
    try {
      const r = await fetch(`/api/hostsvc/${encodeURIComponent(name)}/${action}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ confirm }),
      })
      if (!r.ok) return (await r.json().catch(() => ({}))).detail ?? "L'action a échoué."
      return ''
    } catch { return 'Le serveur ne répond pas.' } finally {
      const { [name]: _, ...rest } = this.pending
      this.pending = rest
      await this.refresh()
    }
  }
}

export const hostsvc = new HostSvc()
