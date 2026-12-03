import { describe, expect, it } from 'vitest'
import { ago, baseName, mergeEvents, modeTone, summarize, MAX_EVENTS } from './claude.js'

const tool = (id, category, target, extra = {}) => ({ id, kind: 'tool', tool_use_id: id, category, target, ...extra })

describe('mergeEvents', () => {
  it('ignore les doublons et borne la liste', () => {
    const a = [{ id: '1' }]
    expect(mergeEvents(a, [{ id: '1' }])).toBe(a)
    expect(mergeEvents(a, [{ id: '2' }]).map((e) => e.id)).toEqual(['1', '2'])
    const big = Array.from({ length: MAX_EVENTS }, (_, i) => ({ id: String(i) }))
    const out = mergeEvents(big, [{ id: 'z' }])
    expect(out).toHaveLength(MAX_EVENTS)
    expect(out.at(-1).id).toBe('z')
  })
})

describe('summarize', () => {
  it('compte fichiers, commandes et tests', () => {
    const s = summarize([
      tool('a', 'read', '/x.py'), tool('b', 'read', '/x.py'), tool('c', 'edit', '/y.py'),
      tool('d', 'command', 'ls'), tool('e', 'command', 'pytest', { test: true }),
      { id: 'r', kind: 'result', tool_use_id: 'e', ok: false },
    ])
    expect(s.read).toEqual(['/x.py'])
    expect(s.changed).toEqual(['/y.py'])
    expect(s.commands).toBe(2)
    expect(s.tests).toEqual({ runs: 1, failed: 1, last: false })
  })
  it("un test sans résultat n'est ni réussi ni échoué", () => {
    expect(summarize([tool('e', 'command', 'pytest', { test: true })]).tests).toEqual({ runs: 1, failed: 0, last: null })
  })
})

it('baseName, modeTone, ago', () => {
  expect(baseName('/home/u/projet/')).toBe('projet')
  expect(baseName('C:\\a\\b')).toBe('b')
  expect(modeTone('bypassPermissions')).toBe('danger')
  expect(modeTone('inconnu')).toBe('off')
  const now = Date.parse('2026-12-03T12:00:00Z')
  expect(ago('2026-12-03T11:57:00Z', now)).toBe('il y a 3 min')
  expect(ago('2026-12-01T12:00:00Z', now)).toBe('il y a 2 j')
  expect(ago('nope', now)).toBe('')
})
