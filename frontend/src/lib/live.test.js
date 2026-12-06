import { describe, expect, it, vi } from 'vitest'

class FakeES {
  static all = []
  constructor() { this.l = {}; this.readyState = 0; this.closed = false; FakeES.all.push(this) }
  addEventListener(n, f) { (this.l[n] ??= new Set()).add(f) }
  removeEventListener(n, f) { this.l[n]?.delete(f) }
  close() { this.closed = true }
  emit(n, d) { this.l[n]?.forEach((f) => f({ data: JSON.stringify(d) })) }
}
vi.stubGlobal('EventSource', FakeES)
const { subscribe, reconnect } = await import('./live.js')

describe('live', () => {
  it('rouvre le flux en gardant les abonnés (connexion administrateur)', () => {
    const got = []
    const off = subscribe('permissions', (d) => got.push(d), () => {})
    const first = FakeES.all.at(-1)
    reconnect()
    const second = FakeES.all.at(-1)
    expect(first.closed).toBe(true)
    second.emit('permissions', { pending: [1] })
    expect(got).toEqual([{ pending: [1] }])
    off()
    expect(second.closed).toBe(true)
  })
})
