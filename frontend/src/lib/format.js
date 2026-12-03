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
