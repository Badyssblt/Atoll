import { describe, expect, it } from 'vitest'
import { groupTemps } from './temps.js'

const T = (chip, label, value) => ({ chip, label, value })

describe('températures', () => {
  const temps = [T('acpitz', 'acpitz', 59), T('acpitz', 'acpitz', 28), T('nvme', 'Composite', 34), T('iwlwifi_1', 'iwlwifi_1', 43),
    T('coretemp', 'Package id 0', 58), T('coretemp', 'Core 0', 51), T('coretemp', 'Core 1', 55)]
  const g = groupTemps(temps, [{ name: 'NVIDIA GeForce RTX 3050 Laptop GPU', temperature: 58 }])
  const by = (kind) => g.find((x) => x.kind === kind)

  it('un composant par ligne, dans un ordre utile', () => {
    expect(g.map((x) => x.title)).toEqual(['Processeur', 'Carte graphique — NVIDIA GeForce RTX 3050 Laptop GPU', 'SSD', 'Carte mère et châssis', 'Carte Wi-Fi'])
  })
  it('le processeur affiche la sonde d\'ensemble et range les cœurs dans le détail', () => {
    expect(by('cpu').value).toBe(58)
    expect(by('cpu').items).toEqual([{ label: 'Cœur 0', value: 51 }, { label: 'Cœur 1', value: 55 }])
  })
  it('sans détail à déplier, pas de liste ; carte mère : la zone la plus chaude', () => {
    expect([by('ssd').value, by('ssd').items, by('gpu').items]).toEqual([34, [], []])
    expect([by('board').value, by('board').items.map((i) => i.label)]).toEqual([59, ['Zone 1', 'Zone 2']])
  })
  it('deux SSD sont numérotés', () => {
    expect(groupTemps([{ ...T('nvme', 'Composite', 30), hw: 'hwmon1' }, { ...T('nvme', 'Composite', 40), hw: 'hwmon2' }]).map((x) => x.title)).toEqual(['SSD 1', 'SSD 2'])
  })
})
