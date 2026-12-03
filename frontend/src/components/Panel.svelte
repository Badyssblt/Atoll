<script>
  import AppIcon from './AppIcon.svelte'
  import Icon from './Icon.svelte'
  import Launcher from './Launcher.svelte'
  import Calendar from './Calendar.svelte'
  import { APPS, LAUNCHABLE } from '../lib/wm.js'
  import { wm } from '../lib/wm.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { system } from '../lib/system.svelte.js'
  import { permissions } from '../lib/permissions.svelte.js'
  import { formatTemp } from '../lib/format.js'

  let launcher = $state(false)
  let popup = $state(null) // 'cal' | 'tray' | { menu: id, x }
  let hover = $state(null) // { id, x }
  let dragged = $state(null)
  let hoverTimer

  // Tâches : applis épinglées, puis applis ouvertes non épinglées, puis fenêtres annexes (journaux, aperçus).
  const tasks = $derived([
    ...wm.pinned.map((k) => ({ id: k, app: k, pinned: true })),
    ...wm.windows.filter((w) => !wm.pinned.includes(w.id)).map((w) => ({ id: w.id, app: w.app, pinned: false })),
  ])
  const focused = $derived(wm.focused?.id)
  const temp = $derived(system.data?.history?.at(-1)?.temp ?? null)
  const asks = $derived(permissions.pending.length)
  const unread = $derived(store.history.length)
  let now = $state(new Date())
  $effect(() => { const t = setInterval(() => (now = new Date()), 15000); return () => clearInterval(t) })

  const titleOf = (t) => wm.get(t.id)?.props?.title ?? APPS[t.app].title
  function click(t) {
    hover = null
    if (APPS[t.app].hidden) return focused === t.id ? wm.minimize(t.id) : wm.focus(t.id)
    wm.activate(t.app)
  }
  function enter(e, t) {
    clearTimeout(hoverTimer)
    const x = e.currentTarget.getBoundingClientRect().left
    hoverTimer = setTimeout(() => { if (!popup) hover = { id: t.id, x } }, 450)
  }
  const leave = () => { clearTimeout(hoverTimer); hover = null }
  function menu(e, t) {
    e.preventDefault()
    leave()
    popup = { menu: t.id, app: t.app, x: e.currentTarget.getBoundingClientRect().left }
  }
  function keys(e) {
    if (e.altKey && e.key === 'F1') { e.preventDefault(); launcher = !launcher }
    else if (e.key === 'Escape' && popup) popup = null
  }
  const close = () => (popup = null)
  const summary = (t) => {
    const w = wm.get(t.id)
    const state = !w ? 'Fermée' : w.min ? 'Réduite' : focused === t.id ? 'Au premier plan' : 'Ouverte'
    if (t.app === 'services' && store.totals) return `${state}. ${store.totals.running} services en marche sur ${store.totals.total}`
    if (t.app === 'claude' && asks) return `${state}. ${asks} demande${asks > 1 ? 's' : ''} en attente`
    if (t.app === 'moniteur' && system.data?.cpu?.percent != null) return `${state}. Processeur à ${Math.round(system.data.cpu.percent)} %`
    return state
  }

  // Réordonner les applis épinglées par glisser-déposer.
  const dragstart = (t) => (dragged = t.pinned ? t.app : null)
  const drop = (e, t) => {
    e.preventDefault()
    if (dragged && t.pinned && dragged !== t.app) wm.movePin(dragged, wm.pinned.indexOf(t.app))
    dragged = null
  }
</script>

<svelte:window onkeydown={keys} />

<nav class="panel" aria-label="Panneau">
  <button class="kicker" class:on={launcher} onclick={() => { launcher = !launcher; popup = null }} aria-label="Lanceur d'applications" title="Applications (Alt+F1)">
    <svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true">
      <rect x="2" y="2" width="8" height="8" rx="2" fill="#2f7de1"/><rect x="12" y="2" width="8" height="8" rx="2" fill="#31363b"/>
      <rect x="2" y="12" width="8" height="8" rx="2" fill="#31363b"/><rect x="12" y="12" width="8" height="8" rx="2" fill="#31363b"/>
    </svg>
  </button>
  <span class="sep"></span>

  <div class="tasks" role="toolbar" aria-label="Tâches">
    {#each tasks as t (t.id)}
      {@const w = wm.get(t.id)}
      <button class="task" class:open={w} class:min={w?.min} class:active={focused === t.id} class:wide={!t.pinned}
              class:drop={dragged && t.pinned && dragged !== t.app}
              draggable={t.pinned} ondragstart={() => dragstart(t)} ondragover={(e) => t.pinned && e.preventDefault()} ondrop={(e) => drop(e, t)} ondragend={() => (dragged = null)}
              onclick={() => click(t)} onauxclick={(e) => e.button === 1 && w && wm.close(t.id)}
              oncontextmenu={(e) => menu(e, t)} onkeydown={(e) => (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) && menu(e, t)}
              onpointerenter={(e) => enter(e, t)} onpointerleave={leave}
              aria-label="{titleOf(t)}{w ? (w.min ? ', réduite' : ', ouverte') : ''}" aria-haspopup="menu">
        <AppIcon app={t.app} size={t.pinned ? 26 : 22} />
        {#if !t.pinned}<span class="lbl">{titleOf(t)}</span>{/if}
        {#if t.app === 'claude' && asks}<b class="count">{asks}</b>{/if}
      </button>
    {/each}
  </div>

  <span class="tray">
    {#if asks}
      <button class="trayitem ask" onclick={() => wm.open('claude')} title="Claude attend une réponse">
        <Icon name="shield" size={15} color="#b5530f" /><span>{asks}</span>
      </button>
    {/if}
    {#if temp != null}<span class="trayitem plain" title="Température la plus chaude">{formatTemp(temp)}</span>{/if}
    <button class="trayitem" class:on={popup === 'tray'} onclick={() => (popup = popup === 'tray' ? null : 'tray')}
            title="État et notifications" aria-label="État et notifications" aria-expanded={popup === 'tray'}>
      <span class="dot" class:bad={!store.live}></span>
      <Icon name="bell" size={15} />
      {#if unread}<small class="unread">{unread}</small>{/if}
    </button>
    <button class="clock" class:on={popup === 'cal'} onclick={() => (popup = popup === 'cal' ? null : 'cal')} aria-expanded={popup === 'cal'} aria-label="Calendrier">
      <b>{now.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })}</b>
      <small>{now.toLocaleDateString('fr-FR', { weekday: 'short', day: 'numeric', month: 'short' })}</small>
    </button>
  </span>
  <button class="peek" class:on={wm.desktopShown} onclick={() => wm.toggleDesktop()} aria-label="Afficher le bureau" title="Afficher le bureau"></button>
</nav>

{#if hover && !popup}
  {@const t = tasks.find((x) => x.id === hover.id)}
  {#if t}
    <div class="tip" style:left="{Math.min(hover.x, wm.vw - 290)}px" role="tooltip">
      <div class="tiphead"><AppIcon app={t.app} size={20} /><b>{titleOf(t)}</b></div>
      {#if APPS[t.app].about}<p>{APPS[t.app].about}</p>{/if}
      <p class="muted">{summary(t)}</p>
    </div>
  {/if}
{/if}

{#if popup}
  <!-- svelte-ignore a11y_no_static_element_interactions, a11y_click_events_have_key_events -->
  <div class="catch" onclick={close} oncontextmenu={(e) => { e.preventDefault(); close() }}></div>
  {#if popup === 'cal'}
    <div class="pop right" role="dialog" aria-label="Calendrier"><Calendar /></div>
  {:else if popup === 'tray'}
    <div class="pop right tray-pop" role="dialog" aria-label="État et notifications">
      <h3>État</h3>
      <ul class="status">
        <li><span class="state" class:ok={store.live} class:bad={!store.live}>Docker</span><small>{store.live ? 'Données en direct' : 'Injoignable'}</small></li>
        <li><span class="state" class:ok={system.live} class:bad={!system.live}>Moniteur</span><small>{system.live ? 'Relevés en direct' : 'Injoignable'}</small></li>
        <li><span class="state" class:ok={permissions.enabled} class:warn={!permissions.enabled}>Demandes de Claude</span><small>{permissions.enabled ? `${asks} en attente` : 'Hook non configuré'}</small></li>
        <li><span class="state" class:warn={store.readOnly} class:ok={!store.readOnly}>Actions</span><small>{store.readOnly ? 'Lecture seule' : 'Autorisées'}</small></li>
      </ul>
      <div class="h3row"><h3>Notifications</h3>{#if unread}<button class="tool" onclick={() => (store.history = [])}>Tout effacer</button>{/if}</div>
      {#if unread}
        <ul class="hist">
          {#each store.history as n (n.id)}
            <li class:err={n.tone === 'err'}><span>{n.text}</span><time>{n.at.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })}</time></li>
          {/each}
        </ul>
      {:else}
        <p class="muted none">Aucune notification.</p>
      {/if}
    </div>
  {:else if popup.menu}
    {@const w = wm.get(popup.menu)}
    {@const pinned = wm.pinned.includes(popup.menu)}
    <div class="pop menu" style:left="{Math.min(popup.x, wm.vw - 230)}px" role="menu" aria-label={APPS[popup.app].title}>
      <div class="mhead"><AppIcon app={popup.app} size={18} />{w?.props?.title ?? APPS[popup.app].title}</div>
      {#if !w}
        <button role="menuitem" onclick={() => { wm.open(popup.app); close() }}>Ouvrir</button>
      {:else}
        <button role="menuitem" onclick={() => { wm.focus(popup.menu); close() }}>Mettre au premier plan</button>
        <button role="menuitem" onclick={() => { wm.minimize(popup.menu); close() }} disabled={w.min}>Réduire</button>
        <button role="menuitem" onclick={() => { wm.toggleMax(popup.menu); close() }}>{w.max ? 'Restaurer la taille' : 'Agrandir'}</button>
      {/if}
      {#if !APPS[popup.app].hidden}
        <hr>
        <button role="menuitem" onclick={() => { wm.togglePin(popup.app); close() }}>{pinned ? 'Détacher du panneau' : 'Épingler au panneau'}</button>
      {/if}
      {#if w}
        <hr>
        <button role="menuitem" class="danger" onclick={() => { wm.close(popup.menu); close() }}>Fermer la fenêtre</button>
      {/if}
    </div>
  {/if}
{/if}

{#if launcher}<Launcher onclose={() => (launcher = false)} />{/if}

<style>
  .panel { position: fixed; z-index: 800; left: 8px; right: 8px; bottom: 8px; height: 44px; display: flex; align-items: center; gap: 2px;
           padding: 0 0 0 4px; background: var(--win); border-radius: var(--radius); box-shadow: 0 0 0 1px rgba(0,0,0,.2), 0 4px 14px rgba(0,0,0,.25); }
  button { border: 1px solid transparent; background: transparent; border-radius: 4px; cursor: default; }
  .kicker { width: 40px; height: 36px; display: flex; align-items: center; justify-content: center; }
  .kicker:hover, .kicker.on { background: var(--accent-soft); border-color: var(--accent-line); }
  .sep { width: 1px; height: 24px; background: var(--line); margin: 0 4px; }
  .tasks { flex: 1; display: flex; align-items: center; gap: 2px; min-width: 0; overflow: hidden; }
  .task { position: relative; flex: none; height: 38px; min-width: 42px; display: flex; align-items: center; justify-content: center; gap: 8px; padding: 0 8px; }
  .task:hover { background: rgba(0,0,0,.06); }
  .task.open::after { content: ''; position: absolute; left: 50%; bottom: 0; width: 6px; height: 3px; margin-left: -3px; border-radius: 2px; background: #8a9096; }
  .task.min :global(.ai) { opacity: .7; }
  .task.active { background: var(--accent-soft); border-color: var(--accent-line); }
  .task.active::after { width: 22px; margin-left: -11px; background: var(--accent); }
  .task.wide { max-width: 210px; justify-content: flex-start; }
  .task.drop { box-shadow: inset 2px 0 0 var(--accent); }
  .lbl { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .count { position: absolute; top: 1px; right: 3px; min-width: 16px; height: 16px; padding: 0 4px; border-radius: 8px; background: var(--bad);
           color: #fff; font-size: 10.5px; line-height: 16px; text-align: center; }
  .tray { display: flex; align-items: center; gap: 2px; padding-left: 6px; font-size: 12.5px; }
  .trayitem { position: relative; height: 36px; display: flex; align-items: center; gap: 6px; padding: 0 8px; }
  .trayitem.plain { padding: 0 6px; }
  button.trayitem:hover, .trayitem.on, .clock:hover, .clock.on { background: rgba(0,0,0,.06); }
  .trayitem.on, .clock.on { background: var(--accent-soft); border-color: var(--accent-line); }
  .ask { color: #8a3d06; font-weight: 600; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ok); }
  .dot.bad { background: var(--bad); }
  .unread { position: absolute; top: 3px; right: 1px; min-width: 15px; height: 15px; padding: 0 3px; border-radius: 8px; background: var(--accent);
            color: #fff; font-size: 10px; line-height: 15px; text-align: center; }
  .clock { height: 38px; display: flex; flex-direction: column; align-items: center; justify-content: center; line-height: 1.15; min-width: 72px; padding: 0 6px; }
  .clock small { color: var(--muted); font-size: 11px; }
  .peek { align-self: stretch; width: 10px; margin-left: 4px; border: 0; border-left: 1px solid var(--line); border-radius: 0 var(--radius) var(--radius) 0; }
  .peek:hover, .peek.on { background: var(--accent-soft); }

  .catch { position: fixed; inset: 0; z-index: 880; }
  .pop { position: fixed; z-index: 890; bottom: 60px; background: var(--win); border-radius: var(--radius);
         box-shadow: 0 0 0 1px rgba(0,0,0,.25), 0 14px 36px rgba(0,0,0,.3); }
  .pop.right { right: 12px; }
  .tip { position: fixed; z-index: 870; bottom: 60px; width: 280px; padding: 10px 12px; background: var(--win); border-radius: var(--radius);
         box-shadow: 0 0 0 1px rgba(0,0,0,.22), 0 10px 28px rgba(0,0,0,.28); pointer-events: none; }
  .tiphead { display: flex; align-items: center; gap: 8px; }
  .tip p { margin: 6px 0 0; font-size: 12.5px; }
  .muted { color: var(--muted); }

  .menu { width: 220px; padding: 4px; display: flex; flex-direction: column; }
  .mhead { display: flex; align-items: center; gap: 8px; padding: 6px 8px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .menu button { height: 30px; padding: 0 10px 0 34px; text-align: left; }
  .menu button:hover:not(:disabled), .menu button:focus-visible { background: var(--accent-soft); border-color: var(--accent-line); outline: 0; }
  .menu button:disabled { color: #a0a6ab; }
  .menu .danger { color: #b8283a; }
  hr { border: 0; border-top: 1px solid var(--line); margin: 4px 2px; }

  .tray-pop { width: 340px; max-height: calc(100vh - 80px); overflow-y: auto; padding: 8px 12px 12px; }
  h3 { margin: 6px 0; font-size: 13px; }
  .h3row { display: flex; align-items: center; justify-content: space-between; margin-top: 10px; }
  .status, .hist { list-style: none; margin: 0; padding: 0; background: var(--view); border: 1px solid var(--line); border-radius: 4px; }
  .status li, .hist li { display: flex; justify-content: space-between; gap: 12px; padding: 7px 10px; border-bottom: 1px solid #eceef0; }
  .status li:last-child, .hist li:last-child { border-bottom: 0; }
  .status small, time { color: var(--muted); font-size: 12px; white-space: nowrap; }
  .hist .err span { color: #b8283a; }
  .none { margin: 4px 0 0; }
</style>
