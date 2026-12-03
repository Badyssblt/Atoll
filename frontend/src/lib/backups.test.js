import { describe, it, expect } from 'vitest'
import { describeSchedule, statusOf, whenText, durationText, jobBody, formFromJob, validateForm } from './backups.js'

describe('sauvegardes', () => {
  it('décrit le planning', () => {
    expect(describeSchedule({ type: 'manual' })).toBe('Manuel')
    expect(describeSchedule({ type: 'daily', time: '03:00' })).toBe('Tous les jours à 03:00')
    expect(describeSchedule({ type: 'weekly', time: '02:30', weekday: 0 })).toBe('Chaque lundi à 02:30')
  })
  it('traduit les statuts', () => {
    expect(statusOf('ok').label).toBe('Réussie')
    expect(statusOf('skipped').tone).toBe('off')
    expect(statusOf('inconnu').label).toBe('inconnu')
  })
  it('écrit les dates relativement', () => {
    const now = new Date(2026, 5, 10, 12, 0)
    const at = (d, h) => new Date(2026, 5, d, h, 5).getTime() / 1000
    expect(whenText(at(10, 3), now)).toBe('aujourd’hui 03:05')
    expect(whenText(at(9, 23), now)).toBe('hier 23:05')
    expect(whenText(at(11, 3), now)).toBe('demain 03:05')
    expect(whenText(null, now)).toBe('—')
  })
  it('formate la durée', () => {
    expect(durationText({ started: 0, finished: 12 })).toBe('12 s')
    expect(durationText({ started: 0, finished: 185 })).toBe('3 min 05 s')
    expect(durationText({ started: 0, finished: null })).toBe('')
  })
  it('construit le corps et valide', () => {
    const f = { name: ' Docs ', sources: ['a'], dest: 'b', kind: 'weekly', time: '04:00', weekday: '2', keep: '5', enabled: true }
    expect(jobBody(f)).toEqual({ name: 'Docs', sources: ['a'], dest: 'b', schedule: { type: 'weekly', time: '04:00', weekday: 2 }, keep: 5, enabled: true })
    expect(validateForm(f)).toBe('')
    expect(validateForm({ ...f, name: ' ' })).toMatch(/nom/)
    expect(validateForm({ ...f, sources: [] })).toMatch(/au moins/)
    expect(validateForm({ ...f, dest: 'a' })).toMatch(/destination/)
    expect(validateForm({ ...f, keep: 0 })).toMatch(/1 à 365/)
    expect(validateForm({ ...f, time: '25:00' })).toMatch(/Heure/)
    expect(validateForm({ ...f, kind: 'manual', time: '' })).toBe('')
  })
  it('remplit le formulaire depuis une tâche', () => {
    const j = { name: 'x', sources: ['a'], dest: 'b', schedule: { type: 'daily', time: '01:00' }, keep: 3, enabled: false }
    expect(formFromJob(j)).toMatchObject({ kind: 'daily', time: '01:00', keep: 3, enabled: false })
  })
})
