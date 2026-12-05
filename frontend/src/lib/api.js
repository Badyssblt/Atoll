export class ApiError extends Error {
  constructor(status, detail) {
    super(detail)
    this.status = status
  }
}

const MESSAGES = {
  403: "Action refusée (connexion administrateur requise, service protégé ou mode lecture seule).",
  404: 'Service introuvable.',
  502: "Docker n'a pas répondu à l'action.",
}

export function errorMessage(err) {
  return MESSAGES[err.status] ?? "L'action a échoué."
}

export async function runAction(name, action, confirm = false, fetcher = fetch) {
  const r = await fetcher(`/api/services/${encodeURIComponent(name)}/${action}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirm }),
  })
  const body = await r.json().catch(() => ({}))
  if (!r.ok) throw new ApiError(r.status, body.detail ?? '')
  return body
}

export const needsConfirmation = (action) => action === 'stop' || action === 'restart'

export const VERBS = {
  start: { title: 'Démarrer', done: 'démarré' },
  stop: { title: 'Arrêter', done: 'arrêté' },
  restart: { title: 'Redémarrer', done: 'redémarré' },
}

const ANSI = /\x1b\[[0-9;]*[A-Za-z]/g
export const stripAnsi = (s) => s.replace(ANSI, '')
