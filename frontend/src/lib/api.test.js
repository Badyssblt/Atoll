import { describe, it, expect, vi } from 'vitest'
import { runAction, needsConfirmation, errorMessage, ApiError, stripAnsi, VERBS } from './api.js'

const fake = (status, body) => vi.fn(async () => ({ ok: status < 400, status, json: async () => body }))

describe('runAction', () => {
  it('envoie un POST avec confirmation', async () => {
    const f = fake(200, { name: 'forgejo' })
    await runAction('forgejo', 'stop', true, f)
    const [url, opts] = f.mock.calls[0]
    expect(url).toBe('/api/services/forgejo/stop')
    expect(opts.method).toBe('POST')
    expect(JSON.parse(opts.body)).toEqual({ confirm: true })
  })
  it('encode le nom', async () => {
    const f = fake(200, {})
    await runAction('a/b', 'start', false, f)
    expect(f.mock.calls[0][0]).toBe('/api/services/a%2Fb/start')
  })
  it('lève ApiError avec le statut', async () => {
    await expect(runAction('x', 'stop', false, fake(409, { detail: 'confirmation_required' }))).rejects.toMatchObject({ status: 409 })
  })
})

describe('règles', () => {
  it('stop et redémarrage demandent confirmation, pas démarrer', () => {
    expect(needsConfirmation('stop')).toBe(true)
    expect(needsConfirmation('restart')).toBe(true)
    expect(needsConfirmation('start')).toBe(false)
  })
  it('messages en français', () => {
    expect(errorMessage(new ApiError(403, ''))).toMatch(/protégé/)
    expect(errorMessage(new ApiError(500, ''))).toMatch(/échoué/)
    expect(VERBS.stop.done).toBe('arrêté')
  })
  it('retire les codes ANSI', () => expect(stripAnsi('\x1b[31mErreur\x1b[0m ok')).toBe('Erreur ok'))
})
