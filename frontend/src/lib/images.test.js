import { describe, expect, it } from 'vitest'
import { fitSize } from './images.js'

describe('fitSize', () => {
  it('réduit la plus grande côté sans déformer', () => {
    expect(fitSize(3136, 1568)).toEqual([1568, 784])
    expect(fitSize(1000, 4000, 2000)).toEqual([500, 2000])
  })
  it("n'agrandit jamais", () => {
    expect(fitSize(800, 600)).toEqual([800, 600])
  })
})
