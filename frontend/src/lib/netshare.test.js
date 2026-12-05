import { describe, expect, it } from 'vitest'
import { accessText, suggestName, validateShare, validateUser } from './netshare.js'

describe('partages réseau', () => {
  it('propose un nom propre à partir du dossier', () => {
    expect(suggestName('/srv/partage/Mes Photos été')).toBe('Mes-Photos-ete')
    expect(suggestName('/')).toBe('')
  })
  it('valide le formulaire de partage', () => {
    const ok = { path: '/srv/a', name: 'photos', guest: false, users: ['alice'] }
    expect(validateShare(ok)).toBe('')
    expect(validateShare({ ...ok, path: '' })).toMatch(/dossier/)
    expect(validateShare({ ...ok, name: 'a b' })).toMatch(/Nom/)
    expect(validateShare({ ...ok, users: [] })).toMatch(/compte/)
    expect(validateShare({ ...ok, users: [], guest: true })).toBe('')
  })
  it('valide un compte', () => {
    expect(validateUser('alice', 'motdepasse')).toBe('')
    expect(validateUser('Alice', 'motdepasse')).toMatch(/minuscules/)
    expect(validateUser('alice', 'court')).toMatch(/8/)
  })
  it('résume l\'accès', () => {
    expect(accessText({ guest: true, users: [], writable: false })).toMatch(/lecture seule/)
    expect(accessText({ guest: false, users: ['a', 'b'], writable: true })).toBe('a, b · lecture et écriture')
  })
})
