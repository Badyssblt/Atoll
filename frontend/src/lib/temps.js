// Capteurs de température regroupés par composant, avec des noms lisibles (relevés : snapshot.temperatures + snapshot.gpus, voir monitor.py).

const CPU = ['coretemp', 'k10temp', 'zenpower', 'cpu_thermal', 'x86_pkg_temp']
const HEAD = /^(package id \d+|tctl|tdie|cpu)$/i // sonde de l'ensemble du processeur

/** Nom lisible d'un capteur à l'intérieur de son groupe. */
function itemLabel(kind, label, n, chip) {
  const core = /^core (\d+)$/i.exec(label)
  if (kind === 'cpu') return core ? `Cœur ${core[1]}` : HEAD.test(label) ? 'Ensemble du processeur' : label
  if (kind === 'ssd') return label.replace(/^sensor (\d+)$/i, 'Capteur $1')
  return label === chip ? `Zone ${n}` : label // capteur sans étiquette : le nom de la puce ne dit rien
}

function kindOf(chip) {
  const c = chip.toLowerCase()
  if (CPU.includes(c)) return 'cpu'
  if (c === 'nvme' || c === 'drivetemp') return 'ssd'
  if (c === 'nvidia' || c === 'amdgpu' || c === 'nouveau' || c === 'radeon') return 'gpu'
  if (c.startsWith('iwlwifi') || c.startsWith('ath') || c.startsWith('mt76') || c.startsWith('rtw')) return 'wifi'
  if (c === 'acpitz' || c === 'thermal') return 'board'
  return 'other'
}

const TITLE = { cpu: 'Processeur', ssd: 'SSD', gpu: 'Carte graphique', wifi: 'Carte Wi-Fi', board: 'Carte mère et châssis', other: '' }
const ORDER = ['cpu', 'gpu', 'ssd', 'board', 'wifi', 'other']

/**
 * [{ id, title, value, items: [{ label, value }] }] : `value` = température du composant (sonde d'ensemble, sinon la plus chaude),
 * `items` = le détail à déplier (cœurs, capteurs d'un SSD…), vide si le composant n'a qu'une valeur.
 */
export function groupTemps(temps = [], gpus = []) {
  const groups = new Map()
  const add = (kind, chip, label, value, hw = chip) => {
    const id = kind === 'other' || kind === 'ssd' || kind === 'wifi' ? `${kind}:${hw}` : kind
    if (!groups.has(id)) groups.set(id, { id, kind, chip, rows: [] })
    groups.get(id).rows.push({ label, value })
  }
  for (const t of temps) add(kindOf(t.chip), t.chip, t.label, t.value, t.hw)
  for (const g of gpus) if (g.temperature != null) add('gpu', 'nvidia', g.name || 'GPU', g.temperature)

  const ssds = [...groups.values()].filter((g) => g.kind === 'ssd').length
  const out = []
  for (const g of groups.values()) {
    const head = g.rows.find((r) => HEAD.test(r.label) || /^composite$/i.test(r.label))
    const value = head ? head.value : Math.max(...g.rows.map((r) => r.value))
    const rest = g.rows.filter((r) => r !== head)
    const base = TITLE[g.kind] || g.chip
    const ssdNo = g.kind === 'ssd' && ssds > 1 ? ` ${[...groups.values()].filter((x) => x.kind === 'ssd').indexOf(g) + 1}` : ''
    const title = g.kind === 'gpu' && g.chip === 'nvidia' ? `${base} — ${g.rows[0].label}` : base + ssdNo
    const items = g.kind === 'gpu' && g.chip === 'nvidia' ? [] : rest.map((r, i) => ({ label: itemLabel(g.kind, r.label, i + 1, g.chip), value: r.value }))
    out.push({ id: g.id, title, value, items: items.length > 1 || (items.length === 1 && head) ? items : [], kind: g.kind })
  }
  return out.sort((a, b) => ORDER.indexOf(a.kind) - ORDER.indexOf(b.kind))
}
