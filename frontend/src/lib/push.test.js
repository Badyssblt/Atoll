import { describe, expect, it } from 'vitest'
import { blocker, keyBytes, pushError } from './push.js'

describe('push', () => {
  it('décode une clé base64url sans remplissage', () => {
    expect([...keyBytes('-_8')]).toEqual([0xfb, 0xff])
    expect(keyBytes('A'.repeat(87)).length).toBe(65)
  })

  it('explique ce qui manque', () => {
    const nav = (ua, sw = false) => ({ userAgent: ua, ...(sw ? { serviceWorker: {} } : {}) })
    expect(blocker({ isSecureContext: false, navigator: nav('') })).toMatch(/https/)
    expect(blocker({ isSecureContext: true, navigator: nav('iPhone') })).toMatch(/écran d’accueil/)
    expect(blocker({ isSecureContext: true, navigator: nav('Chrome', true), PushManager: {} })).toBe('')
  })

  it("traduit « push service error » de Chrome", () => {
    expect(pushError({ name: 'AbortError', message: 'Registration failed - push service error' })).toMatch(/services Google/)
    expect(pushError(new Error('autre'))).toBe('autre')
  })
})
