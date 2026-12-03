import { expect, it } from 'vitest'
import { isoWeek, monthGrid, sameDay } from './calendar.js'

it('décembre 2026 commence un mardi : la grille démarre le lundi 30 novembre', () => {
  const g = monthGrid(2026, 11)
  expect(g).toHaveLength(42)
  expect(g[0].day).toBe(30)
  expect(g[0].inMonth).toBe(false)
  expect(g[1].day).toBe(1)
  expect(g[1].inMonth).toBe(true)
})

it('semaines ISO et comparaison de jours', () => {
  expect(isoWeek(new Date(2026, 11, 3))).toBe(49)
  expect(isoWeek(new Date(2027, 0, 1))).toBe(53)
  expect(sameDay(new Date(2026, 0, 1, 9), new Date(2026, 0, 1, 22))).toBe(true)
})
