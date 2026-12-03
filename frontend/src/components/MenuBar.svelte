<script>
  import Icon from './Icon.svelte'
  import Calendar from './Calendar.svelte'
  import { APPS, LAUNCHABLE } from '../lib/wm.js'
  import { wm } from '../lib/wm.svelte.js'
  import { shell } from '../lib/ui.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { system } from '../lib/system.svelte.js'
  import { permissions } from '../lib/permissions.svelte.js'
  import { session } from '../lib/auth.svelte.js'
  import { formatTemp } from '../lib/format.js'

  let open = $state(null) // menu ouvert : 'home' | 'app' | 'win' | 'go'
  const top = $derived(wm.focused)
  const appName = $derived(top ? APPS[top.app].title : 'Bureau')
  const temp = $derived(system.data?.history?.at(-1)?.temp ?? null)
  const asks = $derived(permissions.pending.length)
  let now = $state(new Date())
  $effect(() => { const t = setInterval(() => (now = new Date()), 15000); return () => clearInterval(t) })

  const act = (fn) => () => { open = null; fn() }
  const toggle = (k) => { open = open === k ? null : k; shell.center = false }
  // Survol d'un autre titre de menu pendant qu'un menu est ouvert : on bascule, comme sur macOS.
  const slide = (k) => { if (open && open !== k) open = k }
  function keys(e) {
    const mod = e.metaKey || e.ctrlKey
    if (e.key === 'Escape') { open = null; shell.closeAll() }
    else if (mod && e.code === 'Space') { e.preventDefault(); shell.launchpad = false; shell.spotlight = !shell.spotlight }
    else if (e.altKey && e.key === 'F1') { e.preventDefault(); shell.spotlight = false; shell.launchpad = !shell.launchpad }
  }
  const time = (d) => d.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })
</script>

<svelte:window onkeydown={keys} />

<header class="bar" role="menubar" aria-label="Barre de menus">
  <div class="m">
    <button class="t logo" class:on={open === 'home'} onclick={() => toggle('home')} onpointerenter={() => slide('home')} aria-haspopup="menu" aria-expanded={open === 'home'} aria-label="Menu homelab">
      <svg width="15" height="15" viewBox="0 0 16 16" aria-hidden="true"><path d="M2 7.2 8 2l6 5.2V14H2z" fill="currentColor"/><rect x="6.3" y="9" width="3.4" height="5" fill="#fff" opacity=".9"/></svg>
    </button>
    {#if open === 'home'}
      <div class="menu" role="menu">
        <p class="info"><b>homelab</b><br>{store.readOnly ? 'Lecture seule : aucune action possible' : 'Actions autorisées, inscrites au journal'}</p>
        <hr>
        {#if session.enabled}
          <p class="info">{session.admin ? `Connecté : ${session.user} (administrateur)` : 'Session invitée : dossier partagé en lecture seule'}</p>
          {#if session.admin}
            <button role="menuitem" onclick={act(() => session.logout())}>Se déconnecter</button>
          {:else}
            <button role="menuitem" onclick={act(() => (shell.login = true))}>Se connecter…</button>
          {/if}
          <hr>
        {/if}
        <button role="menuitem" onclick={act(() => (shell.center = true))}>État du serveur…</button>
        <button role="menuitem" onclick={act(() => wm.open('store'))}>Centre d'apps…</button>
        <hr>
        <button role="menuitem" onclick={act(() => wm.home())}>Tout placer dans le Dock</button>
      </div>
    {/if}
  </div>

  <div class="m">
    <button class="t name" class:on={open === 'app'} onclick={() => toggle('app')} onpointerenter={() => slide('app')} aria-haspopup="menu" aria-expanded={open === 'app'}>{appName}</button>
    {#if open === 'app'}
      <div class="menu" role="menu">
        {#if top}
          <p class="info">{APPS[top.app].about ?? APPS[top.app].title}</p>
          <hr>
          <button role="menuitem" onclick={act(() => wm.close(top.id))}>Fermer {APPS[top.app].short ?? APPS[top.app].title}<kbd>Alt F4</kbd></button>
        {:else}
          <p class="info">Aucune fenêtre ouverte.</p>
          <hr>
          <button role="menuitem" onclick={act(() => (shell.launchpad = true))}>Ouvrir le Launchpad<kbd>Alt F1</kbd></button>
        {/if}
      </div>
    {/if}
  </div>

  <div class="m">
    <button class="t" class:on={open === 'win'} onclick={() => toggle('win')} onpointerenter={() => slide('win')} aria-haspopup="menu" aria-expanded={open === 'win'}>Fenêtre</button>
    {#if open === 'win'}
      <div class="menu" role="menu">
        <button role="menuitem" disabled={!top} onclick={act(() => wm.minimize(top.id))}>Placer dans le Dock</button>
        <button role="menuitem" disabled={!top} onclick={act(() => wm.toggleMax(top.id))}>{top?.max ? 'Restaurer la taille' : 'Agrandir'}</button>
        <button role="menuitem" disabled={!top} onclick={act(() => wm.close(top.id))}>Fermer la fenêtre</button>
        {#if wm.windows.length}
          <hr>
          {#each wm.windows as w (w.id)}
            <button role="menuitemradio" aria-checked={top?.id === w.id} onclick={act(() => wm.focus(w.id))}>
              <span class="check">{top?.id === w.id ? '✓' : w.min ? '◇' : ''}</span>{w.props?.title ?? APPS[w.app].title}
            </button>
          {/each}
        {/if}
      </div>
    {/if}
  </div>

  <div class="m">
    <button class="t" class:on={open === 'go'} onclick={() => toggle('go')} onpointerenter={() => slide('go')} aria-haspopup="menu" aria-expanded={open === 'go'}>Aller</button>
    {#if open === 'go'}
      <div class="menu" role="menu">
        {#each LAUNCHABLE as k (k)}
          <button role="menuitem" onclick={act(() => wm.activate(k))}>{APPS[k].title}</button>
        {/each}
        <hr>
        <button role="menuitem" onclick={act(() => (shell.spotlight = true))}>Rechercher…<kbd>Ctrl Espace</kbd></button>
      </div>
    {/if}
  </div>

  <span class="grow"></span>

  {#if asks}
    <button class="t ask" onclick={() => wm.activate('claude')} title="Claude attend une réponse">
      <Icon name="shield" size={14} />{asks} demande{asks > 1 ? 's' : ''}
    </button>
  {/if}
  {#if temp != null}<span class="t plain" title="Température la plus chaude">{formatTemp(temp)}</span>{/if}
  <span class="t plain" title={store.live ? 'Docker : données en direct' : 'Docker injoignable'}>
    <span class="dot" class:bad={!store.live}></span>
  </span>
  {#if session.enabled}
    <button class="t user" class:admin={session.admin} onclick={() => { open = null; session.admin ? session.logout() : (shell.login = true) }}
            title={session.admin ? 'Connecté en administrateur : cliquer pour se déconnecter' : 'Session invitée : cliquer pour se connecter'}>
      <Icon name={session.admin ? 'shield' : 'home'} size={13} />{session.admin ? session.user : 'Invité'}
    </button>
  {/if}
  <button class="t" onclick={() => { open = null; shell.spotlight = !shell.spotlight }} aria-label="Rechercher (Ctrl+Espace)" title="Rechercher (Ctrl+Espace)">
    <Icon name="search" size={14} />
  </button>
  <button class="t clock" class:on={shell.center} onclick={() => { open = null; shell.center = !shell.center }}
          aria-label="Centre de notifications" aria-expanded={shell.center}>
    {now.toLocaleDateString('fr-FR', { weekday: 'short', day: 'numeric', month: 'short' })}&nbsp;&nbsp;{time(now)}
  </button>
</header>

{#if open}
  <!-- svelte-ignore a11y_no_static_element_interactions, a11y_click_events_have_key_events -->
  <div class="catch" onclick={() => (open = null)}></div>
{/if}

{#if shell.center}
  <!-- svelte-ignore a11y_no_static_element_interactions, a11y_click_events_have_key_events -->
  <div class="catch" onclick={() => (shell.center = false)}></div>
  <aside class="center" aria-label="Centre de notifications">
    <section class="widget"><Calendar /></section>
    <section class="widget">
      <h3>Serveur</h3>
      <ul class="status">
        <li><span class="state" class:ok={store.live} class:bad={!store.live}>Docker</span><small>{store.live ? 'Données en direct' : 'Injoignable'}</small></li>
        <li><span class="state" class:ok={system.live} class:bad={!system.live}>Moniteur</span><small>{system.live ? 'Relevés en direct' : 'Injoignable'}</small></li>
        <li><span class="state" class:ok={permissions.enabled} class:warn={!permissions.enabled}>Demandes de Claude</span><small>{permissions.enabled ? `${asks} en attente` : 'Hook non configuré'}</small></li>
        <li><span class="state" class:warn={store.readOnly} class:ok={!store.readOnly}>Actions</span><small>{store.readOnly ? 'Lecture seule' : 'Autorisées'}</small></li>
      </ul>
    </section>
    <section class="widget">
      <div class="h3row"><h3>Notifications</h3>{#if store.history.length}<button class="tool" onclick={() => (store.history = [])}>Tout effacer</button>{/if}</div>
      {#if store.history.length}
        <ul class="hist">
          {#each store.history as n (n.id)}
            <li class:err={n.tone === 'err'}><span>{n.text}</span><time>{time(n.at)}</time></li>
          {/each}
        </ul>
      {:else}
        <p class="none">Aucune notification.</p>
      {/if}
    </section>
  </aside>
{/if}

<style>
  .bar { position: fixed; z-index: 900; top: 0; left: 0; right: 0; height: 26px; display: flex; align-items: center; gap: 0; padding: 0 8px;
         background: rgba(246,246,246,.92); border-bottom: .5px solid rgba(0,0,0,.18); color: #1d1d1f; font-size: 13px; user-select: none; }
  @supports (backdrop-filter: blur(1px)) { .bar { background: rgba(246,246,246,.72); backdrop-filter: blur(30px) saturate(1.8); } }
  .m { position: relative; }
  .t { height: 22px; display: inline-flex; align-items: center; gap: 5px; padding: 0 9px; border: 0; border-radius: 5px; background: transparent;
       white-space: nowrap; cursor: default; }
  button.t:hover, .t.on { background: rgba(0,0,0,.1); }
  .logo { padding: 0 11px; }
  .name { font-weight: 700; }
  .plain { padding: 0 6px; }
  .grow { flex: 1; }
  .ask { color: #a1450a; font-weight: 600; }
  .user { color: var(--muted); }
  .user.admin { color: #1d5fae; font-weight: 600; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ok); }
  .dot.bad { background: var(--bad); }
  .clock { font-variant-numeric: tabular-nums; }

  .catch { position: fixed; inset: 0; z-index: 890; }
  .menu { position: absolute; z-index: 910; top: 24px; left: 0; min-width: 230px; padding: 5px; display: flex; flex-direction: column;
          background: rgba(250,250,250,.97); border-radius: 8px; box-shadow: 0 0 0 .5px rgba(0,0,0,.25), 0 10px 30px rgba(0,0,0,.22); }
  @supports (backdrop-filter: blur(1px)) { .menu { background: rgba(246,246,246,.82); backdrop-filter: blur(30px) saturate(1.8); } }
  .menu button { display: flex; align-items: center; height: 22px; padding: 0 10px; border: 0; border-radius: 4px; background: transparent;
                 text-align: left; white-space: nowrap; cursor: default; }
  .menu button:hover:not(:disabled), .menu button:focus-visible { background: var(--accent); color: #fff; outline: 0; }
  .menu button:disabled { color: #b0b0b5; }
  .menu kbd { margin-left: auto; padding-left: 24px; font: inherit; color: var(--faint); }
  .menu button:hover kbd { color: rgba(255,255,255,.8); }
  .check { width: 16px; flex: none; }
  .info { margin: 0; padding: 4px 10px; max-width: 280px; color: var(--muted); font-size: 12px; line-height: 1.4; }
  .info b { color: var(--text); font-size: 13px; }
  hr { border: 0; border-top: .5px solid rgba(0,0,0,.15); margin: 5px 8px; }

  .center { position: fixed; z-index: 895; top: 32px; right: 8px; bottom: 8px; width: 344px; display: flex; flex-direction: column; gap: 10px;
            overflow: hidden auto; padding: 2px; }
  .widget { flex: none; padding: 12px 14px; background: rgba(250,250,250,.96); border-radius: 18px; box-shadow: 0 0 0 .5px rgba(0,0,0,.2), 0 8px 24px rgba(0,0,0,.18); }
  @supports (backdrop-filter: blur(1px)) { .widget { background: rgba(246,246,246,.8); backdrop-filter: blur(30px) saturate(1.8); } }
  h3 { margin: 0 0 8px; font-size: 13px; }
  .h3row { display: flex; align-items: center; justify-content: space-between; }
  .h3row h3 { margin: 0; }
  .status, .hist { list-style: none; margin: 0; padding: 0; }
  .status li, .hist li { display: flex; justify-content: space-between; gap: 12px; padding: 6px 0; border-top: .5px solid rgba(0,0,0,.1); }
  .status li:first-child { border-top: 0; }
  .status small, time { color: var(--muted); font-size: 12px; white-space: nowrap; }
  .hist { margin-top: 6px; }
  .hist .err span { color: #c42b31; }
  .none { margin: 6px 0 0; color: var(--muted); }
</style>
