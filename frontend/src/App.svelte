<script>
  import { store } from './lib/store.svelte.js'
  import { system } from './lib/system.svelte.js'
  import { permissions } from './lib/permissions.svelte.js'
  import { wm } from './lib/wm.svelte.js'
  import { APPS, LAUNCHABLE } from './lib/wm.js'
  import Wallpaper from './components/Wallpaper.svelte'
  import Desktop from './components/Desktop.svelte'
  import Panel from './components/Panel.svelte'
  import Window from './components/Window.svelte'
  import AppIcon from './components/AppIcon.svelte'
  import Notifications from './components/Notifications.svelte'
  import ConfirmDialog from './components/ConfirmDialog.svelte'
  import Services from './apps/Services.svelte'
  import Monitor from './apps/Monitor.svelte'
  import Files from './apps/Files.svelte'
  import Terminal from './apps/Terminal.svelte'
  import Claude from './apps/Claude.svelte'
  import Logs from './apps/Logs.svelte'
  import Preview from './apps/Preview.svelte'
  import Store from './apps/Store.svelte'

  let ask = $state(null)
  const doConfirm = () => { const { service, action } = ask; ask = null; store.run(service.name, action, true) }
  const onask = (service, action) => (ask = { service, action })

  $effect(() => {
    store.start(); system.start(); permissions.start()
    return () => { store.stop(); system.stop(); permissions.stop() }
  })

  const top = $derived(wm.focused)
  let clock = $state(new Date())
  $effect(() => { const t = setInterval(() => (clock = new Date()), 15000); return () => clearInterval(t) })
</script>

{#snippet body(win)}
  {#if win.app === 'services'}<Services {onask} />
  {:else if win.app === 'moniteur'}<Monitor />
  {:else if win.app === 'fichiers'}<Files />
  {:else if win.app === 'terminal'}<Terminal />
  {:else if win.app === 'claude'}<Claude />
  {:else if win.app === 'logs'}<Logs name={win.props.name} />
  {:else if win.app === 'store'}<Store />
  {:else if win.app === 'apercu'}<Preview path={win.props.path} entry={win.props.entry} />
  {/if}
{/snippet}

<Wallpaper />

{#if !wm.mobile}
  <Desktop />
  <main class="windows" aria-label="Fenêtres">
    {#each wm.windows as win (win.id)}
      <Window {win} title={win.props?.title}>{@render body(win)}</Window>
    {/each}
  </main>
  <Panel />
{:else}
  <!-- Téléphone : une app à la fois, en plein écran, comme Plasma Mobile. -->
  <header class="mstatus">
    <b>{clock.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })}</b>
    <span class="grow"></span>
    {#if permissions.pending.length}<span class="asks">{permissions.pending.length} demande{permissions.pending.length > 1 ? 's' : ''}</span>{/if}
    <span class="state" class:ok={store.live} class:bad={!store.live}>{store.live ? 'En ligne' : 'Hors ligne'}</span>
  </header>
  {#if top}
    <main class="mapp" aria-label={top.props?.title ?? APPS[top.app].title}>
      <header class="mtitle">
        <AppIcon app={top.app} size={22} />
        <b>{top.props?.title ?? APPS[top.app].title}</b>
        <button class="tool" onclick={() => wm.close(top.id)} aria-label="Fermer l'application">Fermer</button>
      </header>
      <div class="mbody">{@render body(top)}</div>
    </main>
  {:else}
    <main class="home" aria-label="Accueil">
      <ul>
        {#each LAUNCHABLE as k (k)}
          <li><button onclick={() => wm.open(k)}><AppIcon app={k} size={56} /><span>{APPS[k].short ?? APPS[k].title}</span></button></li>
        {/each}
      </ul>
    </main>
  {/if}
  <nav class="mnav" aria-label="Navigation">
    <button onclick={() => wm.home()} aria-label="Accueil">
      <svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true"><circle cx="11" cy="11" r="7" fill="none" stroke="currentColor" stroke-width="1.8"/></svg>
    </button>
    <span class="open">
      {#each wm.windows as w (w.id)}
        <button class:on={top?.id === w.id} onclick={() => wm.focus(w.id)} aria-label={w.props?.title ?? APPS[w.app].title}><AppIcon app={w.app} size={26} /></button>
      {/each}
    </span>
  </nav>
{/if}

<Notifications />
<ConfirmDialog {ask} onconfirm={doConfirm} oncancel={() => (ask = null)} />

<style>
  .windows { position: fixed; inset: 0; pointer-events: none; }
  .windows > :global(*) { pointer-events: auto; }
  .grow { flex: 1; }
  .mstatus { position: fixed; top: 0; left: 0; right: 0; height: 28px; display: flex; align-items: center; gap: 12px; padding: 0 12px;
             background: rgba(35,38,41,.92); color: #fff; font-size: 12.5px; z-index: 10; }
  .asks { color: #ffb36b; font-weight: 600; }
  .home { position: fixed; top: 28px; left: 0; right: 0; bottom: 56px; overflow-y: auto; padding: 24px 12px; }
  .home ul { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(4, 1fr); gap: 18px 4px; }
  .home button { width: 100%; display: flex; flex-direction: column; align-items: center; gap: 6px; border: 0; background: transparent; padding: 4px; }
  .home span { color: #fff; font-size: 12px; text-align: center; text-shadow: 0 0 3px rgba(0,0,0,.85), 0 1px 2px rgba(0,0,0,.9); }
  .mapp { position: fixed; top: 28px; left: 0; right: 0; bottom: 56px; display: flex; flex-direction: column; background: var(--win); }
  .mtitle { flex: none; height: 44px; display: flex; align-items: center; gap: 10px; padding: 0 6px 0 12px; border-bottom: 1px solid var(--line); }
  .mtitle b { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .mbody { flex: 1; min-height: 0; }
  .mnav { position: fixed; left: 0; right: 0; bottom: 0; height: 56px; display: flex; align-items: center; gap: 8px; padding: 0 10px;
          background: var(--win); border-top: 1px solid var(--line); }
  .mnav button { height: 44px; min-width: 44px; border: 1px solid transparent; border-radius: 6px; background: transparent; display: flex;
                 align-items: center; justify-content: center; color: var(--text); }
  .mnav .open { display: flex; gap: 4px; overflow-x: auto; }
  .mnav .on { background: var(--accent-soft); border-color: var(--accent-line); }
</style>
