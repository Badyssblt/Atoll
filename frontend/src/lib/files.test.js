import { describe, it, expect, vi } from 'vitest'
import { crumbs, join, contentUrl, entryKind, entryMeta, formatDate, uploadFile } from './files.js'

describe('chemins', () => {
  it('fil d’Ariane', () => {
    expect(crumbs('')).toEqual([{ name: 'Partage', path: '' }])
    expect(crumbs('home/badyss', 'Disque').map((c) => c.name)).toEqual(['Disque', 'home', 'badyss'])
    expect(crumbs('rendus/2026')).toEqual([
      { name: 'Partage', path: '' }, { name: 'rendus', path: 'rendus' }, { name: '2026', path: 'rendus/2026' },
    ])
  })
  it('jointure et url encodée', () => {
    expect(join('', 'a.txt')).toBe('a.txt')
    expect(join('rendus', 'a b.png')).toBe('rendus/a b.png')
    expect(contentUrl('rendus/é #1.png')).toBe('/api/files/content?path=rendus%2F%C3%A9%20%231.png')
    expect(contentUrl('a', true)).toContain('&download=1')
  })
})

describe('entrées', () => {
  it('type et méta', () => {
    expect(entryKind({ dir: true })).toBe('dir')
    expect(entryKind({ dir: false, preview: 'image' })).toBe('image')
    expect(entryKind({ dir: false, preview: null })).toBe('file')
    expect(entryMeta({ dir: true })).toBe('Dossier')
    expect(entryMeta({ dir: false, size: 512 * 1024 ** 2 })).toBe('512 Mo')
    expect(entryMeta({ dir: false, size: 10800 })).toBe('11 Ko')
  })
  it('date sans année dans l’année courante', () => {
    const now = new Date('2026-12-03T10:00:00Z')
    expect(formatDate('2026-11-20T08:00:00Z', now)).not.toMatch(/2026/)
    expect(formatDate('2025-11-20T08:00:00Z', now)).toMatch(/2025/)
  })
})

function fakeXhr(status, body = '{}') {
  return class {
    upload = {}
    open = vi.fn()
    send() {
      this.upload.onprogress?.({ lengthComputable: true, loaded: 5, total: 10 })
      this.status = status
      this.responseText = body
      this.onload()
    }
  }
}

describe('envoi', () => {
  it('succès avec progression', async () => {
    const prog = vi.fn()
    const r = await uploadFile('rendus', { name: 'a b.txt' }, prog, fakeXhr(200, '{"name":"a.txt","size":10}'))
    expect(r).toEqual({ name: 'a.txt', size: 10 })
    expect(prog).toHaveBeenCalledWith(0.5)
  })
  it('erreurs lisibles', async () => {
    await expect(uploadFile('', { name: 'x' }, () => {}, fakeXhr(413))).rejects.toThrow('trop gros')
    await expect(uploadFile('', { name: 'x' }, () => {}, fakeXhr(500))).rejects.toThrow('échoué')
  })
})

import { sortEntries, filterEntries, freeName, extOf } from './files.js'
describe('tri, recherche, noms libres', () => {
  const e = [
    { name: 'b.txt', dir: false, size: 5, modified: '2026-01-02' },
    { name: 'A.png', dir: false, size: 50, modified: '2026-01-01' },
    { name: 'zdoc', dir: true, size: 0, modified: '2026-01-03' },
  ]
  it('dossiers d’abord, puis nom', () => expect(sortEntries(e).map((x) => x.name)).toEqual(['zdoc', 'A.png', 'b.txt']))
  it('tri par taille décroissant', () => expect(sortEntries(e, 'size', false).map((x) => x.name)).toEqual(['zdoc', 'A.png', 'b.txt']))
  it('tri par date', () => expect(sortEntries(e, 'modified').map((x) => x.name)).toEqual(['zdoc', 'A.png', 'b.txt']))
  it('recherche insensible à la casse', () => {
    expect(filterEntries(e, 'PNG').map((x) => x.name)).toEqual(['A.png'])
    expect(filterEntries(e, '  ')).toHaveLength(3)
  })
  it('nom libre', () => {
    expect(freeName(['x'], 'dossier')).toBe('dossier')
    expect(freeName(['dossier', 'dossier 2'], 'dossier')).toBe('dossier 3')
  })
  it('extension', () => { expect(extOf('a.TXT')).toBe('txt'); expect(extOf('.env')).toBe(''); expect(extOf('x')).toBe('') })
})

import { isZip, zipUrl } from './files.js'
describe('archives et nouveaux fichiers', () => {
  it('nom libre avec extension', () => {
    expect(freeName([], 'sans titre', '.txt')).toBe('sans titre.txt')
    expect(freeName(['sans titre.txt', 'sans titre 2.txt'], 'sans titre', '.txt')).toBe('sans titre 3.txt')
  })
  it('détecte les zip', () => {
    expect(isZip({ name: 'A.ZIP', dir: false })).toBe(true)
    expect(isZip({ name: 'a.zip', dir: true })).toBe(false)
    expect(isZip({ name: 'a.tar', dir: false })).toBe(false)
  })
  it('url de téléchargement zip', () => expect(zipUrl('a b/é')).toBe('/api/files/download-zip?path=a%20b%2F%C3%A9'))
})

import { shareUrl, shareState, downloadsText, trashDaysLeft, SHARE_DURATIONS } from './files.js'
describe('corbeille et partage', () => {
  it('construit l’adresse du lien', () => {
    expect(shareUrl('https://atoll.ts.net/', 'abc')).toBe('https://atoll.ts.net/s/abc')
  })
  it('décrit l’état d’un lien', () => {
    const now = 1000000
    expect(shareState({ expired: true }, now).label).toBe('Expiré')
    expect(shareState({ exhausted: true }, now).label).toBe('Limite atteinte')
    expect(shareState({ expires_at: now + 600 }, now).label).toBe('Expire dans moins d’1 h')
    expect(shareState({ expires_at: now + 5 * 3600 }, now).label).toBe('Expire dans 5 h')
    expect(shareState({ expires_at: now + 5 * 86400 }, now).label).toBe('Expire dans 5 jours')
    expect(shareState({ expires_at: null }, now).tone).toBe('warn')
  })
  it('compte les téléchargements et les jours restants', () => {
    expect(downloadsText({ downloads: 3, max_dl: 10 })).toBe('3 / 10')
    expect(downloadsText({ downloads: 3, max_dl: null })).toBe('3')
    expect(trashDaysLeft({ deleted_at: 0 }, 30, 10 * 86400)).toBe(20)
    expect(trashDaysLeft({ deleted_at: 0 }, 30, 99 * 86400)).toBe(0)
    expect(SHARE_DURATIONS.at(-1).hours).toBeNull()
  })
})
