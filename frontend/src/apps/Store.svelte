<script>
  import { useMenus } from '../lib/appmenu.svelte.js'
  import Icon from '../components/Icon.svelte'
  import CatalogIcon from '../components/CatalogIcon.svelte'
  import CustomAppDialog from '../components/CustomAppDialog.svelte'
  import { traefik } from '../lib/traefik.svelte.js'
  import { slug } from '../lib/traefik.js'
  import { appStore as s, openApp } from '../lib/apps.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { wm } from '../lib/wm.svelte.js'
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
  let confirmUpdate = $state(false)
  let customDlg = $state()
  let confirmRemove = $state(false)

  $effect(() => { s.refresh(); traefik.refresh() })
  const hasAuthentik = $derived(!!s.apps.find((a) => a.id === 'authentik')?.installed)
  const hasTraefik = $derived(!!s.apps.find((a) => a.id === 'traefik')?.installed)
  const canRoute = $derived(hasTraefik && traefik.enabled && !!traefik.domain && !!sel?.ports.some((p) => p.web))
  const cats = $derived(categories(s.apps))
  useMenus(() => [
    { label: 'Catégories', items: cats.map((c) => ({ label: c, checked: category === c, run: () => (category = c) })) },
    { label: 'Catalogue', items: [
      { label: 'Ajouter une app…', run: () => customDlg?.open(), disabled: !s.enabled },
      { label: 'Rechercher les mises à jour', run: checkUpdates },
      { label: 'Actualiser le catalogue', run: () => s.refresh() },
    ] },
  ])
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
    confirmUpdate = false
    confirmRemove = false
  }

  async function checkUpdates() {
    try { await s.checkUpdates(); store.toast('Recherche des mises à jour lancée') } catch (e) { store.toast(e.message, 'err') }
  }
  async function addCustom(payload) {
    const id = await s.addCustom(payload)
    category = CATEGORY_ALL
    const a = s.apps.find((x) => x.id === id)
    if (a) pick(a)
    store.toast(`${payload.name} ajoutée : elle est prête à installer`)
  }
  async function removeCustom() {
    confirmRemove = false
    try { const name = sel.name; await s.removeCustom(sel.id); selId = null; store.toast(`${name} retirée de la liste`) } catch (e) { formError = e.message }
  }
  async function update() {
    confirmUpdate = false
    try { await s.post(sel.id, 'update', { confirm: true }); store.toast(`Mise à jour de ${sel.name} lancée`) } catch (e) { formError = e.message }
  }
  const checked = $derived(s.check.at ? new Date(s.check.at * 1000).toLocaleString('fr-FR', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : null)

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
      {#if s.installed.length && s.enabled}
        <button class="tool" disabled={s.check.state === 'running'} onclick={checkUpdates} title={checked ? `Dernière recherche : ${checked}` : 'Télécharge les nouvelles versions des apps installées'}>
          <Icon name="download" size={14} />{s.check.state === 'running' ? s.check.step ?? 'Recherche…' : 'Rechercher les mises à jour'}</button>
      {/if}
      <button class="tool" disabled={!s.enabled} onclick={() => customDlg.open()}><Icon name="plus" size={14} />Ajouter une app…</button>
      <span class="grow"></span>
      <input class="field" type="search" bind:value={query} placeholder="Rechercher une app…" aria-label="Rechercher une app">
    </div>
    {#if s.error}<div class="banner" role="alert">{s.error}</div>{/if}
    {#if s.check.state === 'error'}<div class="banner" role="alert">La recherche de mises à jour a échoué : {s.check.error}</div>{/if}
    {#if s.outdated.length}<div class="banner info" role="status">{s.outdated.length} mise{s.outdated.length > 1 ? 's' : ''} à jour disponible{s.outdated.length > 1 ? 's' : ''} : {s.outdated.map((a) => a.name).join(', ')}.</div>{/if}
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
            {#if state}<span class="state {state.tone}">{a.job?.state === 'installing' ? 'Installation' : a.job?.state === 'updating' || a.update ? 'Mise à jour' : state.label}</span>{/if}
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

        {#if sel.installed && sel.job?.state === 'updating'}
          <p class="progress" role="status"><span class="spin" aria-hidden="true"></span>{sel.job.step}</p>
        {:else if sel.installed}
          {#if sel.job?.state === 'error'}<p class="err" role="alert">La mise à jour a échoué : {sel.job.error}</p>{/if}
          {#if sel.update}
            <div class="upd" role="status">
              <p><b>Une nouvelle version est disponible.</b> {sel.name} sera coupé quelques instants puis recréé avec la nouvelle image ; ses données et ses ports ne changent pas.</p>
              {#if confirmUpdate}
                <div class="actions"><button class="btn" onclick={() => (confirmUpdate = false)}>Annuler</button><button class="btn primary" onclick={update}>Mettre à jour maintenant</button></div>
              {:else}
                <div class="actions"><button class="btn primary" disabled={!s.enabled} onclick={() => (confirmUpdate = true)}>Mettre à jour {sel.name}…</button></div>
              {/if}
            </div>
          {/if}
          <div class="actions">
            {#if appUrl(sel)}<button class="btn primary" onclick={() => openApp(sel)}>Ouvrir {sel.name}</button>{/if}
            <button class="btn" onclick={() => wm.open('services')}>Gérer dans Services</button>
          </div>
          <dl>
            <dt>État</dt><dd><span class="state {st?.tone}">{st?.label}</span></dd>
            <dt>Conteneur</dt><dd>{sel.installed.name}</dd>
            <dt>Ports</dt><dd>{sel.installed.ports.join(', ') || 'aucun'}</dd>
          </dl>
          <p class="muted small">Réglages, démarrage, journaux et désinstallation : app Services (sélectionne {sel.name}).</p>
        {:else if sel.job?.state === 'installing'}
          <p class="progress" role="status"><span class="spin" aria-hidden="true"></span>{sel.job.step}</p>
        {:else}
          {#if sel.job?.state === 'error'}<p class="err" role="alert">L'installation a échoué : {sel.job.error}</p>{/if}
          {#if sel.custom}
            <p class="note">App personnalisée : image <span class="mono">{sel.image}</span>, ajoutée par un administrateur. Elle n'est pas relue par Atoll.</p>
          {/if}
          <form onsubmit={(e) => { e.preventDefault(); install() }}>
            <div class="actions"><button class="btn primary" disabled={!s.enabled || busy}>Installer {sel.name}</button></div>
            {#if formError}<p class="err" role="alert">{formError}</p>{/if}
            {#if canRoute}
              <label class="check"><input type="checkbox" bind:checked={viaTraefik} disabled={!s.enabled || busy}><span>Lui donner une adresse avec Traefik : <span class="mono">{slug(sel.id)}.{traefik.domain}</span></span></label>
            {:else if sel.ports.some((p) => p.web) && !hasTraefik}
              <p class="muted small">Installe Traefik pour donner un nom à cette app au lieu d'un port.</p>
            {/if}
            {#if sel.sso && hasAuthentik}
              <p class="muted small">Connexion unique : Atoll raccorde l'app à Authentik tout seul, sans rien régler.</p>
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
          {#if sel.custom}
            {#if confirmRemove}
              <div class="actions"><button class="btn" onclick={() => (confirmRemove = false)}>Annuler</button><button class="btn primary" onclick={removeCustom}>Retirer {sel.name} de la liste</button></div>
            {:else}
              <div class="actions"><button class="btn" disabled={!s.enabled} onclick={() => (confirmRemove = true)}>Supprimer ce modèle…</button></div>
            {/if}
          {/if}
        {/if}
      {/if}
    </section>
    </div>
    </div>
  </div>
</div>

<CustomAppDialog bind:this={customDlg} onadd={addCustom} />

<style>
  .grow { flex: 1; }
  .main .banner.info { background: var(--accent-soft); color: var(--text); box-shadow: none; }
  .upd { margin: 12px 0; padding: 12px 14px; border-radius: 16px; background: var(--soft); } .upd p { margin: 0 0 10px; line-height: 1.45; }
  .toolbar .field { width: 220px; }
  .split { flex: 1; min-height: 0; display: flex; }
  .places { width: 180px; flex: none; padding: 48px 6px 8px; margin: 8px; border-radius: calc(var(--radius) - 8px); background: var(--side-solid); box-shadow: var(--glass-rim); overflow-y: auto; }
  .places button { width: 100%; display: flex; justify-content: space-between; align-items: center; height: 28px; padding: 0 8px;
                   border: 1px solid transparent; border-radius: var(--radius-item); background: transparent; cursor: var(--cur-arrow); }
  .places button:hover { background: rgba(0,0,0,.05); }
  .places button.on { background: rgba(0,0,0,.1); border-color: transparent; }
  .places small { color: var(--muted); }
  .list { flex: 1; min-width: 260px; list-style: none; margin: 0; padding: 0; border-right: 1px solid var(--line); }
  .list button { width: 100%; display: flex; align-items: center; gap: 12px; padding: 10px 12px; border: 0; border-bottom: .5px solid var(--line);
                 background: transparent; text-align: left; cursor: var(--cur-arrow); }
  .list button:hover { background: rgba(0,0,0,.04); }
  .list button.on { background: var(--accent); color: #fff; }
  .list button.on small, .list button.on .state { color: #fff; }
  .txt { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .txt small { color: var(--muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .tile { flex: none; display: inline-flex; align-items: center; justify-content: center; box-shadow: inset 0 0 0 1px rgba(0,0,0,.12), inset 0 -2px 0 rgba(0,0,0,.14); }
  .detail { width: 360px; flex: none; padding: 16px 18px; }
  .detail header { display: flex; align-items: center; gap: 14px; }
  h2 { margin: 0; font-size: 18px; }
  .detail > p { line-height: 1.5; }
  .note { margin: 8px 0; padding: 10px 14px; border-radius: 16px; background: var(--accent-soft); font-size: 12px; line-height: 1.5; }
  .muted { color: var(--muted); margin: 2px 0 0; } .small { font-size: 12px; line-height: 1.45; }
  .actions { display: flex; gap: 6px; margin: 12px 0; }
  summary { margin: 10px 0; color: var(--muted); cursor: var(--cur-arrow); }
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
