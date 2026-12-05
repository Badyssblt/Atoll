// Logique pure de l'app Partages réseau (le serveur revérifie tout).

export const SHARE_RE = /^[A-Za-z0-9][A-Za-z0-9_-]{0,30}$/
export const USER_RE = /^[a-z][a-z0-9_-]{0,30}$/

/** Nom de partage proposé pour un dossier : son nom, sans caractères que SMB n'aime pas. */
export function suggestName(path) {
  const base = (path || '').split('/').filter(Boolean).at(-1) ?? ''
  return base.normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[^A-Za-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 31)
}

/** Erreur de formulaire de partage, ou '' si tout est bon. */
export function validateShare(f) {
  if (!f.path) return 'Choisis le dossier à partager.'
  if (!SHARE_RE.test(f.name)) return 'Nom du partage : lettres, chiffres, - et _ (31 caractères au plus).'
  if (!f.guest && !f.users.length) return 'Choisis au moins un compte, ou ouvre le partage aux invités.'
  return ''
}

export function validateUser(name, password) {
  if (!USER_RE.test(name)) return 'Nom de compte : lettres minuscules, chiffres, - et _ (commence par une lettre).'
  if (password.length < 8) return 'Mot de passe : 8 caractères au moins.'
  return ''
}

export function accessText(s) {
  if (s.guest) return 'Tout le monde, lecture seule'
  return `${s.users.join(', ')} · ${s.writable ? 'lecture et écriture' : 'lecture seule'}`
}

export const STATES = {
  running: { label: 'En marche', tone: 'ok' },
  stopped: { label: 'Arrêté', tone: 'bad' },
  absent: { label: 'Aucun partage actif', tone: 'off' },
  unknown: { label: 'Docker injoignable', tone: 'bad' },
}
