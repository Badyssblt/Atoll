import { describe, expect, it } from 'vitest'
import { attention } from './dashboard.js'

const drive = (o = {}) => ({ device: '/dev/nvme0', model: 'INTEL SSD', passed: true, temperature: 40, wear: 3, errors: 0, ...o })

describe('attention', () => {
  it('ne dit rien quand tout va bien ou quand rien n\'est encore chargé', () => {
    expect(attention()).toEqual([])
    expect(attention({
      totals: { stopped: 0, watch: [] },
      system: { cpu: { temperature: 60 }, disks: [{ label: 'Système', percent: 50 }], drives: [drive()] },
      backups: [{ name: 'Projets', last: { status: 'ok' } }],
    })).toEqual([])
  })

  it('liste les problèmes, les plus graves d\'abord', () => {
    const r = attention({
      totals: { stopped: 2, watch: ['forgejo'] },
      system: { cpu: { temperature: 90 }, disks: [{ label: 'Système', percent: 93.4 }], drives: [drive({ passed: false, errors: 1, wear: 95, temperature: 70 })] },
      backups: [{ name: 'Projets', last: { status: 'failed' } }],
    })
    const texts = r.map((x) => x.text)
    expect(texts).toContain('2 services arrêtés')
    expect(texts).toContain('Disque INTEL SSD : SMART en échec')
    expect(texts).toContain('Disque INTEL SSD : 1 erreur')
    expect(texts).toContain('Volume Système plein à 93 %')
    expect(texts).toContain('Processeur à 90 °C')
    expect(texts).toContain('Sauvegarde « Projets » échouée')
    expect(r.findIndex((x) => x.tone === 'warn')).toBeGreaterThan(r.map((x) => x.tone).lastIndexOf('bad'))
  })

  it('ignore un volume illisible', () => {
    expect(attention({ system: { disks: [{ label: 'X', error: true, percent: null }] } })).toEqual([])
  })
})
