// Un seul EventSource (/api/live) pour tous les flux permanents : les navigateurs limitent à 6 les connexions
// HTTP/1.1 par serveur, et trois flux par onglet bloquaient tout le reste dès le deuxième onglet.
let es = null
const listeners = new Set() // [nom, fonction]
const states = new Set()

function open() {
  es = new EventSource('/api/live')
  es.onopen = () => states.forEach((f) => f(true))
  es.onerror = () => states.forEach((f) => f(false))
  for (const [name, fn] of listeners) es.addEventListener(name, fn)
}

/** S'abonne à un flux nommé ; renvoie la fonction de désabonnement. `onstate(true|false)` suit la connexion. */
export function subscribe(name, onmsg, onstate) {
  const entry = [name, (e) => onmsg(JSON.parse(e.data))]
  listeners.add(entry)
  states.add(onstate)
  if (es) es.addEventListener(name, entry[1])
  else open()
  if (es.readyState === 1) onstate(true)
  return () => {
    es?.removeEventListener(name, entry[1])
    listeners.delete(entry)
    states.delete(onstate)
    if (!listeners.size) { es?.close(); es = null }
  }
}

/** Rouvre le flux : le serveur choisit les flux selon la session (connexion, déconnexion). */
export function reconnect() {
  if (!es) return
  es.close()
  open()
}
