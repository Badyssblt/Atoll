export const MAX_EVENTS = 400

/** Ajoute des événements sans doublon (même id) et borne la liste. */
export function mergeEvents(list, incoming) {
  const seen = new Set(list.map((e) => e.id))
  const fresh = incoming.filter((e) => !seen.has(e.id))
  return fresh.length ? [...list, ...fresh].slice(-MAX_EVENTS) : list
}

/** Fichiers lus / modifiés, commandes et tests d'une conversation. */
export function summarize(events) {
  const read = new Set()
  const changed = new Set()
  const tests = new Map() // tool_use_id → résultat (null tant qu'il n'est pas revenu)
  let commands = 0
  for (const e of events) {
    if (e.kind === 'tool') {
      if (e.category === 'read') read.add(e.target)
      else if (e.category === 'edit' || e.category === 'write') changed.add(e.target)
      else if (e.category === 'command') {
        commands++
        if (e.test) tests.set(e.tool_use_id, null)
      }
    } else if (e.kind === 'result' && tests.has(e.tool_use_id)) tests.set(e.tool_use_id, e.ok)
  }
  const done = [...tests.values()].filter((v) => v !== null)
  return {
    read: [...read], changed: [...changed], commands,
    tests: { runs: tests.size, failed: done.filter((v) => !v).length, last: done.at(-1) ?? null },
  }
}

export const baseName = (p) => (p || '').split(/[\\/]/).filter(Boolean).at(-1) ?? ''

const TONES = { auto: 'ok', acceptEdits: 'info', plan: 'info', default: 'off', dontAsk: 'warn', bypassPermissions: 'danger' }
export const modeTone = (mode) => TONES[mode] ?? 'off'

export function ago(iso, now = Date.now()) {
  const t = Date.parse(iso)
  if (Number.isNaN(t)) return ''
  const s = Math.max(0, Math.round((now - t) / 1000))
  if (s < 60) return "à l'instant"
  if (s < 3600) return `il y a ${Math.floor(s / 60)} min`
  if (s < 86400) return `il y a ${Math.floor(s / 3600)} h`
  return `il y a ${Math.floor(s / 86400)} j`
}

export const TOOL_LABELS = {
  read: 'Lit', search: 'Cherche', edit: 'Modifie', write: 'Écrit', command: 'Exécute', other: 'Outil',
}
