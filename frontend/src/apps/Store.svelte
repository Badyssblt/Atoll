<script>
  import Icon from '../components/Icon.svelte'
  import CatalogIcon from '../components/CatalogIcon.svelte'
  import TraefikRoutes from '../components/TraefikRoutes.svelte'
  import { traefik } from '../lib/traefik.svelte.js'
  import { slug } from '../lib/traefik.js'
  import { appStore as s, openApp } from '../lib/apps.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { appUrl, categories, filterApps, stateOf, validateInstall, CATEGORY_ALL } from '../lib/apps.js'

  let category = $state(CATEGORY_ALL)
  let query = $state('')
  let selId = $state(null)
  let ports = $state({})
  let folder = $state('')
  let touched = $state(false)
  let busy = $state(false)
  let formError = $state('')
  let viaTraefik = $state(false)
  let dlg = $state()

  $effect(() => { s.refresh(); traefik.refresh() })
  const hasTraefik = $derived(!!s.apps.find((a) => a.id === 'traefik')?.installed)
  const canRoute = $derived(hasTraefik && traefik.enabled && !!traefik.domain && !!sel?.ports.some((p) => p.web))
  const cats = $derived(categories(s.apps))
  const list = $derived(filterApps(s.apps, category, query))
  const sel = $derived(s.apps.find((a) => a.id === selId) ?? null)
  const st = $derived(sel ? stateOf(sel) : null)
  const errors = $derived(sel && !sel.installed ? validateInstall(sel, ports, folder) : {})
  const count = (c) => filterApps(s.apps, c).length

  function pick(a) {
    selId = a.id
    ports = Object.fromEntries(a.ports.map((p) => [p.container, p.suggested]))
    folder = a.id
    touched = false
    formError = ''
    viaTraefik = false
  }

  async function install() {
    touched = true
    if (Object.keys(errors).length) return
    busy = true
    formError = ''
    try {
      await s.post(sel.id, 'install', { ports: Object.fromEntries(Object.entries(ports).map(([k, v]) => [k, Number(v)])), folder, traefik: canRoute && viaTraefik })
      store.toast(`Installation de ${sel.name} lancée`)
    } catch (e) { formError = e.message } finally { busy = false }
  }

  async function uninstall() {
    dlg.close()
    busy = true
    try {
      await s.post(sel.id, 'uninstall', { confirm: true })
      store.toast(`${sel.name} désinstallée, données conservées`)
    } catch (e) { store.toast(`${sel.name} : ${e.message}`, 'err') } finally { busy = false }
  }
  const path = (v) => `${s.dataRoot || '…'}/${folder || sel.id}/${v.sub}`
</script>

{#snippet tile(a, size)}
  <CatalogIcon app={a} {size} />
{/snippet}

<div class="app">
  <div class="split">
    <nav class="places" aria-label="Catégories">
      {#each cats as c}
        <button class:on={c === category} onclick={() => (category = c)}><span>{c}</span><small>{count(c)}</small></button>
      {/each}
    </nav>

    <div class="main">
    <div class="toolbar" data-drag>
      <button class="tool" onclick={() => s.refresh()}><Icon name="restart" size={14} />Actualiser</button>
      <span class="grow"></span>
      <input class="field" type="search" bind:value={query} placeholder="Rechercher une app…" aria-label="Rechercher une app">
    </div>
    {#if s.error}<div class="banner" role="alert">{s.error}</div>{/if}
    {#if s.loaded && !s.enabled}
      <div class="banner" role="status">
        {store.readOnly ? 'Mode lecture seule : installation désactivée.' : "Installation désactivée : définis STORE_DATA_ROOT et STORE_BIND_IP (voir le README)."}
      </div>
    {/if}

    <div class="cols">
    <ul class="list view" aria-label="Apps">
      {#each list as a (a.id)}
        {@const state = stateOf(a)}
        <li>
          <button class:on={a.id === selId} onclick={() => pick(a)}>
            {@render tile(a, 36)}
            <span class="txt"><b>{a.name}</b><small>{a.summary}</small></span>
            {#if state}<span class="state {state.tone}">{a.job?.state === 'installing' ? 'Installation' : state.label}</span>{/if}
          </button>
        </li>
      {:else}
        <li class="hint">{s.loaded ? 'Aucune app dans cette catégorie.' : 'Lecture du catalogue…'}</li>
      {/each}
    </ul>

    <section class="detail view" aria-label="Détails">
      {#if !sel}
        <p class="hint">Choisis une app pour voir ce qu'elle installe.</p>
      {:else}
        <header>
          {@render tile(sel, 56)}
          <div><h2>{sel.name}</h2><p class="muted">{sel.category}</p></div>
        </header>
        <p>{sel.summary}</p>
        {#if sel.note}<p class="note">{sel.note}</p>{/if}
        {#if sel.stack?.length}<p class="muted small">Pile de {sel.stack.length + 1} conteneurs : le principal, {sel.stack.join(' et ')}. Ils s'installent et se suppriment ensemble.</p>{/if}

        {#if sel.installed}
          <div class="actions">
            {#if appUrl(sel)}<button class="btn primary" onclick={() => openApp(sel)}>Ouvrir {sel.name}</button>{/if}
            <button class="btn" disabled={!s.enabled || busy} onclick={() => dlg.showModal()}>Désinstaller…</button>
          </div>
          <dl>
            <dt>État</dt><dd><span class="state {st?.tone}">{st?.label}</span></dd>
            <dt>Conteneur</dt><dd>{sel.installed.name}</dd>
            <dt>Ports</dt><dd>{sel.installed.ports.join(', ') || 'aucun'}</dd>
          </dl>
          <p class="muted small">Démarrer, arrêter et lire les journaux : app Services, groupe « Apps ».</p>
          {#if sel.id === 'traefik'}<TraefikRoutes httpPort={sel.installed.map?.['80']} />{/if}
        {:else if sel.job?.state === 'installing'}
          <p class="progress" role="status"><span class="spin" aria-hidden="true"></span>{sel.job.step}</p>
        {:else}
          {#if sel.job?.state === 'error'}<p class="err" role="alert">L'installation a échoué : {sel.job.error}</p>{/if}
          <form onsubmit={(e) => { e.preventDefault(); install() }}>
            <div class="actions"><button class="btn primary" disabled={!s.enabled || busy}>Installer {sel.name}</button></div>
            {#if formError}<p class="err" role="alert">{formError}</p>{/if}
            {#if canRoute}
              <label class="check"><input type="checkbox" bind:checked={viaTraefik} disabled={!s.enabled || busy}><span>Lui donner une adresse avec Traefik : <span class="mono">{slug(sel.id)}.{traefik.domain}</span></span></label>
            {:else if sel.ports.some((p) => p.web) && !hasTraefik}
              <p class="muted small">Installe Traefik pour donner un nom à cette app au lieu d'un port.</p>
            {/if}
            <p class="muted small">Port {sel.ports.map((p) => ports[p.container]).join(', ')}, données dans <span class="mono">{s.dataRoot || '…'}/{folder}</span>.</p>
            <details open={touched && Object.keys(errors).length > 0}>
            <summary>Options</summary>
            {#each sel.ports as p}
              <label>
                <span>{p.label} <small class="muted">({p.udp ? 'TCP + UDP, ' : ''}port {p.container} dans le conteneur{p.fixed ? ', imposé par l’app' : ''})</small></span>
                <input class="field" type="number" min="1024" max="65535" bind:value={ports[p.container]} disabled={!s.enabled || p.fixed}
                       aria-invalid={touched && !!errors[p.container]} onblur={() => (touched = true)}>
                {#if touched && errors[p.container]}<small class="err">{errors[p.container]}</small>{/if}
              </label>
            {/each}
            <label>
              <span>Dossier de données</span>
              <input class="field" bind:value={folder} disabled={!s.enabled} aria-invalid={touched && !!errors.folder} onblur={() => (touched = true)}>
              {#if touched && errors.folder}<small class="err">{errors.folder}</small>{/if}
            </label>
            {#if sel.volumes.some((v) => v.sub)}
              <table>
                <caption>Dossiers créés sur le serveur</caption>
                <tbody>
                  {#each sel.volumes.filter((v) => v.sub) as v}<tr><td>{v.label}</td><td class="mono">{path(v)}</td></tr>{/each}
                </tbody>
              </table>
            {/if}
            <p class="muted small">Image <span class="mono">{sel.image}</span>. Ports publiés uniquement sur l'adresse Tailscale du serveur.</p>
            </details>
          </form>
        {/if}
      {/if}
    </section>
    </div>
    </div>
  </div>
</div>

<dialog bind:this={dlg} aria-labelledby="un-title">
  {#if sel}
    <div class="msg">
      <p id="un-title"><b>Désinstaller {sel.name} ?</b></p>
      <p>Le conteneur est arrêté puis supprimé. Les données restent dans <span class="mono">{s.dataRoot}</span> : une réinstallation avec le même dossier les retrouve.</p>
    </div>
    <footer><button class="btn" onclick={() => dlg.close()}>Annuler</button><button class="btn danger" onclick={uninstall}>Désinstaller</button></footer>
  {/if}
</dialog>

<style>
  .grow { flex: 1; }
  .toolbar .field { width: 220px; }
  .split { flex: 1; min-height: 0; display: flex; }
  .places { width: 180px; flex: none; padding: 48px 6px 8px; margin: 8px; border-radius: calc(var(--radius) - 8px); background: var(--side-solid); box-shadow: var(--glass-rim); overflow-y: auto; }
  .places button { width: 100%; display: flex; justify-content: space-between; align-items: center; height: 28px; padding: 0 8px;
                   border: 1px solid transparent; border-radius: var(--radius-item); background: transparent; cursor: default; }
  .places button:hover { background: rgba(0,0,0,.05); }
  .places button.on { background: rgba(0,0,0,.1); border-color: transparent; }
  .places small { color: var(--muted); }
  .list { flex: 1; min-width: 260px; list-style: none; margin: 0; padding: 0; border-right: 1px solid var(--line); }
  .list button { width: 100%; display: flex; align-items: center; gap: 12px; padding: 10px 12px; border: 0; border-bottom: .5px solid var(--line);
                 background: transparent; text-align: left; cursor: default; }
  .list button:hover { background: rgba(0,0,0,.04); }
  .list button.on { background: var(--accent); color: #fff; }
  .list button.on small, .list button.on .state { color: #fff; }
  .txt { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .txt small { color: var(--muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .tile { flex: none; display: inline-flex; align-items: center; justify-content: center; box-shadow: inset 0 0 0 1px rgba(0,0,0,.12), inset 0 -2px 0 rgba(0,0,0,.14); }
  .detail { width: 360px; flex: none; padding: 16px 18px; }
  .detail header { display: flex; align-items: center; gap: 14px; }
  h2 { margin: 0; font-size: 18px; } h3 { margin: 18px 0 8px; font-size: 13px; }
  .detail > p { line-height: 1.5; }
  .note { margin: 8px 0; padding: 8px 10px; border-radius: 8px; background: var(--accent-soft); font-size: 12px; line-height: 1.5; }
  .muted { color: var(--muted); margin: 2px 0 0; } .small { font-size: 12px; line-height: 1.45; }
  .actions { display: flex; gap: 6px; margin: 12px 0; }
  summary { margin: 10px 0; color: var(--muted); cursor: default; }
  dl { display: grid; grid-template-columns: max-content 1fr; gap: 6px 14px; margin: 8px 0; }
  dt { color: var(--muted); } dd { margin: 0; }
  label { display: flex; flex-direction: column; gap: 4px; margin-bottom: 10px; }
  label .field { width: 100%; }
  .field[aria-invalid=true] { border-color: var(--bad); }
  label.check { flex-direction: row; align-items: flex-start; gap: 8px; margin: 8px 0; font-size: 12px; }
  .err { color: #d1343b; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; margin: 4px 0 8px; }
  caption { text-align: left; color: var(--muted); padding-bottom: 4px; }
  td { padding: 4px 0; border-top: 1px solid #eceef0; vertical-align: top; } td:first-child { padding-right: 10px; white-space: nowrap; }
  .mono { font-family: 'SF Mono', ui-monospace, 'JetBrains Mono', Menlo, monospace; font-size: 11.5px; overflow-wrap: anywhere; }
  .progress { display: flex; align-items: center; gap: 10px; margin-top: 16px; }
  .spin { width: 14px; height: 14px; border: 2px solid var(--accent-soft); border-top-color: var(--accent); border-radius: 50%; animation: spin 1s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .spin { animation: none; } }
  dialog { border: 0; padding: 0; border-radius: 14px; width: min(300px, calc(100vw - 24px)); background: rgba(246,246,246,.98); color: var(--text);
           box-shadow: 0 0 0 .5px rgba(0,0,0,.3), 0 20px 50px rgba(0,0,0,.35); }
  dialog::backdrop { background: rgba(0,0,0,.18); }
  dialog .msg { padding: 20px 20px 4px; text-align: center; } dialog p { margin: 0 0 8px; line-height: 1.4; font-size: 12px; color: var(--muted); }
  dialog p b { color: var(--text); font-size: 13px; }
  dialog footer { display: flex; gap: 8px; padding: 8px 20px 18px; } dialog footer .btn { flex: 1; }
  @media (max-width: 900px) { .detail { width: 300px; } }
  @media (max-width: 767px) {
    .places { display: none; }
    .split { flex-direction: column; overflow-y: auto; }
    .list { border-right: 0; min-width: 0; flex: none; }
    .detail { width: auto; border-top: 1px solid var(--line); flex: none; }
    .toolbar .field { flex: 1; width: auto; }
  }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .cols { flex: 1; min-height: 0; display: flex; }
</style>
