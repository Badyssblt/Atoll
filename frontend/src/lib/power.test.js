import { describe, expect, it } from 'vitest'
import { attention } from './dashboard.js'
import { minutesText, powerText, powerTone } from './power.js'

const ups = { name: 'ups', kind: 'ups', model: 'APC', percent: 80, on_battery: false, low: false, state: 'sur secteur', minutes: null }

describe('alimentation', () => {
  it('durées', () => {
    expect([minutesText(25), minutesText(65), minutesText(120), minutesText(null), minutesText(0)]).toEqual(['25 min', '1 h 05', '2 h 00', '', ''])
  })
  it('tons et textes', () => {
    expect([powerTone(ups), powerText(ups)]).toEqual(['ok', 'Sur secteur'])
    const cut = { ...ups, on_battery: true, state: 'décharge', minutes: 25 }
    expect([powerTone(cut), powerText(cut)]).toEqual(['bad', 'Coupure de courant : sur batterie, ~25 min'])
    expect(powerTone({ ...ups, low: true })).toBe('warn')
    expect(powerTone({ kind: 'battery', percent: 10, on_battery: false, low: false, state: 'décharge' })).toBe('warn')
  })
  it('Accueil signale la coupure en premier', () => {
    const pts = attention({ system: { power: [{ ...ups, on_battery: true, percent: 79, minutes: 25 }], disks: [{ label: 'Système', percent: 95 }] } })
    expect(pts[0]).toMatchObject({ tone: 'bad', app: 'moniteur' })
    expect(pts[0].text).toContain('Coupure de courant')
    expect(attention({ system: { power: [ups] } })).toEqual([])
  })
})

describe('limite de charge', () => {
  it('seuils proposés : de 60 % à aucune limite', async () => {
    const { LIMITS } = await import('./power.js')
    expect(LIMITS[0]).toBe(60)
    expect(LIMITS.at(-1)).toBe(100)
  })
})

describe('débit', () => {
  it('unités lisibles', async () => {
    const { formatRate } = await import('./format.js')
    expect([formatRate(null), formatRate(800), formatRate(2048), formatRate(5 * 1024 ** 2)]).toEqual(['—', '800 o/s', '2 ko/s', '5,0 Mo/s'])
  })
})
