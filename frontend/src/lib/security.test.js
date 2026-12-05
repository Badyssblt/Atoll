import { expect, it } from 'vitest'
import { deviceName, groupSecret } from './security.js'

it('deviceName', () => {
  expect(deviceName('Mozilla/5.0 (Windows NT 10.0) Gecko/20100101 Firefox/130.0')).toBe('Firefox sur Windows')
  expect(deviceName('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Safari/604.1')).toBe('Safari sur iOS')
  expect(deviceName('')).toBe('Navigateur')
})
it('groupSecret', () => expect(groupSecret('ABCDEFGHIJ')).toBe('ABCD EFGH IJ'))
