<script>
  import Icon from './Icon.svelte'
  import { nav, TITLES } from '../lib/nav.svelte.js'
  import { system } from '../lib/system.svelte.js'
  import { sparkPath, formatTemp } from '../lib/format.js'
  let { live } = $props()
  const apps = [
    ['layers', '#3584e4', 'services'], ['pulse', '#26a269', 'moniteur'], ['folder', '#4a9fe6', 'fichiers'],
    ['terminal', '#2b2d33', 'terminal'], ['chat', '#e66100', 'claude'], ['git', '#9141ac'],
  ]
  const temps = $derived((system.data?.history ?? []).map((p) => p.temp))
  const temp = $derived(temps.at(-1) ?? null)
  let now = $state(new Date())
  $effect(() => { const t = setInterval(() => (now = new Date()), 20000); return () => clearInterval(t) })
  const hhmm = $derived(now.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' }))
  const date = $derived(now.toLocaleDateString('fr-FR'))
</script>

<nav class="bar" aria-label="Barre des tâches">
  <span class="launcher" aria-hidden="true">
    <svg width="24" height="24" viewBox="0 0 24 24"><circle cx="6" cy="6" r="2.6" fill="#2f7de1"/><circle cx="18" cy="6" r="2.6" fill="#e66100"/><circle cx="6" cy="18" r="2.6" fill="#2ec27e"/><circle cx="18" cy="18" r="2.6" fill="#9141ac"/><circle cx="12" cy="12" r="2.2" fill="#1d2126"/></svg>
  </span>
  <span class="sep"></span>
  {#each apps as [icon, tint, page]}
    {@const active = page && nav.page === page}
    <button class="app" class:active disabled={!page} onclick={() => nav.go(page)}
            aria-label={page ? TITLES[page] : 'Bientôt disponible'} title={page ? TITLES[page] : 'Bientôt disponible'}>
      <span class="tile" style:background={tint}><Icon name={icon} size={17} color="#fff" /></span>
      {#if active}<i></i>{/if}
    </button>
  {/each}
  <span class="grow"></span>
  {#if temp != null}
    <span class="temp" title="Température la plus chaude">
      <svg width="30" height="16" viewBox="0 0 30 16" aria-hidden="true"><path d={sparkPath(temps.slice(-20), 30, 14, Math.max(100, ...temps))} fill="none" stroke="#2f7de1" stroke-width="1.6" /></svg>{formatTemp(temp)}
    </span>
  {/if}
  <span class="live" title={live ? 'Données en direct' : 'Connexion perdue'}>
    <span class="dot pulse" class:off={!live}></span>{live ? 'En direct' : 'Hors ligne'}
  </span>
  <span class="clock"><b>{hhmm}</b><small>{date}</small></span>
</nav>

<style>
  .bar { position: fixed; left: 10px; right: 10px; bottom: 10px; height: 56px; padding: 0 6px;
         display: flex; align-items: center; gap: 4px; border-radius: 14px; background: #f6f8fb;
         box-shadow: 0 0 0 1px var(--line), 0 8px 24px rgba(16,40,80,.22); }
  .launcher { width: 48px; height: 46px; display: flex; align-items: center; justify-content: center; }
  .sep { width: 1px; height: 26px; background: rgba(0,0,0,.1); margin: 0 6px; }
  button.app { border: 0; background: transparent; padding: 0; }
  .app:disabled { opacity: .85; }
  .temp { display: flex; align-items: center; gap: 6px; font-size: 12.5px; padding-right: 18px; }
  .app { position: relative; width: 48px; height: 46px; border-radius: 9px; display: flex;
         align-items: center; justify-content: center; }
  .app.active { background: rgba(0,0,0,.07); }
  .tile { width: 32px; height: 32px; border-radius: 9px; display: flex; align-items: center;
          justify-content: center; box-shadow: inset 0 -2px 0 rgba(0,0,0,.12); }
  i { position: absolute; bottom: 2px; left: 14px; width: 20px; height: 3px; border-radius: 2px; background: var(--accent); }
  .grow { flex: 1; }
  .live { display: flex; align-items: center; gap: 8px; font-size: 12.5px; padding-right: 14px; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: #33d17a; }
  .dot.off { background: #c01c28; animation: none; }
  .clock { display: flex; flex-direction: column; text-align: center; line-height: 1.2; padding: 0 10px; }
  .clock b { font-size: 14px; } .clock small { font-size: 11.5px; color: var(--muted); }
  @media (max-width: 767px) { .bar { display: none; } }
</style>
