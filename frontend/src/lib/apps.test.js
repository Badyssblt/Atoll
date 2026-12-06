import { describe, expect, it } from 'vitest'
import { appUrl, menuUrl, categories, embeddable, filterApps, stateOf, validateInstall, parseCustomForm, parseEnv, envText, portsOf, validateEdit } from './apps.js'

const kuma = { id: 'k', name: 'Uptime Kuma', category: 'Surveillance', summary: 'Surveille tes sites', installed: { state: 'running' }, web_port: 3001,
               ports: [{ container: 3001 }] }
const jelly = { id: 'j', name: 'Jellyfin', category: 'Multimédia', summary: 'Films', installed: null, ports: [{ container: 8096 }, { container: 7359 }] }

it('catégories et filtres', () => {
  expect(categories([kuma, jelly])).toEqual(['Toutes', 'Installées', 'Multimédia', 'Surveillance'])
  expect(filterApps([kuma, jelly], 'Installées')).toEqual([kuma])
  expect(filterApps([kuma, jelly], 'Toutes', 'film')).toEqual([jelly])
})

it("adresse de l'app installée", () => {
  expect(appUrl(kuma, 'homelab')).toBe('http://homelab:3001/')
  expect(appUrl(jelly, 'homelab')).toBeNull()
})

it("formulaire d'installation", () => {
  expect(validateInstall(jelly, { 8096: 8096, 7359: 7359 }, 'jellyfin')).toEqual({})
  const e = validateInstall(jelly, { 8096: 80, 7359: 7359 }, '../x')
  expect(e[8096]).toMatch(/1024/)
  expect(e.folder).toBeTruthy()
  expect(validateInstall(jelly, { 8096: 9000, 7359: 9000 }, 'j')[7359]).toMatch(/Déjà/)
  expect(validateInstall({ ports: [{ container: 53, fixed: true }] }, { 53: 53 }, 'dns')).toEqual({})  // port imposé sous 1024
})

it('état affiché', () => {
  expect(stateOf(kuma).tone).toBe('ok')
  expect(stateOf(jelly)).toBeNull()
  expect(stateOf({ ...jelly, job: { state: 'installing', step: 'Création du conteneur' } }).label).toBe('Création du conteneur')
})

it('une app http ne peut pas être encadrée par Atoll en https (contenu mixte)', () => {
  expect(embeddable('http://homelab:3001/', 'http:')).toBe(true)
  expect(embeddable('http://homelab:3001/', 'https:')).toBe(false)
  expect(embeddable('https://homelab:3001/', 'https:')).toBe(true)
})

it('mise à jour disponible ou en cours', () => {
  expect(stateOf({ ...kuma, update: true })).toEqual({ label: 'Mise à jour disponible', tone: 'warn' })
  expect(stateOf({ ...kuma, update: true, job: { state: 'updating', step: 'Arrêt de la version précédente' } }).label).toBe('Arrêt de la version précédente')
  expect(stateOf({ ...kuma, job: { state: 'error', error: 'x' } }).label).toBe('La mise à jour a échoué')
})

it('adresse d’une page du menu d’une app', () => {
  expect(menuUrl('http://h:8080/', '/merge-pdfs')).toBe('http://h:8080/merge-pdfs')
  expect(menuUrl('http://h:8080', '/a/b')).toBe('http://h:8080/a/b')
})

describe('app personnalisée', () => {
  const ok = { name: 'Mon Site', image: 'nginx:1.27', ports: '80, 53/udp', web: '80', volumes: '/usr/share/nginx/html\n/data\n/other/data', env: 'TZ=Europe/Paris\nA=b=c' }
  it('convertit le formulaire', () => {
    const { payload } = parseCustomForm(ok)
    expect(payload.ports).toEqual([{ container: 80, web: true }, { container: 53, udp: true }])
    expect(payload.volumes.map((v) => v.sub)).toEqual(['html', 'data', 'data-2'])
    expect(payload.env).toEqual({ TZ: 'Europe/Paris', A: 'b=c' })
  })
  it('refuse le dangereux avant même le serveur', () => {
    for (const patch of [{ image: 'Nginx; rm' }, { name: ' ' }, { ports: '' }, { ports: '99999' }, { web: '81' }, { volumes: '../etc' }, { volumes: '/' }, { env: 'minuscule=1' }, { env: 'pas de egal' }]) {
      expect(parseCustomForm({ ...ok, ...patch }).error).toBeTruthy()
    }
  })
})

it('variables et ports du formulaire « Gérer »', () => {
  expect(parseEnv('TZ=UTC\r\n\n  API_KEY=a=b ')).toEqual({ env: { TZ: 'UTC', API_KEY: 'a=b' } })
  expect(parseEnv('tz=UTC').error).toBeTruthy()
  expect(parseEnv(envText({ A: '1', B: 'x y' })).env).toEqual({ A: '1', B: 'x y' })
  const inst = { ports: [{ container: 3001, suggested: 3002 }], installed: { map: { 3001: 3005 } } }
  expect(portsOf(inst)).toEqual({ 3001: 3005 })
  expect(portsOf({ ...inst, installed: null })).toEqual({ 3001: 3002 })
  expect(validateEdit(inst, { 3001: 80 })[3001]).toBeTruthy()
  expect(validateEdit(inst, { 3001: 3010 })).toEqual({})
})
