<script>
  import { onMount } from 'svelte'
  import Chart from './Chart.svelte'
  import { session } from '../lib/auth.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { MODE_INFO, MODE_ORDER, PERIODS, covered, modeText, tempStats } from '../lib/perf.js'
  import { formatTemp } from '../lib/format.js'

  let d = $state(null)
  let hours = $state(24)
  let busy = $state(false)

  async function load() {
    try {
      const r = await fetch(`/api/perf?hours=${hours}`)
      if (r.ok) d = await r.json()
    } catch { /* hors ligne : on garde le dernier relevé */ }
  }
  onMount(() => {
    load()
    const t = setInterval(load, 20000)
    return () => clearInterval(t)
  })

  async function pick(mode) {
    busy = true
    try {
      const r = await fetch('/api/perf/mode', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ mode }) })
      if (!r.ok) store.toast((await r.json().catch(() => ({}))).detail ?? 'Réglage refusé', 'err')
      else store.toast(`Mode ${MODE_INFO[mode].label.toLowerCase()} activé`)
    } catch { store.toast('Le serveur ne répond pas.', 'err') } finally {
      busy = false
      setTimeout(load, 1500)   // le service de l'hôte écrit dans /sys, Atoll relit l'état juste après
    }
  }
  const admin = $derived(!session.enabled || session.admin)
  const stats = $derived(tempStats(d?.series))
  const can = $derived(d?.can_set && admin && !busy)
</script>

{#if d}
  <div class="perf">
    <figure class="curve">
      <div class="top">
        <b>Température sur la durée</b>
        <span class="seg" role="group" aria-label="Période">
          {#each PERIODS as p}
            <button class:on={hours === p.hours} onclick={() => { hours = p.hours; load() }}>{p.label}</button>
          {/each}
        </span>
      </div>
      {#if d.series.length > 1}
        <Chart values={d.series.map((p) => p.temp)} color="#e67e22" label="Capteur le plus chaud" now={formatTemp(d.series.at(-1).temp)}
               sub={stats ? `max ${formatTemp(stats.max)} · moyenne ${formatTemp(stats.avg)} · min ${formatTemp(stats.min)} · ${covered(d.series)} relevés` : ''} />
      {:else}
        <p class="muted">Le relevé commence : une mesure par minute, gardée 7 jours.</p>
      {/if}
    </figure>

    <div class="mode">
      <b>Performance du processeur</b>
      <span class="seg" role="radiogroup" aria-label="Performance du processeur">
        {#each MODE_ORDER as m}
          <button role="radio" aria-checked={d.mode === m} class:on={d.mode === m} disabled={!can} title={MODE_INFO[m].hint} onclick={() => pick(m)}>{MODE_INFO[m].label}</button>
        {/each}
      </span>
      <p class="muted">{modeText(d)}{#if d.driver && !d.can_set} {d.read_only ? 'Mode lecture seule.' : "Pas activé : relance la commande d'installation d'Atoll sur le serveur."}{:else if d.driver && !admin} Réservé à l'administrateur.{/if}</p>
    </div>
  </div>
{/if}

<style>
  .perf { display: grid; grid-template-columns: minmax(0, 2fr) minmax(220px, 1fr); gap: 28px; margin-top: 18px; align-items: start; }
  .curve, .mode { margin: 0; padding: 14px 2px 4px; border-top: .5px solid var(--line); display: flex; flex-direction: column; gap: 8px; min-width: 0; }
  .curve :global(figure) { border: 0; padding: 0; }
  .top { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
  .seg { display: inline-flex; padding: 2px; border-radius: 999px; background: color-mix(in srgb, var(--text) 7%, transparent); }
  .seg button { height: 24px; border: 0; background: transparent; padding: 0 11px; border-radius: 999px; font-size: 12px; cursor: var(--cur-arrow); color: var(--muted); }
  .seg button.on { background: var(--view); color: var(--text); box-shadow: 0 1px 2px rgba(0,0,0,.18), 0 0 0 .5px rgba(0,0,0,.06); } .seg button:disabled:not(.on) { opacity: .5; }
  .muted { margin: 0; color: var(--muted); font-size: 12px; line-height: 1.45; }
  @media (max-width: 767px) { .perf { grid-template-columns: 1fr; } }
</style>
