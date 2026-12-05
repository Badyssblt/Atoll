// App Unity : l'éditeur tourne sur un écran virtuel du serveur (Xorg :1) que noVNC montre dans le navigateur.
import { isOn } from './hostsvc.js'

export const UNITY = 'unity-editor'
export const SCREEN = ['openbox', 'x11vnc', 'novnc']   // dans l'ordre : gestionnaire de fenêtres, serveur VNC, passerelle web
export const NOVNC_PORT = 6080

/** Adresse de noVNC : même machine qu'Atoll, port 6080, connexion automatique, image ajustée à la fenêtre. */
export const viewUrl = (hostname) => `http://${hostname}:${NOVNC_PORT}/vnc.html?autoconnect=1&resize=scale&reconnect=1&reconnect_delay=2000`

/** Une page https ne peut pas encadrer du http (contenu mixte) : dans ce cas on propose un onglet à part. */
export const canEmbed = (protocol) => protocol === 'http:'

/** Services à démarrer, dans l'ordre : l'écran d'abord, Unity ensuite ; ceux qui tournent déjà ou que le serveur ne déclare pas sont sautés. */
export function startOrder(services) {
  const by = new Map(services.map((s) => [s.name, s]))
  return [...SCREEN, UNITY].filter((n) => by.has(n) && !by.get(n).missing && !isOn(by.get(n)))
}
