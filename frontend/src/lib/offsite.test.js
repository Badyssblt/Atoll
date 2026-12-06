import { describe, expect, it } from 'vitest'
import { ago, offsiteView, configBody, configForm } from './offsite.js'

const now = 1_000_000
const cfg = (s, extra = {}) => ({ state: { configured: true, ok: true, last_success: now - 5 * 3600, ...s }, problem: null, ...extra })

describe('copie hors site', () => {
  it('durées', () => {
    expect([ago(now - 10, now), ago(now - 300, now), ago(now - 3 * 3600, now), ago(now - 4 * 86400, now), ago(null, now)])
      .toEqual(['à l’instant', 'il y a 5 min', 'il y a 3 h', 'il y a 4 j', '—'])
  })
  it('rien à afficher sans configuration ni droits', () => {
    expect([offsiteView(null, now), offsiteView({ state: { configured: false } }, now)]).toEqual([null, null])
  })
  it('tons : succès, en cours, échec, copie manquante', () => {
    expect(offsiteView(cfg({}), now)).toEqual({ tone: 'ok', value: 'il y a 5 h', sub: 'Dernière copie réussie' })
    expect(offsiteView(cfg({ running: true }), now).tone).toBe('warn')
    expect(offsiteView(cfg({ ok: false, message: 'dépôt injoignable' }), now)).toMatchObject({ tone: 'bad', sub: 'dépôt injoignable' })
    expect(offsiteView(cfg({}, { problem: 'x' }), now).tone).toBe('warn')
  })
})

describe('configBody', () => {
  const f = { repo: ' /mnt/d ', password: 'mdp', env: 'B2_ACCOUNT_ID=abc\n\nB2_KEY=a=b', paths: '/srv/a\n /srv/b ', hasPassword: false }
  it('découpe variables et dossiers', () => {
    expect(configBody(f).body).toEqual({ repo: '/mnt/d', password: 'mdp', env: { B2_ACCOUNT_ID: 'abc', B2_KEY: 'a=b' }, paths: ['/srv/a', '/srv/b'] })
  })
  it('refuse le vide, un chemin relatif, une variable mal écrite', () => {
    expect(configBody({ ...f, repo: '' }).error).toMatch(/dépôt/)
    expect(configBody({ ...f, password: '' }).error).toMatch(/mot de passe/)
    expect(configBody({ ...f, password: '', hasPassword: true }).body.password).toBe('')
    expect(configBody({ ...f, paths: '' }).error).toMatch(/dossier/)
    expect(configBody({ ...f, paths: 'srv' }).error).toMatch(/absolu/)
    expect(configBody({ ...f, env: 'minuscule=1' }).error).toMatch(/Variable invalide/)
  })
  it('préremplit dépôt et dossiers sans secret', () => {
    expect(configForm({ state: { configured: true, repo: '/mnt/d', paths: ['/a', '/b'] } })).toEqual({ repo: '/mnt/d', password: '', env: '', paths: '/a\n/b', hasPassword: true })
    expect(configForm(null).hasPassword).toBe(false)
  })
})
