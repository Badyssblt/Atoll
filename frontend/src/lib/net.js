// Réseau local (ports, appareils, débit, pare-feu) : fonctions pures. Le service de l'hôte et le serveur revérifient tout (netctl.py).
export const SCOPES = { local: 'Cette machine', tailnet: 'Tailscale', all: 'Réseau et Internet' }

/** Une ligne par programme, port et protocole (IPv4 et IPv6 fusionnés) ; l'accès le plus large l'emporte. Tri par port. */
export function groupPorts(ports) {
  const rank = { local: 0, tailnet: 1, all: 2 }
  const by = new Map()
  for (const p of ports ?? []) {
    const k = `${p.proto}/${p.port}/${p.process}`
    const cur = by.get(k)
    if (!cur) by.set(k, { ...p })
    else if (rank[p.scope] > rank[cur.scope]) { cur.scope = p.scope; cur.addr = p.addr }
  }
  return [...by.values()].sort((a, b) => a.port - b.port || a.proto.localeCompare(b.proto))
}

export const openToNetwork = (ports) => groupPorts(ports).filter((p) => p.scope === 'all')

/** Formulaire « Ajouter une règle » → corps de la requête, ou { error }. */
export function parseRule(f) {
  const port = Number(f.port)
  if (!Number.isInteger(port) || port < 1 || port > 65535) return { error: 'Port entre 1 et 65535' }
  const source = (f.source ?? '').trim()
  if (source && !/^[0-9a-fA-F:.]{2,45}(\/\d{1,3})?$/.test(source)) return { error: 'Source : une adresse IP ou un réseau comme 192.168.1.0/24' }
  return { body: { action: f.action === 'deny' ? 'deny' : 'allow', port, proto: f.proto === 'udp' ? 'udp' : 'tcp', source } }
}

/** Règle qui laisse passer Tailscale : la retirer couperait l'accès à Atoll (le serveur la protège aussi). */
export const isTailscaleRule = (r) => /tailscale0/.test(r?.to ?? '')

export const ruleText = (r) => `${r.to} ${r.action.toLowerCase()} ${r.source === 'Anywhere' ? 'depuis partout' : `depuis ${r.source}`}`

export const mbit = (n) => (n >= 100 ? Math.round(n) : Number(n).toFixed(1)).toString().replace('.', ',')

export const macOk = (m) => /^[0-9a-f]{2}(:[0-9a-f]{2}){5}$/i.test(m ?? '')
