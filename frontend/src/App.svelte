<script>
  import { store } from './lib/store.svelte.js'
  import { system } from './lib/system.svelte.js'
  import { nav, TITLES } from './lib/nav.svelte.js'
  import { filterServices, groupsOf, byGroup, formatMemory } from './lib/format.js'
  import Wallpaper from './components/Wallpaper.svelte'
  import Taskbar from './components/Taskbar.svelte'
  import Sidebar from './components/Sidebar.svelte'
  import Stat from './components/Stat.svelte'
  import ServiceRow from './components/ServiceRow.svelte'
  import Icon from './components/Icon.svelte'
  import ConfirmDialog from './components/ConfirmDialog.svelte'
  import LogsPanel from './components/LogsPanel.svelte'
  import Toasts from './components/Toasts.svelte'
  import Monitor from './components/Monitor.svelte'
  import Files from './components/Files.svelte'
  import Terminal from './components/Terminal.svelte'
  import Claude from './components/Claude.svelte'
  import PermissionPrompt from './components/PermissionPrompt.svelte'
  import { permissions } from './lib/permissions.svelte.js'

  let group = $state('Tous')
  let query = $state('')
  let ask = $state(null)
  let logsOf = $state(null)
  const doConfirm = () => { const { service, action } = ask; ask = null; store.run(service.name, action, true) }

  $effect(() => { store.start(); system.start(); permissions.start(); return () => { store.stop(); system.stop(); permissions.stop() } })

  const groups = $derived(groupsOf(store.services))
  const shown = $derived(filterServices(store.services, { group, query }))
  const t = $derived(store.totals)
  const watch = $derived(t?.watch ?? [])
  const stopped = $derived(t?.stopped ?? 0)
  const subtitle = $derived(
    t ? `${t.running} en marche${stopped ? ` · ${stopped} arrêté${stopped > 1 ? 's' : ''}` : ''}` : '',
  )
</script>

<Wallpaper />
<div class="desk">
  <main class="window" aria-label={TITLES[nav.page]}>
    <Sidebar bind:query totals={t} />
    <div class="body">
      <header class="titlebar">
        {#if nav.page === 'services'}
          <div class="tabs" role="tablist" aria-label="Groupes">
            {#each groups as g}
              <button role="tab" aria-selected={g === group} class:on={g === group} onclick={() => (group = g)}>{g}</button>
            {/each}
          </div>
        {:else}
          <span class="ttl">{TITLES[nav.page]}</span>
        {/if}
        <span class="live" class:off={!(nav.page === 'moniteur' ? system.live : store.live)} title="En direct"></span>
      </header>

      <div class="content">
        {#if nav.page === 'moniteur'}
          <Monitor />
        {:else if nav.page === 'fichiers'}
          <Files />
        {:else if nav.page === 'terminal'}
          <Terminal />
        {:else if nav.page === 'claude'}
          <Claude />
        {:else}
        <div class="head">
          <h1>Services</h1>
          <p>{subtitle}</p>
        </div>

        {#if store.error}
          <div class="banner" role="alert">
            {store.error === 'docker_unreachable' ? 'Docker est injoignable (docker-socket-proxy ne répond pas).' : "L'API ne répond pas."}
            {#if store.services.length}Les données affichées datent de la dernière mise à jour réussie.{/if}
          </div>
        {/if}

        {#if t}
          <div class="stats">
            <Stat label="En marche" value={t.running} unit="sur {t.total}" tone="ok" />
            <Stat label="À surveiller" value={watch.length} unit={watch.join(', ')} tone={watch.length ? 'warn' : ''} />
            <Stat label="Mémoire des services" value={formatMemory(t.memory_used)}
                  unit={t.memory_total ? `sur ${formatMemory(t.memory_total)}` : ''} />
          </div>
        {/if}

        {#if !store.loaded}
          <p class="empty">Chargement…</p>
        {:else if !shown.length}
          <p class="empty">{store.services.length ? 'Aucun service ne correspond.' : 'Aucun conteneur.'}</p>
        {:else}
          {#each byGroup(shown) as [name, list] (name)}
            <h2>{name}</h2>
            <ul class="card">
              {#each list as s (s.id)}<ServiceRow service={s} onask={(service, action) => (ask = { service, action })} onlogs={(sv) => (logsOf = sv.name)} />{/each}
            </ul>
          {/each}
        {/if}
        {/if}
      </div>
    </div>
  </main>

  <nav class="bottom" aria-label="Navigation">
    <button class:on={nav.page === 'services'} onclick={() => nav.go('services')}><Icon name="layers" size={19} />Services</button>
    <button class:on={nav.page === 'moniteur'} onclick={() => nav.go('moniteur')}><Icon name="pulse" size={19} />Moniteur</button>
    <button class:on={nav.page === 'fichiers'} onclick={() => nav.go('fichiers')}><Icon name="folder" size={19} />Fichiers</button>
    <button class:on={nav.page === 'terminal'} onclick={() => nav.go('terminal')}><Icon name="terminal" size={19} />Terminal</button>
    <button class:on={nav.page === 'claude'} onclick={() => nav.go('claude')}><Icon name="chat" size={19} />Claude</button>
  </nav>
</div>
<Taskbar live={store.live} />
<ConfirmDialog {ask} onconfirm={doConfirm} oncancel={() => (ask = null)} />
{#if logsOf}<LogsPanel name={logsOf} onclose={() => (logsOf = null)} />{/if}
<PermissionPrompt />
<Toasts toasts={store.toasts} />

<style>
  .desk { height: 100vh; padding: 22px 24px 86px; display: flex; justify-content: center; }
  .window { width: 100%; max-width: 1100px; display: flex; background: var(--surface); border-radius: var(--radius);
            overflow: hidden; box-shadow: 0 0 0 1px rgba(0,0,0,.09), 0 2px 4px rgba(0,0,0,.06), 0 18px 40px rgba(16,40,80,.24); }
  .body { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .titlebar { height: 52px; flex: none; display: flex; align-items: center; justify-content: center; position: relative;
              background: var(--bar); border-bottom: 1px solid var(--line); padding: 0 12px; }
  .tabs { display: flex; gap: 2px; padding: 3px; border-radius: 10px; background: rgba(0,0,0,.06); max-width: 100%; overflow-x: auto; }
  .tabs button { height: 32px; padding: 0 16px; border: 0; border-radius: 8px; background: transparent; color: var(--muted); white-space: nowrap; }
  .tabs button.on { background: #fff; color: var(--text); font-weight: 600; box-shadow: 0 1px 2px rgba(0,0,0,.12); }
  .ttl { font-weight: 600; }
  .live { position: absolute; right: 18px; width: 9px; height: 9px; border-radius: 50%; background: #33d17a; }
  .live.off { background: #c01c28; }
  .content { flex: 1; overflow-y: auto; padding: 20px 24px; display: flex; flex-direction: column; gap: 16px; }
  .content > :global(*) { flex: none; }
  h1 { margin: 0; font-size: 22px; letter-spacing: -.2px; }
  .head p { margin: 2px 0 0; color: var(--muted); font-size: 13px; }
  h2 { margin: 2px 0 -6px 4px; font-size: 13px; font-weight: 600; color: var(--muted); }
  .stats { display: flex; gap: 12px; }
  .card { list-style: none; margin: 0; padding: 0; background: #fff; border-radius: 12px; box-shadow: 0 0 0 1px var(--line); overflow: hidden; }
  .banner { background: rgba(255,120,0,.12); color: #8a3300; padding: 10px 14px; border-radius: 10px; }
  .empty { color: var(--muted); text-align: center; padding: 40px 0; }
  .bottom { display: none; }

  @media (max-width: 767px) {
    .desk { padding: 0; display: block; }
    .window { max-width: none; height: calc(100vh - 72px); border-radius: 0; box-shadow: none; }
    .titlebar { justify-content: flex-start; }
    .content { padding: 14px; }
    .stats { flex-direction: column; gap: 8px; }
    .bottom { display: flex; position: fixed; left: 0; right: 0; bottom: 0; height: 72px; justify-content: space-around;
              align-items: center; background: var(--bar); border-top: 1px solid var(--line); }
    .bottom button { border: 0; background: transparent; display: flex; flex-direction: column; align-items: center; gap: 4px; font-size: 12px; color: var(--muted); min-width: 56px; min-height: 44px; }
    .bottom .on { color: var(--accent); font-weight: 600; }
  }
</style>
