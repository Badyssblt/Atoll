import { describe, expect, it } from 'vitest'
import { crumbsOf, kindOf, treemap } from './storage.js'

describe('stockage', () => {
  it('treemap : remplit le cadre, aires proportionnelles, rien ne déborde', () => {
    const items = [{ size: 60 }, { size: 25 }, { size: 10 }, { size: 5 }, { size: 0 }]
    const rects = treemap(items, 400, 200)
    expect(rects).toHaveLength(4) // taille nulle écartée
    const area = rects.reduce((s, r) => s + r.w * r.h, 0)
    expect(area).toBeCloseTo(400 * 200, 3)
    expect(rects[0].w * rects[0].h).toBeCloseTo(0.6 * 400 * 200, 3)
    for (const r of rects) {
      expect(r.x).toBeGreaterThanOrEqual(-1e-9); expect(r.y).toBeGreaterThanOrEqual(-1e-9)
      expect(r.x + r.w).toBeLessThanOrEqual(400 + 1e-6); expect(r.y + r.h).toBeLessThanOrEqual(200 + 1e-6)
    }
    expect(treemap([], 100, 100)).toEqual([])
    expect(treemap([{ size: 1 }], 0, 100)).toEqual([])
  })

  it('catégories et fil d’Ariane', () => {
    expect(kindOf({ name: 'film.MKV' })).toBe('video')
    expect(kindOf({ name: 'x', dir: true })).toBe('dir')
    expect(kindOf({ name: 'README' })).toBe('other')
    expect(crumbsOf('home/u', 'Disque')).toEqual([{ name: 'Disque', path: '' }, { name: 'home', path: 'home' }, { name: 'u', path: 'home/u' }])
  })
})
