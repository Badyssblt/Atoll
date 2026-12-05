import { expect, it } from 'vitest'
import { actionText, outcomeTone, prioTone, unread, whenText } from './journaux.js'

it('tons', () => {
  expect([prioTone(2), prioTone(4), prioTone(6)]).toEqual(['bad', 'warn', 'ok'])
  expect([outcomeTone('ok'), outcomeTone('refused'), outcomeTone('failed')]).toEqual(['ok', 'warn', 'bad'])
})
it('actionText', () => expect(actionText('hostsvc-start')).toBe('hostsvc start'))
it('unread', () => expect(unread([{ id: 5 }, { id: 3 }, { id: 1 }], 3)).toBe(1))
it('whenText : l\'heure seule le jour même', () => {
  const now = new Date('2026-12-05T12:00:00').getTime()
  expect(whenText('2026-12-05T08:30:00', now)).toMatch(/^\d{2}:\d{2}$/)
  expect(whenText('2026-12-01T08:30:00', now)).toMatch(/\//)
})
