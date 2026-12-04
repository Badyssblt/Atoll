import { describe, it, expect } from 'vitest'
import { validHost, validDomain, hostErrors, routesPayload, addressOf } from './traefik.js'

describe('traefik', () => {
  it('valide les noms et le domaine', () => {
    expect(validHost('jellyfin')).toBe(true)
    expect(validHost('Film-2')).toBe(true)
    for (const h of ['', '-a', 'a-', 'a.b', 'a b', 'x`)']) expect(validHost(h)).toBe(false)
    expect(validDomain('Maison.fr')).toBe(true)
    for (const d of ['maison', 'a..fr', '-a.fr', 'a b.fr']) expect(validDomain(d)).toBe(false)
  })
  it('signale noms invalides et doublons, seulement sur les lignes cochées', () => {
    const s = [{ key: 'a:1', on: true, host: 'x' }, { key: 'b:2', on: true, host: 'X' }, { key: 'c:3', on: true, host: 'a.b' }, { key: 'd:4', on: false, host: '!!' }]
    expect(hostErrors(s)).toEqual({ 'a:1': 'Nom déjà utilisé', 'b:2': 'Nom déjà utilisé', 'c:3': 'Lettres minuscules, chiffres et tirets' })
  })
  it('construit la requête et l\'adresse', () => {
    expect(routesPayload([{ key: 'a:1', on: true, host: ' Film ' }, { key: 'b:2', on: false, host: 'x' }])).toEqual({ routes: [{ key: 'a:1', host: 'film' }] })
    expect(addressOf('Film', 'maison.fr')).toBe('film.maison.fr')
  })
})

import { slug } from './traefik.js'
describe('slug', () => {
  it('donne un début d\'adresse valide', () => {
    expect(slug('Uptime Kuma')).toBe('uptime-kuma')
    expect(slug('!!!')).toBe('app')
    expect(validHost(slug('Stirling_PDF'))).toBe(true)
  })
})
