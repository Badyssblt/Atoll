import { describe, it, expect } from 'vitest'
import { card, outcome } from './update.js'

const info = { version: '1.0.0', latest: '1.1.0', update_available: true, update_state: 'idle', update_target: null, power: true }

describe('carte de mise à jour', () => {
  it('propose la nouvelle version', () => expect(card({ info })).toEqual({ kind: 'offer', latest: '1.1.0', version: '1.0.0' }))
  it('ne dit rien sans mise à jour, sans données ou pour un invité', () => {
    expect(card({ info: { ...info, update_available: false } })).toBeNull()
    expect(card({ info: { ...info, update_available: null } })).toBeNull() // image « dev »
    expect(card({})).toBeNull()
    expect(card({ info, allowed: false })).toBeNull()
  })
  it('« plus tard » masque seulement cette version', () => {
    expect(card({ info, dismissed: '1.1.0' })).toBeNull()
    expect(card({ info: { ...info, latest: '1.2.0' }, dismissed: '1.1.0' })?.kind).toBe('offer')
  })
  it('le bouton de Réglages rouvre la carte même après « plus tard »', () =>
    expect(card({ info, dismissed: '1.1.0', asking: true })?.kind).toBe('ask'))
  it('montre la progression, y compris lancée depuis un autre appareil', () => {
    expect(card({ info: { ...info, update_state: 'running', update_target: '1.1.0' } })).toEqual({ kind: 'running', target: '1.1.0' })
    expect(card({ info, running: true })?.kind).toBe('running')
  })
  it('sans service de mise à jour sur le serveur : indique la commande à lancer', () => {
    expect(card({ info: { ...info, power: false } })?.kind).toBe('manual')
    expect(card({ info: { ...info, power: false }, dismissed: '1.1.0' })).toBeNull()
  })
})

describe('issue d’une mise à jour', () => {
  it('en cours tant que rien ne change', () => expect(outcome({ ...info, update_state: 'running' }, '1.0.0')).toBe('running'))
  it('terminée quand le serveur annonce une autre version ou l’état « done »', () => {
    expect(outcome({ ...info, version: '1.1.0', update_state: 'idle' }, '1.0.0')).toBe('done')
    expect(outcome({ ...info, update_state: 'done' }, '1.0.0')).toBe('done')
  })
  it('échouée', () => expect(outcome({ ...info, update_state: 'failed' }, '1.0.0')).toBe('failed'))
})
