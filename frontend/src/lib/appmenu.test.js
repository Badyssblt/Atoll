import { describe, expect, it } from 'vitest'
import { tidy } from './appmenu.svelte.js'

describe('tidy', () => {
  it('retire les séparateurs en tête, en queue et doublés', () => {
    const a = { label: 'A' }, b = { label: 'B' }
    expect(tidy(['-', a, '-', '-', b, '-'])).toEqual([a, '-', b])
  })
  it('ignore les éléments absents', () => {
    expect(tidy([null, { label: 'A' }])).toEqual([{ label: 'A' }])
  })
})
