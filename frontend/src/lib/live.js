// Un seul EventSource (/api/live) pour tous les flux permanents : les navigateurs limitent à 6 les connexions
// HTTP/1.1 par serveur, et trois flux par onglet bloquaient tout le reste dès le deuxième onglet.
let es = null
const refs = new Set()
const states = new Set()

/** S'abonne à un flux nommé ; renvoie la fonction de désabonnement. `onstate(true|false)` suit la connexion. */
export function subscribe(name, onmsg, onstate) {
  if (!es) {
    es = new EventSource('/api/live')
    es.onopen = () => states.forEach((f) => f(true))
    es.onerror = () => states.forEach((f) => f(false))
  }
  const listener = (e) => onmsg(JSON.parse(e.data))
  es.addEventListener(name, listener)
  states.add(onstate)
  const token = {}
  refs.add(token)
  if (es.readyState === 1) onstate(true)
  return () => {
    es?.removeEventListener(name, listener)
    states.delete(onstate)
    refs.delete(token)
    if (!refs.size) { es?.close(); es = null }
  }
}
