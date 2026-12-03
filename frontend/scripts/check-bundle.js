// Échoue si le JS chargé au démarrage dépasse 300 Ko (non compressé).
import { readdirSync, statSync } from 'node:fs'
const LIMIT = 300 * 1024
const dir = 'dist/assets'
let total = 0
for (const f of readdirSync(dir)) if (f.endsWith('.js')) total += statSync(`${dir}/${f}`).size
const ko = (total / 1024).toFixed(1)
console.log(`JS : ${ko} Ko (limite 300 Ko)`)
if (total > LIMIT) { console.error('Bundle trop gros'); process.exit(1) }
