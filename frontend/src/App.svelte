<script>
  import { store } from './lib/store.svelte.js'
  import { system } from './lib/system.svelte.js'
  import { permissions } from './lib/permissions.svelte.js'
  import { update } from './lib/update.svelte.js'
  import { session } from './lib/auth.svelte.js'
  import { reconnect } from './lib/live.js'
  import { wm } from './lib/wm.svelte.js'
  import { APPS, LAUNCHABLE } from './lib/wm.js'
  import Wallpaper from './components/Wallpaper.svelte'
  import MenuBar from './components/MenuBar.svelte'
  import Dock from './components/Dock.svelte'
  import Launchpad from './components/Launchpad.svelte'
  import Spotlight from './components/Spotlight.svelte'
  import { shell } from './lib/ui.svelte.js'
  import Window from './components/Window.svelte'
  import AppIcon from './components/AppIcon.svelte'
  import Widgets from './components/Widgets.svelte'
  import { theme } from './lib/theme.svelte.js'
  import Notifications from './components/Notifications.svelte'
  import ConfirmDialog from './components/ConfirmDialog.svelte'
  import LoginDialog from './components/LoginDialog.svelte'
  import Dashboard from './apps/Dashboard.svelte'
  import Services from './apps/Services.svelte'
  import Files from './apps/Files.svelte'
  import Terminal from './apps/Terminal.svelte'
  // Chargée à l'ouverture : l'app Claude est grosse et le JS au démarrage est plafonné à 300 Ko.
  const loadClaude = () => import('./apps/Claude.svelte')
  const loadPartages = () => import('./apps/Partages.svelte')
  const loadMonitor = () => import('./apps/Monitor.svelte')
  const loadUnity = () => import('./apps/Unity.svelte')
  const loadJournaux = () => import('./apps/Journaux.svelte')
  const loadStockage = () => import('./apps/Stockage.svelte')
  import Logs from './apps/Logs.svelte'
  import Preview from './apps/Preview.svelte'
  import WebApp from './apps/WebApp.svelte'
  const loadStore = () => import('./apps/Store.svelte')
  import Backups from './apps/Backups.svelte'
  const loadSettings = () => import('./apps/Settings.svelte')
  import SetupWizard from './components/SetupWizard.svelte'

  // Raccourcis globaux : Alt+` change de fenêtre, Ctrl+Alt+←/→ de bureau (avec Maj : emporte la fenêtre), Ctrl+Alt+lettre ouvre une app.
  const GO = { KeyT: 'terminal', KeyC: 'claude', KeyF: 'fichiers', KeyM: 'moniteur', KeyS: 'services' }
  function shortcuts(e) {
    if (wm.mobile) return
    if (e.altKey && !e.ctrlKey && e.code === 'Backquote') { e.preventDefault(); wm.cycle(); return }
    if (!(e.ctrlKey && e.altKey)) return
    const step = e.code === 'ArrowRight' ? 1 : e.code === 'ArrowLeft' ? -1 : 0
    if (step) {
      e.preventDefault()
      if (e.shiftKey && wm.focused) wm.sendTo(wm.focused.id, wm.desk + step)
      else wm.setDesk(wm.desk + step)
    } else if (GO[e.code]) { e.preventDefault(); wm.activate(GO[e.code]) }
    else if (e.code === 'KeyD') { e.preventDefault(); wm.toggleDesktop() }
  }

  let ask = $state(null)
  const doConfirm = () => { const { service, action } = ask; ask = null; store.run(service.name, action, true) }
  const onask = (service, action) => (ask = { service, action })

  $effect(() => {
    store.start(); system.start(); permissions.start(); update.start(); session.refresh()
    return () => { store.stop(); system.stop(); permissions.stop(); update.stop() }
  })
  // Connexion ou déconnexion : le flux en direct et les demandes de Claude dépendent du rôle, on les relit.
  let role = null
  $effect(() => {
    if (!session.loaded) return
    if (role !== null && session.role !== role) { reconnect(); permissions.stop(); permissions.start() }
    role = session.role
  })

  const top = $derived(wm.focused)
  let clock = $state(new Date())
  $effect(() => { const t = setInterval(() => (clock = new Date()), 15000); return () => clearInterval(t) })
</script>

{#snippet body(win)}
  {#if APPS[win.app].admin && session.enabled && !session.admin}
    <div class="locked">
      <p><b>Réservé à l'administrateur</b>{APPS[win.app].title} agit sur le serveur : connecte-toi pour l'ouvrir.</p>
      <button class="btn primary" onclick={() => (shell.login = true)}>Se connecter</button>
    </div>
  {:else if win.app === 'accueil'}<Dashboard />
  {:else if win.app === 'services'}<Services {onask} />
  {:else if win.app === 'moniteur'}{#await loadMonitor() then m}<m.default />{/await}
  {:else if win.app === 'fichiers'}<Files goto={win.props?.goto} />
  {:else if win.app === 'terminal'}<Terminal />
  {:else if win.app === 'claude'}{#await loadClaude() then m}<m.default />{/await}
  {:else if win.app === 'partages'}{#await loadPartages() then m}<m.default props={win.props} />{/await}
  {:else if win.app === 'unity'}{#await loadUnity() then m}<m.default />{/await}
  {:else if win.app === 'stockage'}{#await loadStockage() then m}<m.default />{/await}
  {:else if win.app === 'journaux'}{#await loadJournaux() then m}<m.default />{/await}
  {:else if win.app === 'logs'}<Logs name={win.props.name} />
  {:else if win.app === 'store'}{#await loadStore() then m}<m.default props={win.props} />{/await}
  {:else if win.app === 'sauvegardes'}<Backups />
  {:else if win.app === 'reglages'}{#await loadSettings() then m}<m.default pane={win.props?.pane} />{/await}
  {:else if win.app === 'webapp'}<WebApp url={win.props.url} href={win.props.href} />
  {:else if win.app === 'apercu'}<Preview path={win.props.path} entry={win.props.entry} />
  {/if}
{/snippet}

<svelte:window onkeydown={shortcuts} />

<Wallpaper />

{#if !wm.mobile}
  <MenuBar />
  {#if theme.widgets}<Widgets />{/if}
  <main class="windows" aria-label="Fenêtres">
    {#each wm.windows as win (win.id)}
      <Window {win} title={win.props?.title}>{@render body(win)}</Window>
    {/each}
    {#if wm.preview}<div class="snap" style:left="{wm.preview.x}px" style:top="{wm.preview.y}px" style:width="{wm.preview.w}px" style:height="{wm.preview.h}px"></div>{/if}
  </main>
  <Dock />
  {#if shell.launchpad}<Launchpad />{/if}
  {#if shell.spotlight}<Spotlight />{/if}
{:else}
  <!-- Téléphone : une app à la fois en plein écran, façon iOS. -->
  <header class="mstatus">
    <b>{clock.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })}</b>
    <span class="grow"></span>
    {#if session.enabled}
      <button class="lock" onclick={() => (session.admin ? session.logout() : (shell.login = true))} aria-label={session.admin ? 'Se déconnecter' : 'Se connecter'}>
        {session.admin ? 'Admin · Quitter' : 'Invité · Connexion'}
      </button>
    {/if}
    {#if permissions.pending.length}<span class="asks">{permissions.pending.length} demande{permissions.pending.length > 1 ? 's' : ''}</span>{/if}
    <span class="dot" class:bad={!store.live} title={store.live ? 'En ligne' : 'Hors ligne'}></span>
  </header>
  {#if top}
    <main class="mapp" aria-label={top.props?.title ?? APPS[top.app].title}>
      <header class="mtitle">
        <button class="back" onclick={() => wm.close(top.id)} aria-label="Fermer et revenir à l'accueil">
          <svg width="12" height="20" viewBox="0 0 12 20" aria-hidden="true"><path d="M10 2 2 10l8 8" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>Accueil
        </button>
        <b>{top.props?.title ?? APPS[top.app].title}</b>
        <span class="balance"></span>
      </header>
      <div class="mbody">{@render body(top)}</div>
    </main>
  {:else}
    <main class="home" aria-label="Accueil">
      <ul>
        {#each LAUNCHABLE as k (k)}
          <li><button onclick={() => wm.open(k)}><AppIcon app={k} size={60} /><span>{APPS[k].short ?? APPS[k].title}</span></button></li>
        {/each}
      </ul>
      {#if wm.windows.length}
        <section class="recent" aria-label="Apps ouvertes">
          <h2>Ouvertes</h2>
          <ul>
            {#each wm.windows as w (w.id)}
              <li><button onclick={() => wm.focus(w.id)}><AppIcon app={w.app} size={44} /><span>{w.props?.title ?? APPS[w.app].short ?? APPS[w.app].title}</span></button></li>
            {/each}
          </ul>
        </section>
      {/if}
    </main>
  {/if}
  {#if !top}
    <nav class="mdock" aria-label="Dock">
      {#each LAUNCHABLE.slice(0, 4) as k (k)}
        <button onclick={() => wm.open(k)} aria-label={APPS[k].title}><AppIcon app={k} size={56} /></button>
      {/each}
    </nav>
  {/if}
  <button class="indicator" onclick={() => wm.home()} aria-label="Accueil"></button>
{/if}

<Notifications />
<LoginDialog />
<SetupWizard />
<ConfirmDialog {ask} onconfirm={doConfirm} oncancel={() => (ask = null)} />

<style>
  .locked { height: 100%; display: grid; place-content: center; justify-items: center; gap: 14px; padding: 24px; text-align: center; color: var(--muted); }
  .locked b { display: block; font-size: 15px; color: var(--text); margin-bottom: 4px; }
  .windows { position: fixed; inset: 0; pointer-events: none; }
  .windows > :global(*) { pointer-events: auto; }
  .snap { position: absolute; z-index: 800; border-radius: var(--radius); background: var(--accent-soft); box-shadow: inset 0 0 0 2px var(--accent-line);
          transition: all .12s; pointer-events: none; }
  .grow { flex: 1; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ok); }
  .dot.bad { background: var(--bad); }
  .mstatus { position: fixed; top: 0; left: 0; right: 0; height: 34px; display: flex; align-items: center; gap: 10px; padding: 6px 22px 0;
             font-size: 15px; z-index: 10; color: #fff; text-shadow: 0 1px 3px rgba(0,0,0,.4); }
  .lock { border: 0; background: rgba(255,255,255,.22); color: #fff; font-size: 12px; padding: 2px 10px; border-radius: 10px; text-shadow: none; }
  .asks { font-weight: 600; background: #ff9f0a; color: #1d1d1f; padding: 0 8px; border-radius: 9px; font-size: 12px; text-shadow: none; }
  .home { position: fixed; top: 44px; left: 0; right: 0; bottom: 120px; overflow-y: auto; padding: 24px 14px; }
  .home ul { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(4, 1fr); gap: 22px 4px; }
  .home button { width: 100%; display: flex; flex-direction: column; align-items: center; gap: 6px; border: 0; background: transparent; padding: 0; }
  .home span { color: #fff; font-size: 11.5px; text-align: center; text-shadow: 0 1px 3px rgba(0,0,0,.55); }
  .recent { margin-top: 36px; padding: 14px; border-radius: 28px; background: rgba(255,255,255,.18); box-shadow: inset 0 1px 1px rgba(255,255,255,.5), inset 0 0 0 .5px rgba(255,255,255,.35); }
  @supports (backdrop-filter: blur(1px)) { .recent { backdrop-filter: blur(18px) saturate(1.8); } }
  .recent h2 { margin: 0 0 12px 4px; font-size: 13px; font-weight: 600; color: #fff; text-shadow: 0 1px 3px rgba(0,0,0,.4); }
  .mapp { position: fixed; top: 34px; left: 0; right: 0; bottom: 0; display: flex; flex-direction: column; background: var(--win); border-radius: 28px 28px 0 0;
          box-shadow: 0 -4px 24px rgba(0,0,0,.3); overflow: hidden; }
  .mtitle { flex: none; height: 52px; display: grid; grid-template-columns: 1fr auto 1fr; align-items: center; padding: 0 8px; background: var(--win); }
  .mtitle b { max-width: 55vw; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: center; }
  .back { justify-self: start; display: flex; align-items: center; gap: 4px; height: 44px; padding: 0 8px; border: 0; background: transparent; color: var(--accent); font-size: 17px; }
  .mbody { flex: 1; min-height: 0; padding-bottom: 22px; }
  .mdock { position: fixed; left: 10px; right: 10px; bottom: 22px; height: 84px; display: flex; justify-content: space-around; align-items: center; padding: 0 8px;
           border-radius: 36px; background: rgba(236,238,244,.8); z-index: 5;
           box-shadow: inset 0 1px 1px rgba(255,255,255,.75), inset 0 0 0 .5px rgba(255,255,255,.5), 0 0 0 .5px rgba(0,0,0,.12), 0 14px 40px rgba(0,0,0,.22); }
  @supports (backdrop-filter: blur(1px)) { .mdock { background: rgba(255,255,255,.22); backdrop-filter: blur(18px) saturate(2) brightness(1.08); } }
  .mdock button { border: 0; background: transparent; padding: 0; }
  .indicator { position: fixed; z-index: 20; left: 50%; bottom: 6px; width: 134px; height: 5px; margin-left: -67px; padding: 0; border: 0; border-radius: 3px; background: rgba(0,0,0,.75); }
  .indicator::after { content: ''; position: absolute; inset: -14px -10px; }
</style>
