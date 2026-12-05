// Compte : affichage des appareils connectés et de la clé de double authentification.

/** « Firefox sur Windows », d'après l'en-tête User-Agent (approximatif, juste pour reconnaître l'appareil). */
export function deviceName(ua = '') {
  const browser = /Edg\//.test(ua) ? 'Edge' : /Firefox\//.test(ua) ? 'Firefox' : /Chrome\//.test(ua) ? 'Chrome' : /Safari\//.test(ua) ? 'Safari' : 'Navigateur'
  const os = /Windows/.test(ua) ? 'Windows' : /iPhone|iPad/.test(ua) ? 'iOS' : /Android/.test(ua) ? 'Android' : /Mac OS X/.test(ua) ? 'macOS' : /Linux/.test(ua) ? 'Linux' : ''
  return os ? `${browser} sur ${os}` : browser
}

/** Clé par groupes de 4 caractères, plus facile à recopier. */
export const groupSecret = (s) => s.replace(/(.{4})/g, '$1 ').trim()
