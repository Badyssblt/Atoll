import { describe, expect, it } from 'vitest'
import { clampRect, filterApps, place, topWindow, MENU_H, MIN_W, DOCK_H } from './wm.js'

describe('clampRect', () => {
  it('garde la barre de titre sous la barre de menus et une taille minimale', () => {
    expect(clampRect({ x: -5000, y: -50, w: 10, h: 10 }, 1280, 800)).toEqual({ x: 80 - MIN_W, y: MENU_H, w: MIN_W, h: 220 })
    const r = clampRect({ x: 5000, y: 5000, w: 3000, h: 3000 }, 1280, 800)
    expect(r.x).toBe(1200)
    expect(r.w).toBe(1280)
    expect(r.h).toBe(800 - MENU_H)
    expect(r.y).toBeLessThan(800)
  })
})

describe('place', () => {
  it('centre entre la barre de menus et le Dock, puis décale en cascade', () => {
    const a = place([], 600, 400, 1280, 800)
    expect(a.y).toBeGreaterThanOrEqual(MENU_H)
    expect(a.y + a.h).toBeLessThanOrEqual(800 - DOCK_H)
    const b = place([a], 600, 400, 1280, 800)
    expect([b.x - a.x, b.y - a.y]).toEqual([26, 26])
  })
  it("réduit une fenêtre trop grande pour l'écran", () => {
    const r = place([], 2000, 2000, 1024, 700)
    expect(r.w).toBeLessThanOrEqual(1024 - 40)
    expect(r.y + r.h).toBeLessThanOrEqual(700 - DOCK_H)
  })
})

it('premier plan et recherche', () => {
  const wins = [{ id: 'a', z: 3, min: false }, { id: 'b', z: 5, min: true }, { id: 'c', z: 4, min: false }]
  expect(topWindow(wins).id).toBe('c')
  expect(filterApps('tmux')).toEqual(['terminal'])
  expect(filterApps('')).not.toContain('logs')
})
