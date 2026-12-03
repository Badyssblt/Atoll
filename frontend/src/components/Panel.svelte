<script>
  import AppIcon from './AppIcon.svelte'
  import Icon from './Icon.svelte'
  import Launcher from './Launcher.svelte'
  import { APPS, LAUNCHABLE } from '../lib/wm.js'
  import { wm } from '../lib/wm.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { system } from '../lib/system.svelte.js'
  import { permissions } from '../lib/permissions.svelte.js'
  import { formatTemp } from '../lib/format.js'

  let launcher = $state(false)
  // Applis épinglées, puis fenêtres ouvertes qui ne sont pas des applis (journaux, aperçus).
  const extra = $derived(wm.windows.filter((w) => APPS[w.app].hidden))
  const focused = $derived(wm.focused?.id)
  const temp = $derived(system.data?.history?.at(-1)?.temp ?? null)
  let now = $state(new Date())
  $effect(() => { const t = setInterval(() => (now = new Date()), 15000); return () => clearInterval(t) })

  const keys = (e) => { if (e.altKey && e.key === 'F1') { e.preventDefault(); launcher = !launcher } }
  const asks = $derived(permissions.pending.length)
</script>

<svelte:window onkeydown={keys} />

<nav class="panel" aria-label="Panneau">
  <button class="kicker" class:on={launcher} onclick={() => (launcher = !launcher)} aria-label="Lanceur d'applications" title="Applications (Alt+F1)">
    <svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true">
      <rect x="2" y="2" width="8" height="8" rx="2" fill="#2f7de1"/><rect x="12" y="2" width="8" height="8" rx="2" fill="#31363b"/>
      <rect x="2" y="12" width="8" height="8" rx="2" fill="#31363b"/><rect x="12" y="12" width="8" height="8" rx="2" fill="#31363b"/>
    </svg>
  </button>
  <span class="sep"></span>
  <div class="tasks">
    {#each LAUNCHABLE as k (k)}
      {@const w = wm.get(k)}
      <button class="task" class:open={w} class:active={focused === k} onclick={() => wm.activate(k)}
              title={APPS[k].title} aria-label="{APPS[k].title}{w ? (w.min ? ' (réduite)' : ' (ouverte)') : ''}">
        <AppIcon app={k} size={26} />
        {#if k === 'claude' && asks}<b class="count">{asks}</b>{/if}
      </button>
    {/each}
    {#each extra as w (w.id)}
      <button class="task wide open" class:active={focused === w.id} onclick={() => (focused === w.id ? wm.minimize(w.id) : wm.focus(w.id))}
              title={w.props?.title ?? APPS[w.app].title}>
        <AppIcon app={w.app} size={22} /><span>{w.props?.title ?? APPS[w.app].title}</span>
      </button>
    {/each}
  </div>
  <span class="tray">
    {#if asks}
      <button class="ask" onclick={() => wm.open('claude')} title="Claude attend une réponse">
        <Icon name="shield" size={15} color="#c25a12" />{asks} demande{asks > 1 ? 's' : ''}
      </button>
    {/if}
    {#if temp != null}<span title="Température la plus chaude">{formatTemp(temp)}</span>{/if}
    <span class="state" class:ok={store.live} class:bad={!store.live} title={store.live ? 'Connecté au serveur' : 'Connexion perdue'}>
      {store.live ? 'En ligne' : 'Hors ligne'}
    </span>
    <span class="clock"><b>{now.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })}</b>
      <small>{now.toLocaleDateString('fr-FR', { weekday: 'short', day: 'numeric', month: 'short' })}</small></span>
  </span>
</nav>
{#if launcher}<Launcher onclose={() => (launcher = false)} />{/if}

<style>
  .panel { position: fixed; z-index: 800; left: 8px; right: 8px; bottom: 8px; height: 44px; display: flex; align-items: center; gap: 2px;
           padding: 0 4px; background: var(--win); border-radius: var(--radius); box-shadow: 0 0 0 1px rgba(0,0,0,.2), 0 4px 14px rgba(0,0,0,.25); }
  button { border: 1px solid transparent; background: transparent; border-radius: 4px; cursor: default; }
  .kicker { width: 40px; height: 36px; display: flex; align-items: center; justify-content: center; }
  .kicker:hover, .kicker.on { background: var(--accent-soft); border-color: var(--accent-line); }
  .sep { width: 1px; height: 24px; background: var(--line); margin: 0 4px; }
  .tasks { flex: 1; display: flex; align-items: center; gap: 2px; min-width: 0; overflow: hidden; }
  .task { position: relative; height: 38px; min-width: 42px; display: flex; align-items: center; justify-content: center; gap: 8px; padding: 0 8px; }
  .task:hover { background: rgba(0,0,0,.06); }
  .task.open::after { content: ''; position: absolute; left: 50%; bottom: 0; width: 14px; height: 3px; margin-left: -7px; border-radius: 2px; background: #9aa0a6; }
  .task.active { background: var(--accent-soft); border-color: var(--accent-line); }
  .task.active::after { width: 24px; margin-left: -12px; background: var(--accent); }
  .task.wide { max-width: 200px; } .task.wide span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .count { position: absolute; top: 1px; right: 3px; min-width: 16px; height: 16px; padding: 0 4px; border-radius: 8px; background: var(--bad);
           color: #fff; font-size: 10.5px; line-height: 16px; text-align: center; }
  .tray { display: flex; align-items: center; gap: 14px; padding: 0 6px 0 10px; font-size: 12.5px; }
  .ask { display: flex; align-items: center; gap: 6px; height: 30px; padding: 0 8px; color: #8a3d06; font-weight: 600; }
  .ask:hover { background: rgba(0,0,0,.06); }
  .clock { display: flex; flex-direction: column; align-items: center; line-height: 1.15; min-width: 64px; }
  .clock small { color: var(--muted); font-size: 11px; }
</style>
