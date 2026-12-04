import { describe, it, expect } from 'vitest'
import { validKey, seen } from './tailnet.js'

describe('tailnet', () => {
  it('reconnaît une clé Tailscale', () => {
    expect(validKey(' tskey-api-abcdefgh1234 ')).toBe(true)
    for (const k of ['', 'abc', 'tskey-', 'tskey-a b c d e f', null]) expect(validKey(k)).toBe(false)
  })
  it('décrit la dernière connexion', () => {
    const now = Date.parse('2026-12-04T12:00:00Z')
    expect(seen('2026-12-04T11:58:00Z', now)).toBe('en ligne')
    expect(seen('2026-12-04T11:30:00Z', now)).toBe('vu il y a 30 min')
    expect(seen('2026-12-04T09:00:00Z', now)).toBe('vu il y a 3 h')
    expect(seen('2026-12-01T12:00:00Z', now)).toBe('vu il y a 3 j')
    expect(seen('', now)).toBe('jamais vu')
  })
})
