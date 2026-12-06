<script>
  import Icon from './Icon.svelte'
  import Calendar from './Calendar.svelte'
  import { APPS, LAUNCHABLE, DESKS } from '../lib/wm.js'
  import { theme, MODES } from '../lib/theme.svelte.js'
  import { wm } from '../lib/wm.svelte.js'
  import { shell } from '../lib/ui.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { system } from '../lib/system.svelte.js'
  import { permissions } from '../lib/permissions.svelte.js'
  import { session } from '../lib/auth.svelte.js'
  import { formatTemp } from '../lib/format.js'
  import { powerTone } from '../lib/power.js'
  import { appMenus, tidy } from '../lib/appmenu.svelte.js'

  let open = $state(null) // menu ouvert : 'home' | 'app' | 'win' | 'go'
  const top = $derived(wm.focused)
  const appName = $derived(top ? APPS[top.app].title : 'Bureau')
  const temp = $derived(system.data?.history?.at(-1)?.temp ?? null)
  const bat = $derived((Array.isArray(system.data?.power) ? system.data.power : []).find((u) => u.percent != null))
  const menus = $derived(top ? (appMenus[top.id] ?? []) : [])
  const asks = $derived(permissions.pending.length)
  let now = $state(new Date())
  $effect(() => { const t = setInterval(() => (now = new Date()), 15000); return () => clearInterval(t) })

  // Comme macOS : la ligne choisie clignote une fois, puis le menu s'efface vite et l'action part.
  // Départ du menu : fondu rapide, mais instantané quand un autre menu prend sa place (glissement d'un titre à l'autre).
  const leave = () => ({ duration: calm || open ? 0 : 170, css: (t) => `opacity: ${t}` })
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches
  const act = (fn) => (e) => {
    const b = e?.currentTarget
    if (calm || !b?.classList) { open = null; fn(); return }
    b.classList.add('blink')
    setTimeout(() => { open = null; fn() }, 150)
  }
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
      <svg width="15" height="15" viewBox="4 2 92 92" aria-hidden="true" stroke="currentColor" stroke-linejoin="round" stroke-linecap="round" stroke-width="6"><path d="M50 10 L90 86 H77 L50 32 L23 86 H10 Z" fill="currentColor"/><path d="M30 66 q10 -10 20 0 t20 0" fill="none" stroke-width="7"/></svg>
    </button>
    {#if open === 'home'}
      <div class="menu" role="menu" out:leave>
        <p class="info"><b>Atoll</b><br>{store.readOnly ? 'Lecture seule : aucune action possible' : 'Actions autorisées, inscrites au journal'}</p>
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
        {#each Object.entries(MODES) as [k, label] (k)}
          <button role="menuitemradio" aria-checked={theme.mode === k} onclick={act(() => theme.set(k))}><span class="check">{theme.mode === k ? '✓' : ''}</span>Apparence : {label}</button>
        {/each}
        <button role="menuitemcheckbox" aria-checked={theme.widgets} onclick={act(() => theme.toggleWidgets())}><span class="check">{theme.widgets ? '✓' : ''}</span>Widgets du bureau</button>
        <hr>
        <button role="menuitem" onclick={act(() => wm.home())}>Tout placer dans le Dock</button>
      </div>
    {/if}
  </div>

  <div class="m">
    <button class="t name" class:on={open === 'app'} onclick={() => toggle('app')} onpointerenter={() => slide('app')} aria-haspopup="menu" aria-expanded={open === 'app'}>{appName}</button>
    {#if open === 'app'}
      <div class="menu" role="menu" out:leave>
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

  {#each menus as m, i (m.label)}
    <div class="m">
      <button class="t" class:on={open === `a${i}`} onclick={() => toggle(`a${i}`)} onpointerenter={() => slide(`a${i}`)} aria-haspopup="menu" aria-expanded={open === `a${i}`}>{m.label}</button>
      {#if open === `a${i}`}
        <div class="menu" role="menu" out:leave>
          {#each tidy(m.items) as it, j (j)}
            {#if it === '-'}<hr>
            {:else}
              <button role={it.checked != null ? 'menuitemcheckbox' : 'menuitem'} aria-checked={it.checked} disabled={it.disabled} onclick={act(it.run)}>
                {#if it.checked != null}<span class="check">{it.checked ? '✓' : ''}</span>{/if}{it.label}{#if it.kbd}<kbd>{it.kbd}</kbd>{/if}
              </button>
            {/if}
          {/each}
        </div>
      {/if}
    </div>
  {/each}

  <div class="m">
    <button class="t" class:on={open === 'win'} onclick={() => toggle('win')} onpointerenter={() => slide('win')} aria-haspopup="menu" aria-expanded={open === 'win'}>Fenêtre</button>
    {#if open === 'win'}
      <div class="menu" role="menu" out:leave>
        <button role="menuitem" disabled={!top} onclick={act(() => wm.minimize(top.id))}>Placer dans le Dock</button>
        <button role="menuitem" disabled={!top} onclick={act(() => wm.toggleMax(top.id))}>{top?.max ? 'Restaurer la taille' : 'Agrandir'}</button>
        <button role="menuitem" disabled={!top} onclick={act(() => wm.close(top.id))}>Fermer la fenêtre</button>
        <hr>
        <button role="menuitem" disabled={!top} onclick={act(() => wm.snap(top.id, 'l'))}>Ancrer à gauche</button>
        <button role="menuitem" disabled={!top} onclick={act(() => wm.snap(top.id, 'r'))}>Ancrer à droite</button>
        <button role="menuitem" disabled={!top} onclick={act(() => wm.sendTo(top.id, wm.desk + 1))}>Envoyer sur le bureau suivant<kbd>Ctrl Alt Maj →</kbd></button>
        <button role="menuitem" onclick={act(() => wm.cycle())}>Fenêtre suivante<kbd>Alt `</kbd></button>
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
    <button class="t" class:on={open === 'go'} onclick={() => toggle('go')} onpointerenter={() => slide('go')} aria-haspopup="menu" aria-expanded={open === 'go'}>Apps</button>
    {#if open === 'go'}
      <div class="menu" role="menu" out:leave>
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
  <span class="desks" role="group" aria-label="Bureaux">
    {#each Array(DESKS) as _, i (i)}
      <button class="pip" class:on={wm.desk === i} class:full={wm.windows.some((w) => w.desk === i)} onclick={() => wm.setDesk(i)}
              aria-label={`Bureau ${i + 1}`} aria-pressed={wm.desk === i} title={`Bureau ${i + 1} (Ctrl Alt ←/→)`}></button>
    {/each}
  </span>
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
  {#if bat}
    <button class="t bat {powerTone(bat)}" onclick={() => { open = null; wm.open('moniteur') }}
            title="{bat.kind === 'ups' ? 'Onduleur' : 'Batterie'} : {bat.percent} %, {bat.state}{bat.limit && bat.limit < 100 ? ` (limitée à ${bat.limit} %)` : ''}">
      <svg width="22" height="12" viewBox="0 0 22 12" aria-hidden="true">
        <rect x=".5" y=".5" width="18" height="11" rx="3" fill="none" stroke="currentColor" opacity=".6"/>
        <rect x="2" y="2" width={Math.max(1, bat.percent * 0.15)} height="8" rx="1.5" fill="currentColor"/>
        <path d="M20 4v4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" opacity=".6"/>
      </svg>
      {#if !bat.on_battery}<svg class="plug" width="10" height="13" viewBox="3 1 10 14" fill="currentColor" aria-hidden="true"><path d="M9 1.5 3.5 9H8l-1 5.5L12.5 7H8z"/></svg>{/if}{bat.percent} %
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
  /* Tahoe : barre de menus sans fond, posée sur le fond d'écran ; texte clair avec une ombre légère pour rester lisible. */
  .bar { position: fixed; z-index: 900; top: 0; left: 0; right: 0; height: var(--menu-h); display: flex; align-items: center; gap: 0; padding: 0 10px;
         background: rgba(28, 44, 78, .55); color: #fff; font-size: 13px; user-select: none;
         box-shadow: inset 0 -.5px 0 rgba(255,255,255,.18); text-shadow: 0 .5px 2px rgba(0,0,0,.3); }
  /* Barre de menus en verre dépoli comme celle de macOS : le fond d'écran transparaît, flouté (fond opaque de secours sinon). */
  @supports (backdrop-filter: blur(1px)) { .bar { background: rgba(255,255,255,.14); backdrop-filter: blur(30px) saturate(1.8); } }
  /* App installée sur PC : la barre sert de barre de titre (on y tire la fenêtre) et s'arrête avant les boutons de Windows. */
  @media (display-mode: window-controls-overlay) {
    .bar { padding-left: calc(env(titlebar-area-x, 0px) + 10px);
           padding-right: calc(100vw - env(titlebar-area-x, 0px) - env(titlebar-area-width, 100vw) + 10px);
           app-region: drag; -webkit-app-region: drag; }
    .bar :is(button, a, input, .menu) { app-region: no-drag; -webkit-app-region: no-drag; }
  }
  .m { position: relative; }
  .t { height: 22px; display: inline-flex; align-items: center; gap: 5px; padding: 0 9px; border: 0; border-radius: 999px; background: transparent;
       white-space: nowrap; cursor: var(--cur-arrow); transition: background .12s; }
  button.t:hover, .t.on { background: rgba(255,255,255,.22); box-shadow: inset 0 1px 0 rgba(255,255,255,.3), inset 0 0 0 .5px rgba(255,255,255,.25); }
  .logo { padding: 0 11px; }
  .name { font-weight: 700; }
  .plain { padding: 0 6px; }
  .grow { flex: 1; }
  .ask { color: #ffd28a; font-weight: 600; }
  .user { color: rgba(255,255,255,.85); }
  .user.admin { color: #fff; font-weight: 600; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ok); box-shadow: 0 0 0 1.5px rgba(255,255,255,.5); }
  .dot.bad { background: var(--bad); }
  .desks { display: flex; gap: 5px; align-items: center; padding: 0 8px; }
  .pip { width: 9px; height: 9px; padding: 0; border: 0; border-radius: 50%; background: transparent; box-shadow: inset 0 0 0 1.5px rgba(255,255,255,.6); }
  .pip.full { background: rgba(255,255,255,.35); }
  .pip.on { background: #fff; box-shadow: none; }
  .clock, .bat { font-variant-numeric: tabular-nums; }
  .plug { margin-right: -1px; }
  .bat.bad { color: #ffb3a8; } .bat.warn { color: #ffd28a; }

  .catch { position: fixed; inset: 0; z-index: 890; }
  .menu { position: absolute; z-index: 910; top: calc(var(--menu-h) / 2 + 13px); left: 0; min-width: 240px; padding: 6px; display: flex; flex-direction: column;
          background: var(--glass-solid); color: var(--text); text-shadow: none; border-radius: var(--radius-pop);
          box-shadow: var(--glass-rim), var(--glass-lift); }
  @supports (backdrop-filter: blur(1px)) { .menu { background: var(--glass-strong); backdrop-filter: var(--glass-filter); } }
  .menu button { display: flex; align-items: center; height: 24px; padding: 0 10px; border: 0; border-radius: var(--radius-item); background: transparent;
                 text-align: left; white-space: nowrap; cursor: var(--cur-arrow); }
  .menu button:hover:not(:disabled), .menu button:focus-visible { background: var(--accent); color: #fff; outline: 0; }
  .menu button:disabled { color: #b0b0b5; }
  .menu button:global(.blink) { animation: blink .15s steps(1, end); }
  @keyframes blink { 0% { background: transparent; color: var(--text); } 50% { background: var(--accent); color: #fff; } }
  .menu kbd { margin-left: auto; padding-left: 24px; font: inherit; color: var(--faint); }
  .menu button:hover kbd { color: rgba(255,255,255,.8); }
  .check { width: 16px; flex: none; }
  .info { margin: 0; padding: 4px 10px; max-width: 280px; color: var(--muted); font-size: 12px; line-height: 1.4; }
  .info b { color: var(--text); font-size: 13px; }
  hr { border: 0; border-top: .5px solid rgba(0,0,0,.12); margin: 5px 10px; }

  .center { position: fixed; z-index: 895; top: calc(var(--menu-h) + 6px); right: 8px; bottom: 8px; width: 344px; display: flex; flex-direction: column; gap: 10px;
            overflow: hidden auto; padding: 2px; color: var(--text); text-shadow: none; }
  .widget { flex: none; padding: 14px 16px; background: var(--glass-solid); border-radius: var(--radius-panel); box-shadow: var(--glass-rim), var(--glass-lift); }
  @supports (backdrop-filter: blur(1px)) { .widget { background: var(--glass-strong); backdrop-filter: var(--glass-filter); } }
  h3 { margin: 0 0 8px; font-size: 13px; }
  .h3row { display: flex; align-items: center; justify-content: space-between; }
  .h3row h3 { margin: 0; }
  .status, .hist { list-style: none; margin: 0; padding: 0; }
  .status li, .hist li { display: flex; justify-content: space-between; gap: 12px; padding: 6px 0; border-top: .5px solid rgba(0,0,0,.08); }
  .status li:first-child { border-top: 0; }
  .status small, time { color: var(--muted); font-size: 12px; white-space: nowrap; }
  .hist { margin-top: 6px; }
  .hist .err span { color: #c42b31; }
  .none { margin: 6px 0 0; color: var(--muted); }
</style>
