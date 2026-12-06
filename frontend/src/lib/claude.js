export const MAX_EVENTS = 5000

/** Ajoute des événements sans doublon (même id) et borne la liste. */
export function mergeEvents(list, incoming) {
  const seen = new Set(list.map((e) => e.id))
  const fresh = incoming.filter((e) => !seen.has(e.id))
  return fresh.length ? [...list, ...fresh].slice(-MAX_EVENTS) : list
}

/** Ajoute en tête des événements plus anciens (chargés à la demande), sans doublon. */
export function prependEvents(list, older) {
  const seen = new Set(list.map((e) => e.id))
  return [...older.filter((e) => !seen.has(e.id)), ...list]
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

// ---------- liste des sessions (barre latérale façon Claude Desktop) ----------

const DAY = 86400000
const startOfDay = (t) => { const d = new Date(t); d.setHours(0, 0, 0, 0); return d.getTime() }

/** Libellé de groupe par date : Aujourd'hui, Hier, 7 derniers jours, Plus ancien. */
export function dayLabel(iso, now = Date.now()) {
  const t = Date.parse(iso)
  if (Number.isNaN(t)) return 'Plus ancien'
  const age = startOfDay(now) - startOfDay(t)
  if (age <= 0) return "Aujourd'hui"
  if (age <= DAY) return 'Hier'
  if (age <= 7 * DAY) return '7 derniers jours'
  return 'Plus ancien'
}

/**
 * Sessions filtrées par `query` (titre, dossier, branche, dernier message) puis groupées : par date ('date') ou par dossier ('project').
 * Renvoie [{ label, items }] ; l'ordre d'entrée (le plus récent d'abord) est conservé, les dossiers sont classés par activité récente.
 */
export function groupSessions(sessions, { by = 'date', query = '', now = Date.now(), running = new Map() } = {}) {
  const q = query.trim().toLowerCase()
  const kept = !q ? sessions : sessions.filter((s) =>
    [s.title, baseName(s.cwd), s.branch, s.preview].some((v) => (v || '').toLowerCase().includes(q)))
  const groups = new Map([['En cours', []]]) // sessions lancées par l'app ou actives dans un terminal, toujours en haut
  for (const s of kept) {
    const label = running.has(s.id) || s.active ? 'En cours'
      : by === 'project' ? baseName(s.cwd) || 'Sans dossier' : dayLabel(s.last_activity, now)
    if (!groups.has(label)) groups.set(label, [])
    groups.get(label).push(s)
  }
  return [...groups].filter(([, items]) => items.length).map(([label, items]) => ({ label, items }))
}

// ---------- modèle, tokens, tâches ----------

/** « claude-opus-5-5 » → « Opus 5.5 » ; un alias (« sonnet ») garde sa forme. */
export function modelName(id) {
  if (!id) return ''
  const m = /claude-(?:\d+-)?([a-z]+)-(\d+)(?:-(\d))?/.exec(id)
  if (!m) return id.charAt(0).toUpperCase() + id.slice(1)
  return `${m[1].charAt(0).toUpperCase()}${m[1].slice(1)} ${m[2]}${m[3] ? '.' + m[3] : ''}`
}

/** 950 → « 950 », 45 200 → « 45 k », 1 250 000 → « 1,3 M ». */
export function fmtTokens(n) {
  n = n || 0
  if (n < 1000) return String(n)
  if (n < 1e6) return `${n < 10000 ? (n / 1000).toFixed(1).replace('.', ',') : Math.round(n / 1000)} k`
  return `${(n / 1e6).toFixed(1).replace('.', ',')} M`
}

/** Fenêtre de contexte : 1 M pour les variantes [1m] (ou si on l'a déjà dépassée), sinon 200 k. */
export const contextLimit = (model, used = 0) => (/\[1m\]/.test(model || '') || used > 200000 ? 1e6 : 200000)

/** Dernière liste de tâches écrite par Claude (outil TodoWrite), ou null. */
export const latestTodos = (events) => events.findLast((e) => e.todos)?.todos ?? null

// ---------- conversation ----------

const PLURAL = (n, one, many) => `${n} ${n > 1 ? many : one}`
const TOOL_PHRASES = {
  read: (n) => `lit ${PLURAL(n, 'fichier', 'fichiers')}`,
  search: (n) => `cherche ${PLURAL(n, 'fois', 'fois')}`,
  edit: (n) => `modifie ${PLURAL(n, 'fichier', 'fichiers')}`,
  write: (n) => `écrit ${PLURAL(n, 'fichier', 'fichiers')}`,
  command: (n) => `exécute ${PLURAL(n, 'commande', 'commandes')}`,
  other: (n) => `${PLURAL(n, 'autre outil', 'autres outils')}`,
}

/** Résumé d'une série d'outils : « Lit 3 fichiers, exécute 1 commande ». */
export function toolsSummary(items) {
  const count = {}
  for (const t of items) count[t.category] = (count[t.category] || 0) + 1
  const text = Object.keys(TOOL_PHRASES).filter((k) => count[k]).map((k) => TOOL_PHRASES[k](count[k])).join(', ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/**
 * Événements → blocs d'affichage : messages (utilisateur / Claude) et séries d'outils repliées.
 * Les résultats réussis disparaissent ; un échec est rattaché à sa série (`failures`).
 */
export function groupEvents(events) {
  const blocks = []
  let run = null
  for (const e of events) {
    if (e.kind === 'user' || e.kind === 'assistant') {
      run = null
      blocks.push({ type: e.kind, id: e.id, text: e.text, ts: e.ts })
    } else if (e.kind === 'image') {
      run = null
      blocks.push({ type: 'image', id: e.id, uuid: e.uuid, index: e.index, sub: e.sub, tool: !!e.tool })
    } else if (e.kind === 'tool' && !e.todos) { // la liste de tâches a son propre panneau
      if (!run) blocks.push((run = { type: 'tools', id: e.id, items: [], failures: [] }))
      run.items.push(e)
    } else if (e.kind === 'result' && !e.ok && run) {
      const tool = run.items.find((t) => t.tool_use_id === e.tool_use_id)
      run.failures.push({ id: e.id, tool: tool?.target || tool?.tool || '', text: e.text })
    }
  }
  return blocks
}

// ---------- texte de Claude ----------

const esc = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')

function inline(s) {
  return esc(s)
    .replace(/`([^`\n]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
}

/** Markdown minimal et sûr (tout est échappé d'abord) : blocs de code, code en ligne, gras, titres, listes, paragraphes. */
export function renderMarkdown(text) {
  const out = []
  const lines = String(text ?? '').replace(/\r\n/g, '\n').split('\n')
  let i = 0
  let list = null // 'ul' | 'ol'
  const closeList = () => { if (list) { out.push(`</${list}>`); list = null } }
  while (i < lines.length) {
    const line = lines[i]
    if (/^```/.test(line)) {
      closeList()
      const code = []
      i++
      while (i < lines.length && !/^```/.test(lines[i])) code.push(lines[i++])
      i++
      out.push(`<pre><code>${esc(code.join('\n'))}</code></pre>`)
      continue
    }
    const li = /^\s*(?:([-*])|(\d+)[.)])\s+(.*)$/.exec(line)
    if (li) {
      const kind = li[1] ? 'ul' : 'ol'
      if (list !== kind) { closeList(); out.push(`<${kind}>`); list = kind }
      out.push(`<li>${inline(li[3])}</li>`)
    } else if (/^#{1,6}\s/.test(line)) {
      closeList()
      out.push(`<p class="h">${inline(line.replace(/^#{1,6}\s+/, ''))}</p>`)
    } else if (!line.trim()) {
      closeList()
    } else {
      closeList()
      const para = [line]
      while (i + 1 < lines.length && lines[i + 1].trim() && !/^(```|#{1,6}\s|\s*(?:[-*]|\d+[.)])\s)/.test(lines[i + 1])) para.push(lines[++i])
      out.push(`<p>${para.map(inline).join('<br>')}</p>`)
    }
    i++
  }
  closeList()
  return out.join('')
}
