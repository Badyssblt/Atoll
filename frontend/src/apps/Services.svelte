<script>
  import Icon from '../components/Icon.svelte'
  import { store } from '../lib/store.svelte.js'
  import { wm } from '../lib/wm.svelte.js'
  import { STATUS, filterServices, groupsOf, formatCpu, formatMemory } from '../lib/format.js'
  import { TINTS } from '../lib/icons.js'
  import TraefikRoutes from '../components/TraefikRoutes.svelte'
  import HostServices from '../components/HostServices.svelte'
  import { useMenus } from '../lib/appmenu.svelte.js'
  import { hostsvc as host } from '../lib/hostsvc.svelte.js'
  import { appStore as apps, openApp } from '../lib/apps.svelte.js'
  import { appUrl, stateOf } from '../lib/apps.js'

  let { onask } = $props()
  let group = $state('Tous')
  let query = $state('')
  let selName = $state(null)

  // Groupe « Serveur » : les services de l'hôte (Unity, serveur de jeu…), seulement pour l'administrateur et si le serveur en déclare.
  const SERVER = 'Serveur'
  $effect(() => { host.refresh() })
  const hasHost = $derived(host.available && host.services.length > 0)
  const groups = $derived([...groupsOf(store.services), ...(hasHost ? [SERVER] : [])])
  const count = (g) => (g === SERVER ? host.services.length : g === 'Tous' ? store.services.length : store.services.filter((s) => s.group === g).length)
  const onHost = $derived(group === SERVER && hasHost)
  const shown = $derived(filterServices(store.services, { group, query }))
  const sel = $derived(store.services.find((s) => s.name === selName) ?? null)
  const t = $derived(store.totals)
  useMenus(() => [
    { label: 'Présentation', items: groups.map((g) => ({ label: `${g} (${count(g)})`, checked: group === g, run: () => (group = g) })) },
    { label: 'Services', items: [
      { label: 'Actualiser', run: () => apps.refresh() },
      { label: "Ouvrir le Centre d'apps", run: () => wm.open('store') },
    ] },
  ])

  // Réglages d'une app installée depuis le Centre d'apps : ils vivent ici, avec le service qui la fait tourner.
  $effect(() => { apps.refresh() })
  const app = $derived(sel ? apps.apps.find((a) => a.installed?.name === sel.name) ?? null : null)
  let un = $state()
  let removing = $state(false)
  async function uninstall() {
    un.close()
    removing = true
    try {
      await apps.post(app.id, 'uninstall', { confirm: true })
      store.toast(`${app.name} désinstallée, données conservées`)
    } catch (e) { store.toast(`${app.name} : ${e.message}`, 'err') } finally { removing = false }
  }

  // Connexion unique : l'app sait parler à Authentik et Authentik tourne (Atoll crée tout seul le fournisseur et l'application dans Authentik).
  const hasAuthentik = $derived(!!apps.apps.find((a) => a.id === 'authentik')?.installed)
  let linking = $state(false)
  async function linkSso() {
    linking = true
    try {
      await apps.post(app.id, 'sso', { confirm: true })
      store.toast(`${app.name} : raccordement à Authentik en cours`)
    } catch (e) { store.toast(`${app.name} : ${e.message}`, 'err') } finally { linking = false }
  }

  const on = (s) => s.state === 'running'
  const why = (s) => store.readOnly ? 'Mode lecture seule' : s.protected ? 'Service protégé' : store.pending[s.name] ? 'Action en cours' : ''
  const can = (s) => s && !why(s)
  const logs = (s) => wm.open('logs', { name: s.name, title: `Journaux de ${s.name}` }, `logs:${s.name}`)

  function keys(e) {
    const i = shown.findIndex((s) => s.name === selName)
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      const n = shown[Math.max(0, Math.min(shown.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1)))]
      if (n) { selName = n.name; document.getElementById(`svc-${n.id}`)?.scrollIntoView({ block: 'nearest' }) }
    } else if (e.key === 'Enter' && sel) logs(sel)
  }
</script>

<div class="app">
  <div class="split">
    <nav class="places" aria-label="Groupes">
      <h3>Groupes</h3>
      {#each groups as g}
        <button class:on={g === group} onclick={() => (group = g)} aria-current={g === group ? 'true' : undefined}>
          <span>{g}</span><small>{count(g)}</small>
        </button>
      {/each}
    </nav>

    <div class="main">
    <div class="toolbar" data-drag>
      {#if !onHost}
      <button class="tool" disabled={!can(sel) || on(sel)} onclick={() => store.run(sel.name, 'start')} title={sel ? why(sel) : 'Sélectionne un service'}>
        <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M3.5 2.5v9l8-4.5z" fill="#27ae60"/></svg>Démarrer</button>
      <button class="tool" disabled={!can(sel) || !on(sel)} onclick={() => onask(sel, 'stop')} title={sel ? why(sel) : 'Sélectionne un service'}>
        <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><rect x="3" y="3" width="8" height="8" rx="1" fill="#da4453"/></svg>Arrêter</button>
      <button class="tool" disabled={!can(sel) || !on(sel)} onclick={() => onask(sel, 'restart')} title={sel ? why(sel) : 'Sélectionne un service'}>
        <Icon name="restart" size={14} />Redémarrer</button>
      <span class="sep"></span>
      <button class="tool" disabled={!sel} onclick={() => logs(sel)}><Icon name="logs" size={14} />Journaux</button>
      {/if}
      <span class="grow"></span>
      <select class="field mgroup" bind:value={group} aria-label="Groupe">
        {#each groups as g}<option value={g}>{g} ({count(g)})</option>{/each}
      </select>
      <input class="field search" type="search" bind:value={query} placeholder="Filtrer…" aria-label="Filtrer les services">
    </div>

    {#if store.error}
      <div class="banner" role="alert">
        {store.error === 'docker_unreachable' ? 'Docker ne répond pas (docker-socket-proxy injoignable).' : "Le serveur homelab-ui ne répond pas."}
        {#if store.services.length}Les valeurs affichées sont celles du dernier relevé réussi.{/if}
      </div>
    {/if}

    <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
    <div class="view" tabindex="0" onkeydown={keys} role="grid" aria-label="Services" aria-rowcount={shown.length}>
      {#if onHost}
        <HostServices />
        {#await import('../components/TasksPanel.svelte') then m}<m.default />{/await}
      {:else if !store.loaded}
        <p class="hint">Lecture des conteneurs…</p>
      {:else if !shown.length}
        <p class="hint">{store.services.length ? `Aucun service ne correspond à « ${query} ».` : 'Aucun conteneur sur ce serveur.'}</p>
      {:else}
        <table>
          <thead><tr><th class="name">Nom</th><th>État</th><th class="num">Processeur</th><th class="num">Mémoire</th><th class="ports">Ports</th></tr></thead>
          <tbody>
            {#each shown as s (s.id)}
              {@const st = STATUS[s.status]}
              <tr id="svc-{s.id}" class:sel={s.name === selName} onclick={() => (selName = s.name)} ondblclick={() => logs(s)} aria-selected={s.name === selName}>
                <td class="name">
                  <span class="dot" style:background={TINTS[s.icon] ?? TINTS.box}></span>
                  <span class="nm">{s.name}{#if s.protected}<small class="lock" title="Service protégé : ni arrêt ni redémarrage depuis ici">protégé</small>{/if}</span>
                  <small class="desc">{s.description}</small>
                </td>
                <td><span class="state {store.pending[s.name] ? '' : st.tone === 'off' ? '' : st.tone}">{store.pending[s.name] ? 'En cours…' : st.label}</span></td>
                <td class="num">{on(s) ? formatCpu(s.cpu) : ''}</td>
                <td class="num">{on(s) ? formatMemory(s.memory) : ''}</td>
                <td class="ports">{s.ports.join(', ')}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      {/if}
    </div>

  <footer class="statusbar">
    {#if t}
      <span>{t.running} en marche sur {t.total}</span>
      {#if t.stopped}<span>{t.stopped} arrêté{t.stopped > 1 ? 's' : ''}</span>{/if}
      {#if t.watch?.length}<span class="warn">À surveiller : {t.watch.join(', ')}</span>{/if}
      <span class="grow"></span>
      <span>Mémoire des services : {formatMemory(t.memory_used)}</span>
    {/if}
    <span class="state" class:ok={store.live} class:bad={!store.live}>{store.live ? 'En direct' : 'Hors ligne'}</span>
  </footer>
    </div>
    {#if app}
      <aside class="pane" aria-label="Réglages de {app.name}">
        <h2>{app.name}</h2>
        <p class="muted small">{app.summary}</p>
        <div class="actions">
          {#if appUrl(app)}<button class="btn primary" onclick={() => openApp(app)}>Ouvrir {app.name}</button>{/if}
          {#if app.sso && hasAuthentik}
            <button class="btn" disabled={store.readOnly || linking || !!app.job} onclick={linkSso} title="Crée la connexion dans Authentik et relance l'app (données conservées)">Raccorder à Authentik</button>
          {/if}
          <button class="btn" disabled={store.readOnly || removing} onclick={() => un.showModal()}>Désinstaller…</button>
        </div>
        <dl>
          <dt>État</dt><dd><span class="state {stateOf(app)?.tone}">{stateOf(app)?.label}</span></dd>
          <dt>Ports</dt><dd>{app.installed.ports.join(', ') || 'aucun'}</dd>
        </dl>
        {#if app.id === 'traefik'}<TraefikRoutes httpPort={app.installed.map?.['80']} />{/if}
      </aside>
    {/if}
  </div>
</div>

<dialog bind:this={un} aria-labelledby="un-title">
  {#if app}
    <div class="msg">
      <p id="un-title"><b>Désinstaller {app.name} ?</b></p>
      <p>Le conteneur est arrêté puis supprimé. Les données restent dans <span class="mono">{apps.dataRoot}</span> : une réinstallation avec le même dossier les retrouve.</p>
    </div>
    <footer><button class="btn" onclick={() => un.close()}>Annuler</button><button class="btn danger" onclick={uninstall}>Désinstaller</button></footer>
  {/if}
</dialog>

<style>
  .sep { width: 1px; height: 20px; background: var(--line); margin: 0 4px; }
  .grow { flex: 1; }
  .search { width: 200px; }
  .mgroup { display: none; }
  .split { flex: 1; min-height: 0; display: flex; }
  .places { width: 190px; flex: none; padding: 48px 6px 8px; margin: 8px; border-radius: calc(var(--radius) - 8px); background: var(--side-solid); box-shadow: var(--glass-rim); overflow-y: auto; }
  h3 { margin: 4px 6px 6px; font-size: 12px; font-weight: 600; color: var(--muted); }
  .places button { width: 100%; display: flex; justify-content: space-between; align-items: center; height: 28px; padding: 0 8px;
                   border: 1px solid transparent; border-radius: 6px; background: transparent; text-align: left; cursor: var(--cur-arrow); }
  .places button:hover { background: rgba(0,0,0,.05); }
  .places button.on { background: rgba(0,0,0,.1); border-color: transparent; }
  .places span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .places small { flex: none; margin-left: 8px; color: var(--muted); }
  .view:focus-visible { outline-offset: -2px; }
  table { width: 100%; border-collapse: separate; border-spacing: 0; table-layout: fixed; }
  thead th { position: sticky; top: 0; z-index: 1; height: 28px; padding: 0 10px; background: var(--view); border-bottom: .5px solid var(--frame);
             box-shadow: inset -.5px 0 0 var(--line); text-align: left; font-weight: 500; color: var(--muted); font-size: 12px; }
  th.name { width: auto; } th:nth-child(2) { width: 120px; } th.num { width: 96px; } th.ports { width: 150px; }
  td { height: 44px; padding: 0 10px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  tr { cursor: var(--cur-arrow); }
  tbody tr:nth-child(even) td { background: var(--zebra); }
  tr.sel td:first-child { border-radius: 6px 0 0 6px; } tr.sel td:last-child { border-radius: 0 6px 6px 0; }
  tr.sel td { background: var(--accent) !important; color: #fff; }
  tr.sel .desc, tr.sel .lock { color: rgba(255,255,255,.85); }
  tr.sel .state::before { box-shadow: 0 0 0 1.5px #fff; }
  td.name { display: grid; grid-template-columns: 14px 1fr; grid-template-rows: auto auto; column-gap: 8px; align-content: center; }
  .dot { grid-row: span 2; width: 10px; height: 10px; border-radius: 3px; align-self: center; }
  .nm { font-weight: 600; overflow: hidden; text-overflow: ellipsis; }
  .desc { color: var(--muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis; }
  .lock { margin-left: 8px; font-weight: 400; color: var(--muted); font-size: 11.5px; }
  .num { text-align: right; font-variant-numeric: tabular-nums; }
  .ports { color: var(--muted); font-variant-numeric: tabular-nums; }
  tr.sel .ports { color: #fff; }
  .warn { color: #a34d00; }
  @media (max-width: 767px) {
    .places { display: none; }
    .toolbar { flex-wrap: wrap; padding-top: 6px; }
    .sep { display: none; }
    .search { flex: 1 1 40%; width: auto; min-width: 0; order: 9; }
    .mgroup { display: block; flex: 1 1 40%; min-width: 0; order: 8; }
    th.ports, td.ports, th.num:nth-of-type(3), td.num:nth-of-type(3) { display: none; }
    th:nth-child(2) { width: 100px; }
    td { height: 52px; }
  }
  dialog { width: min(300px, calc(100vw - 24px)); }
  dialog::backdrop { background: rgba(0,0,0,.18); }
  dialog .msg { padding: 20px 20px 4px; text-align: center; } dialog p { margin: 0 0 8px; line-height: 1.4; font-size: 12px; color: var(--muted); }
  dialog p b { color: var(--text); font-size: 13px; }
  dialog footer { display: flex; gap: 8px; padding: 8px 20px 18px; } dialog footer .btn { flex: 1; }
  .pane { width: 340px; flex: none; padding: 16px 18px; overflow-y: auto; border-left: 1px solid var(--line); }
  .pane h2 { margin: 0 0 4px; font-size: 18px; }
  .pane .muted { color: var(--muted); } .pane .small { font-size: 12px; line-height: 1.45; }
  .pane .actions { display: flex; gap: 6px; margin: 12px 0; }
  .pane dl { display: grid; grid-template-columns: max-content 1fr; gap: 6px 14px; margin: 8px 0; }
  .pane dt { color: var(--muted); } .pane dd { margin: 0; }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
</style>
