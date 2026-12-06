<script>
  import { system } from '../lib/system.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { wm } from '../lib/wm.svelte.js'
  import { formatPercent, formatTemp, tempTone } from '../lib/format.js'

  const d = $derived(system.data?.cpu ? system.data : null)
  const run = $derived(store.services.filter((s) => s.status === 'running').length)
  const stopped = $derived(store.services.filter((s) => s.status === 'stopped').length)
  const disk = $derived((d?.disks ?? []).find((k) => !k.error))
  const tone = (p) => (p >= 90 ? 'bad' : p >= 75 ? 'warn' : 'ok')
</script>

<!-- Widgets : posés sur le fond d'écran, derrière les fenêtres. Un clic ouvre l'app correspondante. -->
<aside class="widgets" aria-label="Widgets du bureau">
  <button class="w" onclick={() => wm.activate('moniteur')}>
    <span class="k">Processeur</span>
    <b class={tone(d?.cpu.percent ?? 0)}>{formatPercent(d?.cpu.percent)}</b>
    <i style:width="{Math.min(100, d?.cpu.percent ?? 0)}%" class={tone(d?.cpu.percent ?? 0)}></i>
  </button>
  <button class="w" onclick={() => wm.activate('moniteur')}>
    <span class="k">Mémoire</span>
    <b class={tone(d?.memory?.percent ?? 0)}>{formatPercent(d?.memory?.percent)}</b>
    <i style:width="{Math.min(100, d?.memory?.percent ?? 0)}%" class={tone(d?.memory?.percent ?? 0)}></i>
  </button>
  <button class="w" onclick={() => wm.activate('moniteur')}>
    <span class="k">Température</span>
    <b class={({ hot: 'bad', warn: 'warn' })[tempTone(d?.cpu.temperature)] ?? 'ok'}>{formatTemp(d?.cpu.temperature)}</b>
  </button>
  {#if disk}
    <button class="w" onclick={() => wm.activate('moniteur')}>
      <span class="k">Disque · {disk.label}</span>
      <b class={tone(disk.percent)}>{formatPercent(disk.percent)}</b>
      <i style:width="{Math.min(100, disk.percent)}%" class={tone(disk.percent)}></i>
    </button>
  {/if}
  <button class="w" onclick={() => wm.activate('services')}>
    <span class="k">Services</span>
    <b class={stopped ? 'bad' : 'ok'}>{run} en marche</b>
    {#if stopped}<small>{stopped} arrêté{stopped > 1 ? 's' : ''}</small>{/if}
  </button>
</aside>

<style>
  .widgets { position: fixed; z-index: 0; top: calc(var(--menu-h) + 14px); right: 14px; width: 178px; display: flex; flex-direction: column; gap: 10px; }
  .w { position: relative; display: flex; flex-direction: column; gap: 2px; padding: 12px 14px 14px; border: 0; text-align: left; overflow: hidden;
       color: var(--text); background: var(--glass-solid); border-radius: var(--radius-panel); box-shadow: var(--glass-rim), var(--glass-lift); }
  @supports (backdrop-filter: blur(1px)) { .w { background: var(--glass-strong); backdrop-filter: var(--glass-filter); } }
  .k { font-size: 10.5px; font-weight: 700; letter-spacing: .09em; text-transform: uppercase; color: var(--muted); }
  b { font-family: var(--display); font-size: 24px; white-space: nowrap; font-weight: 800; letter-spacing: -.03em; line-height: 1.1; font-variant-numeric: tabular-nums; }
  small { color: var(--muted); }
  i { position: absolute; left: 0; bottom: 0; height: 5px; transition: width .6s; }
  .ok { color: var(--text); } i.ok { background: var(--ok); }
  .warn { color: var(--warn); } i.warn { background: var(--warn); }
  .bad { color: var(--bad); } i.bad { background: var(--bad); }
  @media (max-width: 1100px) { .widgets { display: none; } }
</style>
