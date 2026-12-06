const nf1 = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 1, minimumFractionDigits: 1 })
const nf0 = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 0 })

export function formatMemory(bytes) {
  if (bytes == null) return '—'
  const mo = bytes / 1024 ** 2
  if (mo >= 1024) return `${nf1.format(mo / 1024)} Go`
  return `${nf0.format(mo)} Mo`
}

export function formatCpu(cpu) {
  return cpu == null ? '—' : `${nf1.format(cpu)} %`
}

export function usage(s) {
  return `${formatCpu(s.cpu)} · ${formatMemory(s.memory)}`
}

export const STATUS = {
  running: { label: 'En marche', tone: 'ok' },
  restarted: { label: 'Redémarré', tone: 'warn' },
  warning: { label: 'À surveiller', tone: 'warn' },
  stopped: { label: 'Arrêté', tone: 'off' },
}

export function filterServices(services, { group = 'Tous', query = '' }) {
  const q = query.trim().toLowerCase()
  return services.filter(
    (s) =>
      (group === 'Tous' || s.group === group) &&
      (!q || s.name.toLowerCase().includes(q) || s.description.toLowerCase().includes(q)),
  )
}

export function groupsOf(services) {
  return ['Tous', ...new Set(services.map((s) => s.group))]
}

export function byGroup(services) {
  const map = new Map()
  for (const s of services) map.set(s.group, [...(map.get(s.group) ?? []), s])
  return [...map]
}

// ---------- moniteur ----------

/** Débit en octets par seconde → « 1,2 Mo/s » (ko, Mo, Go). */
export function formatRate(bps) {
  if (bps == null) return '—'
  if (bps >= 1024 ** 3) return `${nf1.format(bps / 1024 ** 3)} Go/s`
  if (bps >= 1024 ** 2) return `${nf1.format(bps / 1024 ** 2)} Mo/s`
  if (bps >= 1024) return `${nf0.format(bps / 1024)} ko/s`
  return `${nf0.format(bps)} o/s`
}

export function formatBytes(bytes) {
  if (bytes == null) return '—'
  const go = bytes / 1024 ** 3
  if (go >= 1000) return `${nf1.format(go / 1024)} To`
  if (go >= 100) return `${nf0.format(go)} Go`
  if (go >= 1) return `${nf1.format(go)} Go`
  return formatMemory(bytes)
}

export function formatPercent(v) {
  return v == null ? '—' : `${nf0.format(v)} %`
}

export function formatDuration(seconds) {
  if (seconds == null) return '—'
  const d = Math.floor(seconds / 86400)
  if (d >= 1) return `${d} jour${d > 1 ? 's' : ''}`
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  return h ? `${h} h ${String(m).padStart(2, '0')}` : `${m} min`
}

export const formatTemp = (c) => (c == null ? '—' : `${nf0.format(c)} °C`)

export function tempTone(c) {
  if (c == null) return 'off'
  return c >= 80 ? 'hot' : c >= 70 ? 'warn' : 'ok'
}

export function diskTone(percent) {
  if (percent == null) return 'off'
  return percent >= 95 ? 'hot' : percent >= 85 ? 'warn' : 'ok'
}

// Points d'une courbe SVG (largeur w, hauteur h) ; les valeurs manquantes coupent la courbe.
export function sparkPath(values, w, h, max = 100) {
  if (values.length < 2) return ''
  const step = w / (values.length - 1)
  let d = '', pen = false
  values.forEach((v, i) => {
    if (v == null) { pen = false; return }
    const y = h - (Math.min(Math.max(v, 0), max) / max) * h
    d += `${pen ? 'L' : 'M'}${(i * step).toFixed(1)} ${y.toFixed(1)}`
    pen = true
  })
  return d
}

// Taille d'un fichier : octets, Ko, puis Mo/Go/To.
export function formatSize(bytes) {
  if (bytes == null) return '—'
  if (bytes < 1024) return `${nf0.format(bytes)} o`
  if (bytes < 1024 ** 2) return `${nf0.format(bytes / 1024)} Ko`
  return formatBytes(bytes)
}
