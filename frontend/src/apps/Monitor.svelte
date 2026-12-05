<script>
  import Chart from '../components/Chart.svelte'
  import { system } from '../lib/system.svelte.js'
  import { formatBytes, formatPercent, formatDuration, formatTemp, tempTone, diskTone } from '../lib/format.js'

  const d = $derived(system.data)
  const gpu = $derived(d?.gpus?.[0])
  const hist = $derived(d?.history ?? [])
  const col = (k) => hist.map((p) => p[k])
  const last = (k) => hist.at(-1)?.[k] ?? null
  const span = $derived(hist.length > 1 ? Math.max(1, Math.round((hist.at(-1).t - hist[0].t) / 60)) : 0)
  const temps = $derived(
    d ? [...d.temperatures, ...(gpu?.temperature != null ? [{ chip: 'nvidia', label: gpu.name, value: gpu.temperature }] : [])] : [],
  )
  const TONE = { ok: 'ok', warn: 'warn', hot: 'bad', off: '' }
</script>

<div class="app">
  {#if !d}
    <p class="hint">{system.failed ? 'Le serveur Atoll ne répond pas.' : 'Premier relevé en cours…'}</p>
  {:else}
    <div class="view">
      <div class="charts">
        <Chart values={col('cpu')} color="#2f7de1" label="Processeur" now={formatPercent(last('cpu'))}
               sub={`${d.cpu.cores ?? '?'} cœurs, charge ${d.cpu.load?.[0]?.toLocaleString('fr-FR') ?? '—'}`} />
        <Chart values={col('mem')} color="#27ae60" label="Mémoire" now={formatPercent(last('mem'))}
               sub={d.memory ? `${formatBytes(d.memory.used)} utilisés sur ${formatBytes(d.memory.total)}` : ''} />
        <Chart values={col('gpu')} color="#8e44ad" label="GPU" now={gpu ? formatPercent(last('gpu')) : '—'}
               sub={gpu ? gpu.name.replace(/^NVIDIA (GeForce )?/, '') : 'Aucun GPU NVIDIA détecté'} />
        <Chart values={col('temp')} color="#e67e22" label="Température" now={formatTemp(last('temp'))} sub="Capteur le plus chaud" />
      </div>

      {#await import('../components/PerfPanel.svelte') then m}<m.default />{/await}

      {#await import('../components/ProcessesPanel.svelte') then m}<m.default />{/await}

      <div class="cols">
        <section>
          <h3>Disques</h3>
          <table>
            <thead><tr><th>Volume</th><th>Utilisation</th><th class="num">Libre</th></tr></thead>
            <tbody>
              {#each d.disks as k}
                <tr>
                  <td><b>{k.label}</b></td>
                  {#if k.error}
                    <td colspan="2" class="muted">Introuvable : {k.path}</td>
                  {:else}
                    <td>
                      <span class="meter" role="progressbar" aria-label="{k.label} : {formatPercent(k.percent)} utilisé"
                            aria-valuenow={k.percent} aria-valuemin="0" aria-valuemax="100">
                        <span class={diskTone(k.percent)} style:width="{k.percent}%"></span>
                      </span>
                      <span class="pct">{formatPercent(k.percent)}</span>
                    </td>
                    <td class="num">{formatBytes(k.free)} sur {formatBytes(k.total)}</td>
                  {/if}
                </tr>
              {/each}
            </tbody>
          </table>

          <h3>Santé des disques</h3>
          {#if d.drives?.length}
            <table>
              <thead><tr><th>Disque</th><th>SMART</th><th class="num">Temp.</th><th class="num">Usure</th><th class="num">Erreurs</th></tr></thead>
              <tbody>
                {#each d.drives as k}
                  <tr>
                    <td><b>{k.model ?? k.device}</b> <span class="muted">{k.device}</span></td>
                    <td><span class="state {k.passed === false ? 'bad' : k.passed ? 'ok' : ''}">{k.passed === false ? 'Échec' : k.passed ? 'Bon' : '—'}</span></td>
                    <td class="num">{formatTemp(k.temperature)}</td>
                    <td class="num">{k.wear != null ? `${k.wear} %` : '—'}</td>
                    <td class="num"><span class="state {k.errors > 0 ? 'bad' : ''}">{k.errors ?? '—'}</span></td>
                  </tr>
                {/each}
              </tbody>
            </table>
          {:else}
            <p class="muted">Pas de relevé SMART : relance l'installation (install.sh) pour activer le service atoll-smart.</p>
          {/if}

          <h3>Carte graphique</h3>
          {#if gpu}
            <dl>
              <dt>Modèle</dt><dd>{gpu.name}</dd>
              <dt>Mémoire vidéo</dt><dd>{formatBytes(gpu.memory_used)} sur {formatBytes(gpu.memory_total)}</dd>
              <dt>Consommation</dt><dd>{gpu.power != null ? `${Math.round(gpu.power)} W` : '—'}{gpu.power_limit ? ` sur ${Math.round(gpu.power_limit)} W` : ''}</dd>
              {#if gpu.fan != null}<dt>Ventilateur</dt><dd>{formatPercent(gpu.fan)}</dd>{/if}
            </dl>
          {:else}
            <p class="muted">nvidia-smi n'est pas disponible dans le conteneur.</p>
          {/if}
        </section>

        <section>
          <h3>Températures</h3>
          {#if temps.length}
            <table>
              <thead><tr><th>Capteur</th><th>Puce</th><th class="num">Valeur</th></tr></thead>
              <tbody>
                {#each temps as t}
                  <tr><td>{t.label}</td><td class="muted">{t.chip}</td><td class="num"><span class="state {TONE[tempTone(t.value)]}">{formatTemp(t.value)}</span></td></tr>
                {/each}
              </tbody>
            </table>
          {:else}
            <p class="muted">Aucun capteur lisible : monte /sys en lecture seule dans le conteneur.</p>
          {/if}
        </section>
      </div>
    </div>
  {/if}
  <footer class="statusbar">
    {#if d}<span>Allumé depuis {formatDuration(d.uptime)}</span>{/if}
    <span>{span ? `Historique : ${span} min` : 'Historique en cours'}</span>
    <span class="grow"></span>
    <span class="state" class:ok={system.live} class:bad={!system.live}>{system.live ? 'En direct' : 'Hors ligne'}</span>
  </footer>
</div>

<style>
  .grow { flex: 1; }
  .view { padding: 14px; background: var(--group); }
  .charts { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 8px; }
  .cols { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 0 16px; align-items: start; }
  h3 { margin: 16px 2px 6px; font-size: 13px; font-weight: 600; }
  table { width: 100%; border-collapse: collapse; background: var(--view); border: 1px solid var(--line); border-radius: var(--radius-card); }
  th { height: 26px; padding: 0 8px; text-align: left; font-weight: 500; font-size: 12px; color: var(--muted); border-bottom: 1px solid var(--line); }
  td { height: 32px; padding: 0 8px; border-bottom: 1px solid #eceef0; }
  tr:last-child td { border-bottom: 0; }
  .num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
  .muted { color: var(--muted); }
  td:nth-child(2) { white-space: nowrap; }
  .meter { display: inline-block; vertical-align: middle; width: calc(100% - 52px); max-width: 220px; height: 8px; border: 1px solid var(--frame);
           border-radius: 2px; background: var(--view); overflow: hidden; }
  .meter span { display: block; height: 100%; background: var(--accent); }
  .meter .warn { background: var(--warn); } .meter .hot { background: var(--bad); }
  .pct { display: inline-block; width: 44px; text-align: right; font-variant-numeric: tabular-nums; }
  dl { display: grid; grid-template-columns: max-content 1fr; gap: 6px 16px; margin: 0; padding: 10px 12px; background: var(--view);
       border: 1px solid var(--line); border-radius: var(--radius-card); }
  dt { color: var(--muted); } dd { margin: 0; }
</style>
