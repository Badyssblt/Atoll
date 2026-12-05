// App Stockage : carte de l'espace occupé (façon WinDirStat) et disques.

/** Treemap « squarifié » (Bruls et al.) : aire proportionnelle à la taille, rectangles proches du carré. `items` triés du plus gros au plus petit. */
export function treemap(items, w, h) {
  const total = items.reduce((s, i) => s + Math.max(0, i.size), 0)
  if (!total || w <= 0 || h <= 0) return []
  const scale = (w * h) / total
  const out = []
  let x = 0, y = 0
  const sum = (row) => row.reduce((s, e) => s + e.area, 0)
  const worst = (row, side) => {
    const s = sum(row), max = Math.max(...row.map((e) => e.area)), min = Math.min(...row.map((e) => e.area))
    return Math.max((side * side * max) / (s * s), (s * s) / (side * side * min))
  }
  const layout = (row) => {
    const s = sum(row)
    if (w >= h) { // une colonne à gauche
      const cw = s / h
      let cy = y
      for (const e of row) { out.push({ item: e.item, x, y: cy, w: cw, h: e.area / cw }); cy += e.area / cw }
      x += cw; w -= cw
    } else { // une ligne en haut
      const rh = s / w
      let cx = x
      for (const e of row) { out.push({ item: e.item, x: cx, y, w: e.area / rh, h: rh }); cx += e.area / rh }
      y += rh; h -= rh
    }
  }
  let row = []
  for (const item of items) {
    if (item.size <= 0) continue
    const e = { item, area: item.size * scale }
    const side = Math.min(w, h)
    if (!row.length || worst([...row, e], side) <= worst(row, side)) row.push(e)
    else { layout(row); row = [e] }
  }
  if (row.length) layout(row)
  return out
}

const KINDS = {
  video: ['mkv', 'mp4', 'avi', 'mov', 'webm', 'm4v', 'ts', 'wmv'],
  image: ['jpg', 'jpeg', 'png', 'gif', 'webp', 'heic', 'raw', 'cr2', 'nef', 'tif', 'tiff', 'psd', 'exr'],
  audio: ['mp3', 'flac', 'wav', 'ogg', 'm4a', 'aac', 'opus'],
  archive: ['zip', 'tar', 'gz', 'tgz', '7z', 'rar', 'xz', 'zst', 'iso', 'img', 'qcow2', 'vmdk', 'bak'],
  doc: ['pdf', 'doc', 'docx', 'odt', 'xls', 'xlsx', 'ppt', 'pptx', 'txt', 'md', 'epub', 'cbz'],
  code: ['js', 'ts', 'py', 'c', 'cpp', 'h', 'cs', 'java', 'go', 'rs', 'json', 'db', 'sqlite', 'log', 'so', 'dll', 'bin', 'asset', 'unity'],
}
/** Catégorie d'un élément pour la couleur de sa tuile. */
export function kindOf(entry) {
  if (entry.dir) return 'dir'
  const ext = entry.name.includes('.') ? entry.name.split('.').pop().toLowerCase() : ''
  return Object.keys(KINDS).find((k) => KINDS[k].includes(ext)) ?? 'other'
}

export const KIND_LABELS = { dir: 'Dossier', video: 'Vidéo', image: 'Image', audio: 'Audio', archive: 'Archive / image disque', doc: 'Document', code: 'Code / données', other: 'Autre' }

/** Fil d'Ariane d'un chemin relatif (« a/b/c » → [{ name, path }]). */
export function crumbsOf(path, rootName) {
  const parts = path ? path.split('/') : []
  return [{ name: rootName, path: '' }, ...parts.map((p, i) => ({ name: p, path: parts.slice(0, i + 1).join('/') }))]
}
