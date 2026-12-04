class TailnetState {
  loaded = $state(false)
  enabled = $state(false)
  canEnable = $state(false)
  devices = $state([])
  domain = $state('')
  serverIp = $state('')
  dnsApplied = $state(false)
  error = $state('')

  async refresh() {
    try {
      const r = await fetch('/api/tailnet')
      if (r.status === 403) { Object.assign(this, { enabled: false, canEnable: false, devices: [], error: '' }); this.loaded = true; return }
      if (!r.ok) throw new Error('Tailnet : le serveur ne répond pas.')
      const d = await r.json()
      Object.assign(this, { enabled: d.enabled, canEnable: d.can_enable, devices: d.devices ?? [], domain: d.domain, serverIp: d.server_ip,
        dnsApplied: !!d.dns_applied, error: d.error ?? '' })
    } catch (e) {
      this.error = e.message === 'Failed to fetch' ? 'Le serveur Atoll ne répond pas.' : e.message
    }
    this.loaded = true
  }

  async call(method, path, body) {
    const r = await fetch(`/api/tailnet/${path}`, { method, headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
    const j = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Requête refusée par le serveur.')
    await this.refresh()
    return j
  }

  enable(apiKey) { return this.call('PUT', 'access', { enabled: true, api_key: apiKey, accept_risk: true }) }
  disable() { return this.call('PUT', 'access', { enabled: false }) }
  authorize(id) { return this.call('POST', `devices/${encodeURIComponent(id)}/authorize`) }
  remove(id) { return this.call('POST', `devices/${encodeURIComponent(id)}/remove`, { confirm: true }) }
  applyDns() { return this.call('POST', 'dns/apply') }
  removeDns() { return this.call('POST', 'dns/remove') }
  async checkDns() {
    const r = await fetch('/api/tailnet/dns/check')
    const j = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Test impossible.')
    return j
  }
}

export const tailnet = new TailnetState()
