import { describe, expect, it } from 'vitest'
import { covered, modeText, tempStats } from './perf.js'

describe('performance du processeur', () => {
  it('décrit le mode ou le réglage personnalisé', () => {
    expect(modeText({ driver: 'intel_pstate', mode: 'quiet' })).toMatch(/70 %/)
    expect(modeText({ driver: 'intel_pstate', mode: 'custom', no_turbo: true, max_pct: 55 })).toBe('Réglage personnalisé (turbo coupé, 55 % de la fréquence).')
    expect(modeText({ driver: null })).toMatch(/ne permet pas/)
    expect(modeText(null)).toMatch(/ne permet pas/)
  })
  it('calcule les extrêmes de la courbe', () => {
    expect(tempStats([])).toBeNull()
    expect(tempStats([{ temp: 60 }, { temp: 80 }, { temp: 70 }, { temp: null }])).toEqual({ max: 80, min: 60, avg: 70 })
  })
  it('dit la durée couverte', () => {
    expect(covered([])).toBe('')
    expect(covered([{ t: 0 }, { t: 90 * 60 }])).toBe('1 h 30 min')
    expect(covered([{ t: 0 }, { t: 120 * 60 }])).toBe('2 h')
    expect(covered([{ t: 0 }, { t: 600 }])).toBe('10 min')
  })
})
