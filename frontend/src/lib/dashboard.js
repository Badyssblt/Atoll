// Logique pure de l'app Accueil : ce qui demande l'attention, en une liste. Mêmes seuils que alerts.py (backend).

export const LIMITS = { disk: 90, cpuTemp: 85, driveTemp: 65, wear: 90 }

/**
 * Points à voir, du plus grave au moins grave : [{ tone: 'bad' | 'warn', text, app }].
 * `app` : l'app d'Atoll où regarder. Entrées absentes (données pas encore chargées) : on ne dit rien.
 */
export function attention({ totals, system, backups } = {}) {
  const out = []
  const add = (tone, text, app) => out.push({ tone, text, app })

  for (const u of system?.power ?? []) {
    const name = u.model || (u.kind === 'ups' ? 'Onduleur' : 'Batterie')
    if (u.on_battery) add('bad', `Coupure de courant : ${name} sur batterie (${u.percent ?? '?'} %${u.minutes ? `, ~${u.minutes} min` : ''})`, 'moniteur')
    else if (u.low || (u.percent != null && u.percent <= 15 && u.state === 'décharge')) add('warn', `${name} : batterie faible (${u.percent} %)`, 'moniteur')
  }

  if (totals?.stopped) add('bad', `${totals.stopped} service${totals.stopped > 1 ? 's' : ''} arrêté${totals.stopped > 1 ? 's' : ''}`, 'services')
  if (totals?.watch?.length) add('warn', `À surveiller : ${totals.watch.join(', ')}`, 'services')

  for (const d of system?.drives ?? []) {
    const name = d.model ?? d.device
    if (d.passed === false) add('bad', `Disque ${name} : SMART en échec`, 'moniteur')
    if (d.errors > 0) add('bad', `Disque ${name} : ${d.errors} erreur${d.errors > 1 ? 's' : ''}`, 'moniteur')
    if (d.wear >= LIMITS.wear) add('warn', `Disque ${name} usé à ${d.wear} %`, 'moniteur')
    if (d.temperature >= LIMITS.driveTemp) add('warn', `Disque ${name} à ${d.temperature} °C`, 'moniteur')
  }
  for (const k of system?.disks ?? []) {
    if (!k.error && k.percent >= LIMITS.disk) add('bad', `Volume ${k.label} plein à ${Math.round(k.percent)} %`, 'moniteur')
  }
  const cpu = system?.cpu?.temperature
  if (cpu != null && cpu >= LIMITS.cpuTemp) add('bad', `Processeur à ${Math.round(cpu)} °C`, 'moniteur')

  for (const b of backups ?? []) {
    if (b.last?.status === 'failed') add('bad', `Sauvegarde « ${b.name} » échouée`, 'sauvegardes')
  }
  return out.sort((a, b) => (a.tone === b.tone ? 0 : a.tone === 'bad' ? -1 : 1))
}
