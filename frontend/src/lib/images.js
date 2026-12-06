export const SHOT_TYPES = ['image/png', 'image/jpeg', 'image/gif', 'image/webp']
export const MAX_SHOTS = 6
const MAX_SIDE = 1568      // au-delà, Claude réduit l'image de toute façon
const KEEP_BYTES = 1_000_000

/** Taille réduite pour tenir dans un carré de `max` pixels, sans agrandir. */
export function fitSize(w, h, max = MAX_SIDE) {
  const k = Math.min(1, max / Math.max(w, h))
  return [Math.round(w * k), Math.round(h * k)]
}

const toBase64 = (blob) => new Promise((ok, ko) => {
  const r = new FileReader()
  r.onload = () => ok(String(r.result).split(',')[1])
  r.onerror = ko
  r.readAsDataURL(blob)
})

/**
 * Fichier image → { url, media_type, data } prêt à envoyer. Une petite image reste telle quelle ;
 * une grande est réduite (1568 px) et recompressée en JPEG pour ne pas envoyer des Mo pour rien.
 */
export async function toShot(file) {
  if (!SHOT_TYPES.includes(file.type)) return null
  let blob = file
  if (file.size > KEEP_BYTES && file.type !== 'image/gif') {
    const bmp = await createImageBitmap(file)
    const [w, h] = fitSize(bmp.width, bmp.height)
    const canvas = document.createElement('canvas')
    canvas.width = w
    canvas.height = h
    canvas.getContext('2d').drawImage(bmp, 0, 0, w, h)
    blob = (await new Promise((ok) => canvas.toBlob(ok, 'image/jpeg', 0.9))) ?? file
  }
  return { url: URL.createObjectURL(blob), media_type: blob.type, data: await toBase64(blob) }
}
