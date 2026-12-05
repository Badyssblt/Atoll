import { describe, expect, it } from 'vitest'
import { canEmbed, startOrder, viewUrl } from './unity.js'

const svc = (name, state, extra = {}) => ({ name, state, missing: false, ...extra })

describe('app Unity', () => {
  it('démarre l\'écran avant Unity, sans toucher à ce qui tourne déjà', () => {
    const all = [svc('unity-editor', 'inactive'), svc('novnc', 'active'), svc('x11vnc', 'inactive'), svc('openbox', 'active')]
    expect(startOrder(all)).toEqual(['x11vnc', 'unity-editor'])
    expect(startOrder([svc('unity-editor', 'failed')])).toEqual(['unity-editor'])  // « en échec » repart
  })
  it('saute les services que le serveur ne déclare pas ou qui sont introuvables', () => {
    expect(startOrder([svc('unity-editor', 'inactive'), svc('novnc', 'inactive', { missing: true })])).toEqual(['unity-editor'])
    expect(startOrder([])).toEqual([])
  })
  it('construit l\'adresse de noVNC', () => {
    expect(viewUrl('100.64.0.1')).toMatch(/^http:\/\/100\.64\.0\.1:6080\/vnc\.html\?autoconnect=1&resize=scale/)
    expect(canEmbed('http:')).toBe(true)
    expect(canEmbed('https:')).toBe(false)
  })
})
