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
