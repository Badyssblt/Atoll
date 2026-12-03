import { formatSize } from './format.js'

export const crumbs = (path, root = 'Partage') => {
  const parts = path ? path.split('/') : []
  return [{ name: root, path: '' }, ...parts.map((name, i) => ({ name, path: parts.slice(0, i + 1).join('/') }))]
}

export const join = (dir, name) => (dir ? `${dir}/${name}` : name)

export const contentUrl = (path, download = false) =>
  `/api/files/content?path=${encodeURIComponent(path)}${download ? '&download=1' : ''}`

export function entryKind(e) {
  if (e.dir) return 'dir'
  return e.preview ?? 'file'
}

export const KIND_LABEL = { dir: 'Dossier', image: 'Image', text: 'Texte', file: 'Fichier' }

export function formatDate(iso, now = new Date()) {
  const d = new Date(iso)
  const sameYear = d.getFullYear() === now.getFullYear()
  return d.toLocaleDateString('fr-FR', { day: 'numeric', month: 'short', ...(sameYear ? {} : { year: 'numeric' }) })
}

export const entryMeta = (e) => (e.dir ? 'Dossier' : formatSize(e.size))

export const UPLOAD_ERRORS = {
  400: 'Nom de fichier invalide.',
  403: 'Envoi désactivé ou dossier interdit.',
  413: 'Fichier trop gros.',
}

// Envoi d'un fichier avec progression. `XHR` est injectable pour les tests.
export function uploadFile(dir, file, onProgress, XHR = XMLHttpRequest) {
  return new Promise((resolve, reject) => {
    const x = new XHR()
    x.open('PUT', `/api/files/upload?path=${encodeURIComponent(dir)}&name=${encodeURIComponent(file.name)}`)
    x.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total)
    x.onload = () => {
      if (x.status >= 200 && x.status < 300) resolve(JSON.parse(x.responseText))
      else reject(new Error(UPLOAD_ERRORS[x.status] ?? "L'envoi a échoué."))
    }
    x.onerror = () => reject(new Error('Connexion perdue pendant l’envoi.'))
    x.send(file)
  })
}

/** Appel JSON qui renvoie le message du serveur en cas d'erreur (409 « confirmation_required » compris). */
export async function postJson(url, body) {
  const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  const j = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Opération refusée par le serveur.')
  return j
}

export const extOf = (name) => (name.includes('.') && !name.startsWith('.') ? name.split('.').pop().toLowerCase() : '')

export const SORTS = { name: 'Nom', modified: 'Date de modification', size: 'Taille', kind: 'Type' }

/** Tri façon Finder : les dossiers d'abord, puis la clé choisie (nom en départage). */
export function sortEntries(entries, key = 'name', asc = true) {
  const cmp = (a, b) => a.name.localeCompare(b.name, 'fr', { numeric: true, sensitivity: 'base' })
  const by = {
    name: cmp,
    modified: (a, b) => new Date(a.modified) - new Date(b.modified) || cmp(a, b),
    size: (a, b) => (a.size ?? 0) - (b.size ?? 0) || cmp(a, b),
    kind: (a, b) => extOf(a.name).localeCompare(extOf(b.name)) || cmp(a, b),
  }[key] ?? cmp
  return [...entries].sort((a, b) => (b.dir ? 1 : 0) - (a.dir ? 1 : 0) || (asc ? by(a, b) : by(b, a)))
}

export const filterEntries = (entries, q) => {
  const s = q.trim().toLocaleLowerCase('fr')
  return s ? entries.filter((e) => e.name.toLocaleLowerCase('fr').includes(s)) : entries
}

/** Premier nom libre « base », « base 2 », « base 3 »… (l'extension éventuelle reste à la fin). */
export function freeName(names, base, ext = '') {
  const taken = new Set(names)
  if (!taken.has(base + ext)) return base + ext
  for (let i = 2; ; i++) if (!taken.has(`${base} ${i}${ext}`)) return `${base} ${i}${ext}`
}

export const isZip = (e) => !e.dir && extOf(e.name) === 'zip'
export const zipUrl = (path) => `/api/files/download-zip?path=${encodeURIComponent(path)}`
