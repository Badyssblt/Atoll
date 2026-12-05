// Fond d'écran importé : l'image réduite est gardée dans IndexedDB, donc propre à ce navigateur (rien n'est envoyé au serveur).
const DB = 'atoll', STORE = 'kv', KEY = 'wallpaper'
const MAX_SIDE = 2560

const open = () => new Promise((ok, ko) => {
  const r = indexedDB.open(DB, 1)
  r.onupgradeneeded = () => r.result.createObjectStore(STORE)
  r.onsuccess = () => ok(r.result)
  r.onerror = () => ko(r.error)
})
const run = async (mode, fn) => {
  const db = await open()
  return new Promise((ok, ko) => {
    const req = fn(db.transaction(STORE, mode).objectStore(STORE))
    req.onsuccess = () => ok(req.result)
    req.onerror = () => ko(req.error)
  })
}
export const loadWallpaper = () => run('readonly', (s) => s.get(KEY)).catch(() => null)
export const saveWallpaper = (blob) => run('readwrite', (s) => s.put(blob, KEY))
export const deleteWallpaper = () => run('readwrite', (s) => s.delete(KEY)).catch(() => {})

/** Réduit une image à 2560 px de côté au plus et la recompresse en JPEG (un fond d'écran n'a pas besoin de plus). */
export async function shrink(file) {
  if (!file.type.startsWith('image/')) throw new Error('Ce fichier n’est pas une image.')
  const bmp = await createImageBitmap(file).catch(() => { throw new Error('Image illisible.') })
  const k = Math.min(1, MAX_SIDE / Math.max(bmp.width, bmp.height))
  const c = document.createElement('canvas')
  c.width = Math.round(bmp.width * k)
  c.height = Math.round(bmp.height * k)
  c.getContext('2d').drawImage(bmp, 0, 0, c.width, c.height)
  bmp.close()
  return new Promise((ok, ko) => c.toBlob((b) => (b ? ok(b) : ko(new Error('Conversion impossible.'))), 'image/jpeg', 0.88))
}
