import { describe, expect, it } from 'vitest'
import { groupPorts, openToNetwork, parseRule, isTailscaleRule, ruleText, mbit, macOk } from './net.js'

describe('réseau local', () => {
  const ports = [
    { proto: 'tcp', port: 22, process: 'sshd', addr: '0.0.0.0', scope: 'all' },
    { proto: 'tcp', port: 22, process: 'sshd', addr: '::', scope: 'all' },
    { proto: 'tcp', port: 8080, process: 'docker-proxy', addr: '100.64.0.1', scope: 'tailnet' },
    { proto: 'tcp', port: 8080, process: 'docker-proxy', addr: '127.0.0.1', scope: 'local' },
    { proto: 'udp', port: 22, process: 'x', addr: '::', scope: 'local' },
  ]
  it('fusionne IPv4 / IPv6 et garde l’accès le plus large', () => {
    const g = groupPorts(ports)
    expect(g.map((p) => `${p.proto}/${p.port}/${p.scope}`)).toEqual(['tcp/22/all', 'udp/22/local', 'tcp/8080/tailnet'])
    expect(openToNetwork(ports).map((p) => p.port)).toEqual([22])
  })
  it('formulaire de règle', () => {
    expect(parseRule({ action: 'allow', port: '8080', proto: 'tcp', source: ' 192.168.1.0/24 ' }).body).toEqual({ action: 'allow', port: 8080, proto: 'tcp', source: '192.168.1.0/24' })
    expect(parseRule({ action: 'deny', port: 53, proto: 'udp' }).body).toMatchObject({ action: 'deny', proto: 'udp', source: '' })
    for (const bad of [{ port: 0 }, { port: 70000 }, { port: 'x' }, { port: 80, source: 'a;b' }]) expect(parseRule(bad).error).toBeTruthy()
  })
  it('règles, débit, MAC', () => {
    expect(isTailscaleRule({ to: 'Anywhere on tailscale0' })).toBe(true)
    expect(isTailscaleRule({ to: '22/tcp' })).toBe(false)
    expect(ruleText({ to: '22/tcp', action: 'ALLOW IN', source: 'Anywhere' })).toBe('22/tcp allow in depuis partout')
    expect(mbit(480.5)).toBe('481')
    expect(mbit(12.34)).toBe('12,3')
    expect(macOk('AA:bb:cc:00:11:22')).toBe(true)
    expect(macOk('aa-bb')).toBe(false)
  })
})
