import { describe, expect, it } from 'vitest'
import { formatAge, lastText, shownProcs } from './procs.js'

const P = [
  { pid: 1, name: 'init', cmd: '/sbin/init', user: 'root', cpu: 0, rss: 10, age: 900000, mine: false },
  { pid: 2, name: 'Unity', cmd: '/opt/Unity -x', user: 'badyss', cpu: 50, rss: 900, age: 60, mine: true },
  { pid: 3, name: 'node', cmd: 'node app.js', user: 'badyss', cpu: 5, rss: 2000, age: 5000, mine: true },
]

describe('shownProcs', () => {
  it('trie par processeur par défaut, par mémoire sur demande', () => {
    expect(shownProcs(P).map((p) => p.pid)).toEqual([2, 3, 1])
    expect(shownProcs(P, { sort: 'mem' }).map((p) => p.pid)).toEqual([3, 2, 1])
  })
  it('filtre par texte et par propriétaire', () => {
    expect(shownProcs(P, { query: 'UNITY' }).map((p) => p.pid)).toEqual([2])
    expect(shownProcs(P, { onlyMine: true }).map((p) => p.pid)).toEqual([2, 3])
    expect(shownProcs(P, { limit: 1 })).toHaveLength(1)
  })
})

it('formatAge', () => {
  expect(formatAge(40)).toBe('40 s')
  expect(formatAge(125)).toBe('2 min')
  expect(formatAge(7500)).toBe('2 h 05')
  expect(formatAge(200000)).toBe('2 j')
})

it('lastText', () => {
  expect(lastText({ running: true })).toBe('En cours…')
  expect(lastText({})).toBe('Jamais lancée')
  expect(lastText({ last: { ok: false, code: 3, secs: 1.5 } })).toBe('Échec (code 3) · 1.5 s')
})
