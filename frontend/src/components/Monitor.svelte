<script>
  import { system } from '../lib/system.svelte.js'
  import { formatBytes, formatPercent, formatDuration, formatTemp, tempTone, diskTone } from '../lib/format.js'
  import Ring from './Ring.svelte'
  import Sparkline from './Sparkline.svelte'

  const d = $derived(system.data)
  const gpu = $derived(d?.gpus?.[0])
  const hist = $derived(d?.history ?? [])
  const span = $derived(hist.length > 1 ? Math.max(1, Math.round((hist.at(-1).t - hist[0].t) / 60)) : 0)
  const col = (k) => hist.map((p) => p[k])
  const last = (k) => hist.at(-1)?.[k] ?? null
  const hottest = $derived(
    d ? Math.max(0, ...d.temperatures.map((t) => t.value), gpu?.temperature ?? 0) || null : null,
  )
  const temps = $derived(
    d ? [...d.temperatures, ...(gpu?.temperature != null ? [{ chip: 'nvidia', label: gpu.name, value: gpu.temperature }] : [])] : [],
  )
  const subtitle = $derived(
    d
      ? [`En marche depuis ${formatDuration(d.uptime)}`, d.cpu.cores && `${d.cpu.cores} cœurs`,
         d.cpu.load && `charge ${d.cpu.load[0].toLocaleString('fr-FR')}`].filter(Boolean).join(' · ')
      : '',
  )
  const TEMP_COLOR = { ok: '#e66100', warn: '#e66100', hot: '#c01c28' }
</script>

<div class="head"><h1>Moniteur</h1><p>{subtitle}</p></div>

{#if !d}
  <p class="empty">{system.failed ? "L'API ne répond pas." : 'Premier relevé en cours…'}</p>
{:else}
  <div class="rings">
    <Ring value={d.cpu.percent} color="#2f7de1" label="Processeur" sub={formatTemp(d.cpu.temperature)} />
    <Ring value={d.memory?.percent} color="#26a269" label="Mémoire"
          sub={d.memory ? `${formatBytes(d.memory.used)} sur ${formatBytes(d.memory.total)}` : ''} />
    <Ring value={gpu?.utilization} color="#9141ac" label="GPU" sub={gpu ? gpu.name.replace(/^NVIDIA (GeForce )?/, '') : 'Aucun GPU'} />
    <Ring value={hottest} max={100} color={TEMP_COLOR[tempTone(hottest)] ?? '#e66100'} label="Température"
          text={hottest == null ? '—' : Math.round(hottest) + '°'} sub="la plus chaude" />
  </div>

  <section class="card pad">
    <div class="spark">
      <Sparkline values={col('cpu')} color="#2f7de1" label="Processeur" now={formatPercent(last('cpu'))} />
      <Sparkline values={col('mem')} color="#26a269" label="Mémoire" now={formatPercent(last('mem'))} />
      <Sparkline values={col('gpu')} color="#9141ac" label="GPU" now={formatPercent(last('gpu'))} />
      <Sparkline values={col('temp')} color="#e66100" label="Température" now={formatTemp(last('temp'))} />
    </div>
    <small>{span ? `Les ${span} dernière${span > 1 ? 's' : ''} minute${span > 1 ? 's' : ''}` : 'Relevé en cours…'}</small>
  </section>

  <div class="cols">
    <div>
      <h2>Disques</h2>
      <ul class="card">
        {#each d.disks as k}
          <li class="row">
            {#if k.error}
              <div class="grow"><div class="name">{k.label}</div><div class="sub">Introuvable : {k.path}</div></div>
              <span class="badge off">Indisponible</span>
            {:else}
              <div class="grow">
                <div class="line"><span class="name">{k.label}</span><span class="sub">{formatBytes(k.free)} libres sur {formatBytes(k.total)}</span></div>
                <div class="bar" role="progressbar" aria-label="{k.label} : {formatPercent(k.percent)} utilisé"
                     aria-valuenow={k.percent} aria-valuemin="0" aria-valuemax="100">
                  <div class="fill {diskTone(k.percent)}" style:width="{k.percent}%"></div>
                </div>
              </div>
              <span class="pct">{formatPercent(k.percent)}</span>
            {/if}
          </li>
        {/each}
      </ul>

      {#if gpu}
        <h2>Carte graphique</h2>
        <div class="card pad gpu">
          <div class="line"><span class="name">{gpu.name}</span><span class="sub">{formatTemp(gpu.temperature)}</span></div>
          <div class="line"><span class="sub">Mémoire vidéo</span><span class="sub">{formatBytes(gpu.memory_used)} sur {formatBytes(gpu.memory_total)}</span></div>
          <div class="bar"><div class="fill ok" style:width="{gpu.memory_total ? (gpu.memory_used / gpu.memory_total) * 100 : 0}%"></div></div>
          <div class="line"><span class="sub">Consommation</span><span class="sub">{gpu.power != null ? `${Math.round(gpu.power)} W` : '—'}{gpu.power_limit ? ` sur ${Math.round(gpu.power_limit)} W` : ''}</span></div>
          {#if gpu.fan != null}<div class="line"><span class="sub">Ventilateur</span><span class="sub">{formatPercent(gpu.fan)}</span></div>{/if}
        </div>
      {:else}
        <h2>Carte graphique</h2>
        <p class="note">Aucun GPU NVIDIA détecté (nvidia-smi indisponible dans le conteneur).</p>
      {/if}
    </div>

    <div>
      <h2>Températures</h2>
      {#if temps.length}
        <ul class="card">
          {#each temps as t}
            <li class="row">
              <div class="grow"><div class="name">{t.label}</div><div class="sub">{t.chip}</div></div>
              <span class="badge {tempTone(t.value)}">{formatTemp(t.value)}</span>
            </li>
          {/each}
        </ul>
      {:else}
        <p class="note">Aucun capteur lisible. Monte /sys en lecture seule dans le conteneur.</p>
      {/if}
    </div>
  </div>
{/if}

<style>
  h1 { margin: 0; font-size: 22px; letter-spacing: -.2px; }
  .head p { margin: 2px 0 0; color: var(--muted); }
  h2 { margin: 14px 0 8px 4px; font-size: 13px; font-weight: 600; color: var(--muted); }
  .rings { display: flex; gap: 12px; }
  .card { list-style: none; margin: 0; padding: 0; background: #fff; border-radius: 12px; box-shadow: 0 0 0 1px var(--line); overflow: hidden; }
  .pad { padding: 14px 16px; }
  .spark { display: grid; grid-template-columns: repeat(2, 1fr); gap: 14px 24px; }
  section small { display: block; margin-top: 10px; color: var(--muted); font-size: 12px; }
  .cols { display: grid; grid-template-columns: 1.3fr 1fr; gap: 0 16px; align-items: start; }
  .row { display: flex; align-items: center; gap: 12px; min-height: 52px; padding: 8px 16px; border-bottom: 1px solid var(--line); }
  .row:last-child { border-bottom: 0; }
  .grow { flex: 1; min-width: 0; }
  .line { display: flex; justify-content: space-between; gap: 12px; margin-bottom: 4px; }
  .gpu .line { margin: 6px 0; }
  .name { font-weight: 600; font-size: 13.5px; }
  .sub { font-size: 12px; color: var(--muted); }
  .pct { width: 48px; text-align: right; font-weight: 600; }
  .bar { height: 6px; border-radius: 3px; background: rgba(0,0,0,.08); overflow: hidden; }
  .fill { height: 100%; border-radius: 3px; background: var(--accent); }
  .fill.warn { background: #e66100; } .fill.hot { background: #c01c28; }
  .badge { flex: none; font-size: 12px; font-weight: 600; padding: 3px 10px; border-radius: 999px; }
  .ok { background: rgba(51,209,122,.16); color: #1a7f4b; }
  .badge.warn { background: rgba(255,120,0,.15); color: #a33b00; }
  .badge.hot { background: rgba(224,27,36,.14); color: #a3161f; }
  .badge.off { background: rgba(0,0,0,.07); color: var(--muted); }
  .fill.ok { background: var(--accent); }
  .empty, .note { color: var(--muted); text-align: center; padding: 24px 0; margin: 0; }
  .note { text-align: left; padding: 4px; font-size: 12.5px; }
  @media (max-width: 767px) {
    .rings { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
    .cols { grid-template-columns: 1fr; }
    .spark { grid-template-columns: 1fr; }
  }
</style>
