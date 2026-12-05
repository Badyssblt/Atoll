import { describe, expect, it } from 'vitest'
import { canAct, headline, securityCount, sortedPackages } from './apt.js'

const pkgs = [{ name: 'htop', security: false }, { name: 'openssl', security: true }, { name: 'curl', security: true }]

describe('mises à jour du système', () => {
  it('résume l\'état', () => {
    expect(headline(null).tone).toBe('off')
    expect(headline({ state: 'unknown' }).text).toMatch(/Pas encore vérifié/)
    expect(headline({ state: 'running', action: 'upgrade' }).text).toBe('Installation en cours…')
    expect(headline({ state: 'failed', action: 'check' }).tone).toBe('bad')
    expect(headline({ state: 'done', upgradable: [] })).toEqual({ text: 'Le système est à jour', tone: 'ok' })
    expect(headline({ state: 'done', upgradable: [pkgs[0]] }).text).toBe('1 mise à jour disponible')
    expect(headline({ state: 'done', upgradable: pkgs }).text).toBe('3 mises à jour disponibles dont 2 de sécurité')
  })
  it('met la sécurité en premier', () => {
    expect(securityCount({ upgradable: pkgs })).toBe(2)
    expect(sortedPackages({ upgradable: pkgs }).map((p) => p.name)).toEqual(['curl', 'openssl', 'htop'])
  })
  it('n\'autorise une action que si rien ne tourne', () => {
    expect(canAct({ available: true, read_only: false, state: 'done' })).toBe(true)
    expect(canAct({ available: true, read_only: false, state: 'running' })).toBe(false)
    expect(canAct({ available: false, read_only: false, state: 'done' })).toBe(false)
    expect(canAct({ available: true, read_only: true, state: 'unknown' })).toBe(false)
    expect(canAct(null)).toBe(false)
  })
})
