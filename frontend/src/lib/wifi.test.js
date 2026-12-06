import { describe, expect, it } from 'vitest'
import { wifiView } from './wifi.js'

const w = (o) => ({ present: true, enabled: true, hard: false, wired: true, can_set: true, ...o })

describe('wifiView', () => {
  it('rien sans radio ni lecture', () => {
    expect(wifiView(null)).toBeNull()
    expect(wifiView(w({ present: false }))).toBeNull()
  })
  it('permet d’éteindre avec un câble, d’allumer toujours', () => {
    expect(wifiView(w())).toMatchObject({ label: 'allumé', tone: 'ok', canToggle: true })
    expect(wifiView(w({ enabled: false, wired: false }))).toMatchObject({ label: 'éteint', canToggle: true })
  })
  it('bloque l’interrupteur sans câble, en lecture seule ou coupé par la machine', () => {
    expect(wifiView(w({ wired: false }))).toMatchObject({ canToggle: false, hint: expect.stringContaining('câble') })
    expect(wifiView(w({ can_set: false })).canToggle).toBe(false)
    expect(wifiView(w({ enabled: false, hard: true }))).toMatchObject({ canToggle: false, hint: expect.stringContaining('interrupteur') })
  })
})
