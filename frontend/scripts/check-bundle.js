// Limites : JS chargé au démarrage ≤ 300 Ko (non compressé) ; chaque morceau chargé à la demande ≤ 400 Ko.
import { readdirSync, readFileSync, statSync } from 'node:fs'
const ENTRY_LIMIT = 300 * 1024
const LAZY_LIMIT = 400 * 1024
const html = readFileSync('dist/index.html', 'utf8')
const entries = new Set([...html.matchAll(/(?:src|href)="\/assets\/([^"]+\.js)"/g)].map((m) => m[1]))
let entry = 0, failed = false
for (const f of readdirSync('dist/assets').filter((f) => f.endsWith('.js'))) {
  const size = statSync(`dist/assets/${f}`).size
  if (entries.has(f)) { entry += size; continue }
  const ok = size <= LAZY_LIMIT
  console.log(`  à la demande : ${f} ${(size / 1024).toFixed(1)} Ko${ok ? '' : '  ← trop gros'}`)
  failed ||= !ok
}
console.log(`JS au démarrage : ${(entry / 1024).toFixed(1)} Ko (limite 300 Ko)`)
if (entry > ENTRY_LIMIT) failed = true
if (failed) { console.error('Bundle trop gros'); process.exit(1) }
