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

import { formatBytes, formatPercent, formatDuration, formatTemp, tempTone, diskTone, sparkPath } from './format.js'

describe('moniteur', () => {
  it('octets', () => {
    expect(formatBytes(16 * 1024 ** 3)).toBe('16,0 Go')
    expect(formatBytes(190 * 1024 ** 3)).toBe('190 Go')
    expect(formatBytes(2 * 1024 ** 4)).toBe('2,0 To')
    expect(formatBytes(512 * 1024 ** 2)).toBe('512 Mo')
    expect(formatBytes(null)).toBe('—')
  })
  it('pourcentage et température', () => {
    expect(formatPercent(23.4).replace(/\s/g, ' ')).toBe('23 %')
    expect(formatPercent(null)).toBe('—')
    expect(formatTemp(61.6).replace(/\s/g, ' ')).toBe('62 °C')
  })
  it('durée', () => {
    expect(formatDuration(12 * 86400 + 5)).toBe('12 jours')
    expect(formatDuration(86400)).toBe('1 jour')
    expect(formatDuration(3 * 3600 + 5 * 60)).toBe('3 h 05')
    expect(formatDuration(8 * 60)).toBe('8 min')
  })
  it('seuils de température et de disque', () => {
    expect([tempTone(50), tempTone(70), tempTone(80), tempTone(null)]).toEqual(['ok', 'warn', 'hot', 'off'])
    expect([diskTone(60), diskTone(85), diskTone(95), diskTone(null)]).toEqual(['ok', 'warn', 'hot', 'off'])
  })
  it('courbe : coupe sur les valeurs manquantes', () => {
    expect(sparkPath([0, 100], 10, 10)).toBe('M0.0 10.0L10.0 0.0')
    expect(sparkPath([0, null, 100], 10, 10)).toBe('M0.0 10.0M10.0 0.0')
    expect(sparkPath([5], 10, 10)).toBe('')
  })
})

import { formatSize } from './format.js'
describe('taille de fichier', () => {
  it('octets, Ko, Mo', () => {
    expect(formatSize(0)).toBe('0 o')
    expect(formatSize(900).replace(/\s/g, ' ')).toBe('900 o')
    expect(formatSize(10800)).toBe('11 Ko')
    expect(formatSize(512 * 1024 ** 2)).toBe('512 Mo')
    expect(formatSize(null)).toBe('—')
  })
})
