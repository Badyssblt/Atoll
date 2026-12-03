import { describe, it, expect } from 'vitest'
import { validateAccount, strength, hookSnippet, timezones, MIN_PASSWORD } from './settings.js'

const ok = { code: 'ABCD-EFGH-JKLM', username: 'badyss', password: 'un-long-mot-de-passe', confirm: 'un-long-mot-de-passe' }

describe('compte administrateur', () => {
  it('accepte une saisie valide', () => expect(validateAccount(ok)).toBe(''))
  it('refuse les saisies invalides', () => {
    expect(validateAccount({ ...ok, code: ' ' })).toMatch(/code/)
    expect(validateAccount({ ...ok, username: 'Mauvais Nom!' })).toMatch(/Identifiant/)
    expect(validateAccount({ ...ok, password: 'court', confirm: 'court' })).toMatch(new RegExp(String(MIN_PASSWORD)))
    expect(validateAccount({ ...ok, confirm: 'autre-chose-xx' })).toMatch(/identiques/)
  })
  it('tolère majuscules dans l’identifiant (le serveur les met en minuscules)', () => {
    expect(validateAccount({ ...ok, username: 'Badyss' })).toBe('')
  })
  it('évalue la force', () => {
    expect(strength('court')).toBe(0)
    expect(strength('dixcaracteres')).toBe(1)
    expect(strength('Un-Mot-De-Passe-Long-42')).toBe(3)
  })
})

describe('hook Claude Code', () => {
  it('construit les lignes à copier', () => {
    const s = hookSnippet('https://atoll.ts.net/', 'tok')
    expect(s.env).toBe('export HOMELAB_UI_URL=https://atoll.ts.net\nexport HOMELAB_UI_TOKEN=tok')
    expect(JSON.parse(s.json).hooks.PermissionRequest[0].hooks[0].command).toBe('python3 /opt/atoll/hook/homelab_permission_hook.py')
  })
  it('met le fuseau du navigateur dans la liste', () => {
    const { mine, all } = timezones()
    expect(all).toContain(mine)
  })
})
