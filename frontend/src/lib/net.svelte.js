// État du panneau « Réseau local » (API /api/net, voir netctl.py).
class NetState {
  loaded = $state(false)
  available = $state(false)
  readOnly = $state(false)
  state = $state({})
  speed = $state([])
  busy = $state('')   // action en cours : scan, wake, speedtest, firewall
  error = $state('')

  #apply(d) {
    this.available = d.available; this.readOnly = d.read_only; this.state = d.state ?? {}; this.speed = d.speed ?? []
  }

  async #call(path, method, body, busy) {
    this.busy = busy; this.error = ''
    try {
      const r = await fetch(`/api/net${path}`, { method, headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
      const j = await r.json().catch(() => ({}))
      if (r.status === 403 && method === 'GET') return null
      if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Requête refusée par le serveur.')
      if (j.available !== undefined) this.#apply(j)
      return j
    } catch (e) {
      this.error = e.message === 'Failed to fetch' ? 'Le serveur Atoll ne répond pas.' : e.message
      return null
    } finally { this.busy = ''; this.loaded = true }
  }

  load() { return this.#call('', 'GET', null, '') }
  scan() { return this.#call('/scan', 'POST', null, 'scan') }
  wake(mac) { return this.#call('/wake', 'POST', { mac }, 'wake') }
  speedtest() { return this.#call('/speedtest', 'POST', null, 'speedtest') }
  firewall(body) { return this.#call('/firewall', 'POST', { ...body, confirm: true }, 'firewall') }
}

export const net = new NetState()
