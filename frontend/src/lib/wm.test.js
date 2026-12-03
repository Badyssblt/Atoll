import { describe, expect, it } from 'vitest'
import { clampRect, filterApps, place, taskAction, topWindow, MIN_W, PANEL_H } from './wm.js'

describe('clampRect', () => {
  it('garde la barre de titre visible et une taille minimale', () => {
    expect(clampRect({ x: -5000, y: -50, w: 10, h: 10 }, 1280, 800)).toEqual({ x: 80 - MIN_W, y: 0, w: MIN_W, h: 220 })
    const r = clampRect({ x: 5000, y: 5000, w: 3000, h: 3000 }, 1280, 800)
    expect(r.x).toBe(1200)
    expect(r.w).toBe(1280)
    expect(r.h).toBe(800 - PANEL_H)
    expect(r.y).toBeLessThan(800 - PANEL_H)
  })
})

describe('place', () => {
  it('décale une fenêtre qui tomberait exactement sur une autre', () => {
    const a = place([], 600, 400, 1280, 800)
    const b = place([a], 600, 400, 1280, 800)
    expect(b.x).toBe(a.x + 32)
    expect(b.y).toBe(a.y + 32)
  })
})

describe('panneau', () => {
  const wins = [{ id: 'a', z: 3, min: false }, { id: 'b', z: 5, min: true }, { id: 'c', z: 4, min: false }]
  it('premier plan = plus haute non réduite', () => expect(topWindow(wins).id).toBe('c'))
  it('clic : ouvrir, restaurer, réduire ou passer devant', () => {
    expect(taskAction(undefined, 'c')).toBe('open')
    expect(taskAction(wins[1], 'c')).toBe('restore')
    expect(taskAction(wins[2], 'c')).toBe('minimize')
    expect(taskAction(wins[0], 'c')).toBe('focus')
  })
  it('recherche du lanceur', () => {
    expect(filterApps('tmux')).toEqual(['terminal'])
    expect(filterApps('')).not.toContain('logs')
  })
})
