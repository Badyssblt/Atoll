import { describe, expect, it } from 'vitest'
import { actionsOf, isOn, stateOf } from './hostsvc.js'

const svc = (state, extra = {}) => ({ name: 'unity-editor', state, missing: false, ...extra })

describe('services de l\'hôte', () => {
  it('traduit les états systemd', () => {
    expect(stateOf(svc('active'))).toEqual({ label: 'En marche', tone: 'ok' })
    expect(stateOf(svc('inactive')).tone).toBe('off')
    expect(stateOf(svc('failed')).tone).toBe('bad')
    expect(stateOf(svc('inactive', { missing: true })).label).toBe('Introuvable')
    expect(stateOf(svc('bizarre')).label).toBe('bizarre')
  })
  it('propose les bonnes actions', () => {
    expect(actionsOf(svc('inactive'))).toEqual(['start'])
    expect(actionsOf(svc('failed'))).toEqual(['start'])
    expect(actionsOf(svc('active'))).toEqual(['restart', 'stop'])
    expect(actionsOf(svc('activating'))).toEqual([])  // pas d'ordre pendant une transition
    expect(actionsOf(svc('inactive', { missing: true }))).toEqual([])
    expect(isOn(svc('active'))).toBe(true)
  })
})
