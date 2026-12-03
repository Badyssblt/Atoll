import { describe, it, expect } from 'vitest'
import { formatMemory, formatCpu, usage, filterServices, groupsOf, byGroup } from './format.js'

const S = [
  { name: 'forgejo', description: 'Git', group: 'Dev' },
  { name: 'samba', description: 'Partage', group: 'Fichiers' },
  { name: 'gitea-mirror', description: 'Miroir', group: 'Dev' },
]

describe('format', () => {
  it('mémoire en Mo et Go avec virgule française', () => {
    expect(formatMemory(148 * 1024 ** 2)).toBe('148 Mo')
    expect(formatMemory(3.1 * 1024 ** 3)).toBe('3,1 Go')
    expect(formatMemory(null)).toBe('—')
  })
  it('CPU avec virgule', () => {
    expect(formatCpu(1.2)).toBe('1,2 %')
    expect(formatCpu(null)).toBe('—')
  })
  it('usage combiné', () => {
    expect(usage({ cpu: 1.2, memory: 148 * 1024 ** 2 }).replace(/\s/g, ' ')).toBe('1,2 % · 148 Mo')
    expect(usage({ cpu: null, memory: null })).toBe('— · —')
  })
})

describe('filtre', () => {
  it('par groupe', () => expect(filterServices(S, { group: 'Dev' })).toHaveLength(2))
  it('par texte, nom ou description', () => {
    expect(filterServices(S, { query: 'GIT' }).map((s) => s.name)).toEqual(['forgejo', 'gitea-mirror'])
    expect(filterServices(S, { query: 'partage' })).toHaveLength(1)
  })
  it('groupes et regroupement', () => {
    expect(groupsOf(S)).toEqual(['Tous', 'Dev', 'Fichiers'])
    expect(byGroup(S).map(([g, l]) => [g, l.length])).toEqual([['Dev', 2], ['Fichiers', 1]])
  })
})
