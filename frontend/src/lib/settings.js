// Logique pure des réglages et de l'assistant de première connexion (testée sans navigateur).

export const MIN_PASSWORD = 10

/** Erreur de saisie du compte administrateur, ou '' si valide. */
export function validateAccount({ code, username, password, confirm }) {
  if (!code.trim()) return 'Saisis le code d’installation affiché par l’installateur.'
  if (!/^[a-z0-9][a-z0-9._-]{0,31}$/.test(username.trim().toLowerCase())) return 'Identifiant : 1 à 32 caractères (lettres, chiffres, . _ -).'
  if (password.length < MIN_PASSWORD) return `Mot de passe : ${MIN_PASSWORD} caractères au minimum.`
  if (password !== confirm) return 'Les deux mots de passe ne sont pas identiques.'
  return ''
}

/** Force indicative d'un mot de passe : 0 (faible) à 3 (bonne). Seulement un repère visuel. */
export function strength(pw) {
  let n = 0
  if (pw.length >= MIN_PASSWORD) n++
  if (pw.length >= 14) n++
  if (/[a-z]/.test(pw) && /[A-Z0-9]/.test(pw) && /[^A-Za-z0-9]|\d/.test(pw)) n++
  return n
}
export const STRENGTH_LABEL = ['Trop court', 'Correct', 'Bon', 'Très bon']

/** Fuseaux proposés : ceux du navigateur, avec le sien en tête. */
export function timezones() {
  const mine = Intl.DateTimeFormat().resolvedOptions().timeZone
  let all = []
  try { all = Intl.supportedValuesOf('timeZone') } catch { /* navigateur ancien */ }
  if (!all.includes(mine)) all = [mine, ...all]
  return { mine, all }
}

/** Lignes à ajouter côté hôte pour brancher le hook de permission de Claude Code. */
export function hookSnippet(origin, token, installDir = '/opt/atoll') {
  const env = `export HOMELAB_UI_URL=${origin.replace(/\/$/, '')}\nexport HOMELAB_UI_TOKEN=${token}`
  const json = JSON.stringify({ hooks: { PermissionRequest: [{ hooks: [{ type: 'command', timeout: 580, command: `python3 ${installDir}/hook/homelab_permission_hook.py` }] }] } }, null, 2)
  return { env, json }
}

/** Volets de Réglages (barre latérale et recherche globale). `words` : mots-clés de la recherche. */
export const SETTINGS_PANES = [
  { id: 'general', label: 'Général', icon: 'gear', words: 'serveur version système fuseau horaire date heure alimentation redémarrer éteindre à propos' },
  { id: 'appearance', label: 'Apparence', icon: 'image', words: 'thème clair sombre automatique couleur accent fond écran image' },
  { id: 'desktop', label: 'Bureau et Dock', icon: 'layers', words: 'dock taille icônes loupe widgets agrandissement' },
  { id: 'notifications', label: 'Notifications', icon: 'bell', words: 'push téléphone pwa alertes appareil permission claude' },
  { id: 'network', label: 'Réseau', icon: 'link', words: 'tailscale tailnet dns vpn adresses' },
  { id: 'lan', label: 'Réseau local', icon: 'pulse', words: 'ports ouverts écoute appareils wake on lan réveil débit speedtest pare-feu ufw règles firewall' },
  { id: 'security', label: 'Sécurité', icon: 'shield', words: 'compte mot de passe double authentification appareils connexion' },
  { id: 'storage', label: 'Stockage', icon: 'save', words: 'disque corbeille espace écriture volume' },
  { id: 'updates', label: 'Mises à jour', icon: 'download', words: 'atoll système apt redémarrage version' },
  { id: 'claude', label: 'Claude Code', icon: 'chat', words: 'permissions hook jeton settings' },
]
