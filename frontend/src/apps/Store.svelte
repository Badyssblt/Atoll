<script>
  // Centre d'apps façon App Store : Découvrir (par catégories), fiche d'une app, Mes apps et page « Gérer » d'une app installée.
  import { untrack } from 'svelte'
  import { useMenus } from '../lib/appmenu.svelte.js'
  import Icon from '../components/Icon.svelte'
  import CatalogIcon from '../components/CatalogIcon.svelte'
  import CustomAppDialog from '../components/CustomAppDialog.svelte'
  import TraefikRoutes from '../components/TraefikRoutes.svelte'
  import { traefik } from '../lib/traefik.svelte.js'
  import { slug } from '../lib/traefik.js'
  import { appStore as s, openApp } from '../lib/apps.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { wm } from '../lib/wm.svelte.js'
  import { appUrl, categories, envText, filterApps, parseEnv, portsOf, stateOf, validateEdit, validateInstall } from '../lib/apps.js'

  let { props = {} } = $props()

  // Navigation : page = 'discover' | 'mine' | 'cat' ; app = fiche ouverte ; manage = page « Gérer ».
  let page = $state('discover')
  let cat = $state('')
  let query = $state('')
  let appId = $state(null)
  let manageId = $state(null)
  let back = $state([])
  function set(v) { page = v.page; cat = v.cat; appId = v.appId ?? null; manageId = v.manageId ?? null }
  const go = (next) => { back = [...back, { page, cat, appId, manageId }]; set({ page, cat, ...next }); query = '' }
  const goBack = () => { const b = back.at(-1); back = back.slice(0, -1); if (b) set(b) }
  const home = (p, c = '') => { back = []; set({ page: p, cat: c }); query = '' }

  $effect(() => { s.refresh(); traefik.refresh() })
  // Ouvert depuis le Launchpad, le Dock ou Services : « Gérer » (et parfois la confirmation de désinstallation) directement.
  $effect(() => {
    if (!props?.manage) return
    const { manage, then } = props
    untrack(() => {
      home('mine'); manageId = manage
      if (then === 'uninstall') s.refresh().then(() => { const a = s.apps.find((x) => x.id === manage && x.installed); if (a) askUninstall(a) })
    })
  })

  const cats = $derived(categories(s.apps).slice(2))
  const results = $derived(query.trim() ? filterApps(s.apps, 'Toutes', query) : [])
  const byCat = (c) => s.apps.filter((a) => a.category === c)
  const sel = $derived(s.apps.find((a) => a.id === appId) ?? null)
  const man = $derived(s.apps.find((a) => a.id === manageId && a.installed) ?? null)
  const hasAuthentik = $derived(!!s.apps.find((a) => a.id === 'authentik')?.installed)
  const hasTraefik = $derived(!!s.apps.find((a) => a.id === 'traefik')?.installed)
  const busyJob = (a) => a.job?.state === 'installing' || a.job?.state === 'updating'

  useMenus(() => [
    { label: 'Présentation', items: [
      { label: 'Découvrir', checked: page === 'discover' && !appId && !manageId, run: () => home('discover') },
      { label: 'Mes apps', checked: page === 'mine' && !manageId, run: () => home('mine') },
      '-',
      ...cats.map((c) => ({ label: c, checked: page === 'cat' && cat === c, run: () => home('cat', c) })),
    ] },
    { label: 'Catalogue', items: [
      { label: 'Ajouter une app…', run: () => customDlg?.open(), disabled: !s.enabled },
      { label: 'Rechercher les mises à jour', run: checkUpdates, disabled: !s.enabled || !s.installed.length },
      { label: 'Actualiser le catalogue', run: () => s.refresh() },
    ] },
  ])

  // ---------- installation ----------
  let ports = $state({})
  let folder = $state('')
  let touched = $state(false)
  let formError = $state('')
  let viaTraefik = $state(false)
  // formulaire remis à zéro quand on ouvre une autre fiche (pas à chaque relecture du catalogue)
  $effect(() => { appId; untrack(() => { if (sel && !sel.installed) { ports = portsOf(sel); folder = sel.id; touched = false; formError = ''; viaTraefik = false } }) })
  const errors = $derived(sel && !sel.installed ? validateInstall(sel, ports, folder) : {})
  const canRoute = $derived(hasTraefik && traefik.enabled && !!traefik.domain && !!sel?.ports.some((p) => p.web))

  async function install(a, quick = false) {
    if (!quick) { touched = true; if (Object.keys(errors).length) return }
    const body = quick ? { ports: portsOf(a), folder: a.id } : { ports, folder, traefik: canRoute && viaTraefik }
    formError = ''
    try {
      await s.post(a.id, 'install', { ...body, ports: Object.fromEntries(Object.entries(body.ports).map(([k, v]) => [k, Number(v)])) })
      store.toast(`Installation de ${a.name} lancée`)
    } catch (e) { if (quick) store.toast(`${a.name} : ${e.message}`, 'err'); else formError = e.message }
  }

  async function checkUpdates() {
    try { await s.checkUpdates(); store.toast('Recherche des mises à jour lancée') } catch (e) { store.toast(e.message, 'err') }
  }

  // ---------- confirmation commune (mise à jour, arrêt, réglages, désinstallation) ----------
  let dlg = $state()
  let ask = $state(null) // { title, text, label, danger, run }
  const confirm = (a) => { ask = a; dlg.showModal() }
  async function doConfirm() {
    const a = ask
    dlg.close()
    try { await a.run() } catch (e) { store.toast(e.message, 'err') }
  }
  const askUpdate = (a) => confirm({ title: `Mettre à jour ${a.name} ?`, text: 'Coupée quelques instants puis recréée avec la nouvelle image. Données et ports inchangés.',
    label: 'Mettre à jour', run: async () => { await s.post(a.id, 'update', { confirm: true }); store.toast(`Mise à jour de ${a.name} lancée`) } })
  const askUninstall = (a) => confirm({ title: `Désinstaller ${a.name} ?`, text: `Les données restent dans ${s.dataRoot}. Une réinstallation avec le même dossier les retrouve.`,
    label: 'Désinstaller', danger: true, run: async () => { await s.post(a.id, 'uninstall', { confirm: true }); manageId = null; store.toast(`${a.name} désinstallée, données conservées`) } })
  const askPower = (a, action) => confirm({ title: `${action === 'stop' ? 'Arrêter' : 'Redémarrer'} ${a.name} ?`,
    text: action === 'stop' ? 'Ses connexions en cours seront coupées.' : 'Coupée quelques secondes puis relancée.',
    label: action === 'stop' ? 'Arrêter' : 'Redémarrer', run: () => store.run(a.installed.name, action, true) })
  const askRemoveCustom = (a) => confirm({ title: `Supprimer le modèle ${a.name} ?`, text: '', label: 'Supprimer', danger: true,
    run: async () => { await s.removeCustom(a.id); appId = null; store.toast(`${a.name} retirée de la liste`) } })

  // ---------- page « Gérer » : réglages ----------
  let cfg = $state(null) // { ports, env, defaults }
  let editPorts = $state({})
  let editEnv = $state('')
  let editError = $state('')
  $effect(() => {
    const id = manageId, on = !!man, at = man?.installed?.container // relu après « Appliquer » ou une mise à jour (nouveau conteneur)
    untrack(() => {
      cfg = null; editError = ''
      if (!id || !on || !at) return
      s.config(id).then((c) => { if (manageId !== id) return; cfg = c; editPorts = portsOf(man); editEnv = envText(c.env) })
        .catch((e) => (editError = e.message))
    })
  })
  const editErrors = $derived(man ? validateEdit(man, editPorts) : {})
  const dirty = $derived(!!(cfg && man && (envText(cfg.env) !== editEnv.trim() || man.ports.some((p) => Number(editPorts[p.container]) !== Number(portsOf(man)[p.container])))))
  function askSave(a) {
    const { env, error } = parseEnv(editEnv)
    editError = error ?? (Object.values(editErrors)[0] ?? '')
    if (editError) return
    const p = Object.fromEntries(Object.entries(editPorts).map(([k, v]) => [k, Number(v)]))
    confirm({ title: `Appliquer les réglages de ${a.name} ?`, text: "L'app redémarre. Si elle ne démarre pas, les réglages précédents sont rétablis.",
      label: 'Appliquer', run: async () => { await s.saveConfig(a.id, p, env); store.toast(`${a.name} : nouveaux réglages en cours`) } })
  }
  async function linkSso(a) {
    try { await s.post(a.id, 'sso', { confirm: true }); store.toast(`${a.name} : raccordement à Authentik en cours`) } catch (e) { store.toast(e.message, 'err') }
  }
  const logs = (a) => wm.open('logs', { name: a.installed.name, title: `Journaux de ${a.installed.name}` }, `logs:${a.installed.name}`)

  let customDlg = $state()
  async function addCustom(payload) {
    const id = await s.addCustom(payload)
    go({ appId: id })
    store.toast(`${payload.name} ajoutée au catalogue`)
  }
  const dataPath = (v) => `${s.dataRoot || '…'}/${folder || sel.id}/${v.sub}`
</script>

<!-- Bouton d'action façon App Store : Obtenir / Ouvrir / progression -->
{#snippet action(a, big = false)}
  {#if busyJob(a)}
    <span class="pill busy" class:big title={a.job.step}><span class="spin" aria-hidden="true"></span>{a.job.state === 'installing' ? 'Installation' : 'Mise à jour'}</span>
  {:else if a.installed && a.update}
    <button class="pill" class:big onclick={(e) => { e.stopPropagation(); askUpdate(a) }} disabled={!s.enabled}>Mettre à jour</button>
  {:else if a.installed}
    <button class="pill" class:big onclick={(e) => { e.stopPropagation(); appUrl(a) ? openApp(a) : go({ page: 'mine', manageId: a.id }) }}>{appUrl(a) ? 'Ouvrir' : 'Gérer'}</button>
  {:else}
    <button class="pill get" class:big disabled={!s.enabled} onclick={(e) => { e.stopPropagation(); big ? install(a) : install(a, true) }}>{big ? 'Installer' : 'Obtenir'}</button>
  {/if}
{/snippet}

{#snippet card(a)}
  <li>
    <div class="card" role="button" tabindex="0" onclick={() => go({ appId: a.id })} onkeydown={(e) => e.key === 'Enter' && go({ appId: a.id })}>
      <CatalogIcon app={a} size={60} />
      <span class="txt"><b>{a.name}</b><small>{a.summary}</small></span>
      {@render action(a)}
    </div>
  </li>
{/snippet}

<div class="app">
  <div class="split">
    <nav class="places" aria-label="Centre d'apps">
      <input class="field search" type="search" bind:value={query} placeholder="Rechercher" aria-label="Rechercher une app">
      <button class:on={page === 'discover' && !query} onclick={() => home('discover')}><Icon name="store" size={15} /><span>Découvrir</span></button>
      <button class:on={page === 'mine' && !query} onclick={() => home('mine')}><Icon name="layers" size={15} /><span>Mes apps</span>
        {#if s.outdated.length}<small class="badge" title="Mises à jour disponibles">{s.outdated.length}</small>{:else}<small>{s.installed.length}</small>{/if}</button>
      <h3>Catégories</h3>
      {#each cats as c}
        <button class:on={page === 'cat' && cat === c && !query} onclick={() => home('cat', c)}><span>{c}</span><small>{byCat(c).length}</small></button>
      {/each}
      <span class="grow"></span>
      <button disabled={!s.enabled} onclick={() => customDlg.open()}><Icon name="plus" size={15} /><span>Ajouter une app…</span></button>
    </nav>

    <div class="main">
      <div class="toolbar" data-drag>
        {#if back.length && !query}<button class="tool" onclick={goBack} aria-label="Retour"><span class="chev">‹</span></button>{/if}
        <span class="title">{query ? 'Résultats' : manageId ? 'Gérer' : sel ? sel.name : page === 'mine' ? 'Mes apps' : page === 'cat' ? cat : 'Découvrir'}</span>
        <span class="grow"></span>
        {#if page === 'mine' && !manageId && s.installed.length && s.enabled}
          <button class="tool" disabled={s.check.state === 'running'} onclick={checkUpdates}><Icon name="download" size={14} />{s.check.state === 'running' ? s.check.step ?? 'Recherche…' : 'Rechercher les mises à jour'}</button>
        {/if}
        <select class="field mnav" aria-label="Rubrique" value={page === 'cat' ? 'cat:' + cat : page}
                onchange={(e) => { const v = e.currentTarget.value; v.startsWith('cat:') ? home('cat', v.slice(4)) : home(v) }}>
          <option value="discover">Découvrir</option><option value="mine">Mes apps</option>
          {#each cats as c}<option value={'cat:' + c}>{c}</option>{/each}
        </select>
        <input class="field msearch" type="search" bind:value={query} placeholder="Rechercher" aria-label="Rechercher une app">
      </div>
      {#if s.error}<div class="banner" role="alert">{s.error}</div>{/if}
      {#if s.check.state === 'error'}<div class="banner" role="alert">La recherche de mises à jour a échoué : {s.check.error}</div>{/if}
      {#if s.loaded && !s.enabled}
        <div class="banner" role="status">{store.readOnly ? 'Mode lecture seule : installation désactivée.' : 'Installation désactivée : définis STORE_DATA_ROOT et STORE_BIND_IP.'}</div>
      {/if}

      <div class="view body">
        {#if query.trim()}
          <!-- Recherche -->
          <ul class="grid">{#each results as a (a.id)}{@render card(a)}{/each}</ul>
          {#if !results.length}<p class="hint">Aucune app ne correspond à « {query} ».</p>{/if}

        {:else if man}
          <!-- Gérer une app installée -->
          <header class="hero small">
            <CatalogIcon app={man} size={72} />
            <div class="who">
              <h1>{man.name}</h1>
              <p class="state {stateOf(man)?.tone}">{stateOf(man)?.label}</p>
            </div>
            <div class="acts">
              {#if appUrl(man)}<button class="pill big" onclick={() => openApp(man)}>Ouvrir</button>{/if}
            </div>
          </header>
          {#if busyJob(man)}<p class="progress" role="status"><span class="spin" aria-hidden="true"></span>{man.job.step}</p>{/if}
          {#if man.job?.state === 'error'}<p class="err" role="alert">{man.job.error}</p>{/if}

          <div class="row-actions">
            {#if man.installed.state === 'running'}
              <button class="btn" disabled={store.readOnly || busyJob(man)} onclick={() => askPower(man, 'restart')}><Icon name="restart" size={13} />Redémarrer</button>
              <button class="btn" disabled={store.readOnly || busyJob(man)} onclick={() => askPower(man, 'stop')}>Arrêter</button>
            {:else}
              <button class="btn" disabled={store.readOnly || busyJob(man)} onclick={() => store.run(man.installed.name, 'start')}>Démarrer</button>
            {/if}
            <button class="btn" onclick={() => logs(man)}><Icon name="logs" size={13} />Journaux</button>
            <button class="btn" onclick={() => go({ appId: man.id })}>Fiche de l'app</button>
          </div>

          {#if man.update}
            <section class="box upd">
              <p><b>Nouvelle version disponible.</b></p>
              <button class="btn primary" disabled={!s.enabled || busyJob(man)} onclick={() => askUpdate(man)}>Mettre à jour…</button>
            </section>
          {/if}

          <h2>Réglages</h2>
          <section class="box form">
            {#if !cfg && !editError}<p class="muted">Lecture des réglages…</p>{/if}
            {#if cfg}
              {#each man.ports as p}
                <label>
                  <span>{p.label || `Port ${p.container}`} <small class="muted">({p.udp ? 'TCP + UDP, ' : ''}{p.container} dans le conteneur{p.fixed ? ', imposé' : ''})</small></span>
                  <input class="field" type="number" min="1024" max="65535" bind:value={editPorts[p.container]} disabled={!s.enabled || p.fixed} aria-invalid={!!editErrors[p.container]}>
                  {#if editErrors[p.container]}<small class="err">{editErrors[p.container]}</small>{/if}
                </label>
              {/each}
              <label>
                <span>Variables d'environnement <small class="muted">(NOM=valeur, une par ligne ; remplacent celles du catalogue)</small></span>
                <textarea class="field mono" rows="4" bind:value={editEnv} disabled={!s.enabled} spellcheck="false"
                          placeholder={envText(cfg.defaults) || 'NOM=valeur'}></textarea>
              </label>
              {#if Object.keys(cfg.defaults).length}<p class="muted small">Catalogue : <span class="mono">{Object.keys(cfg.defaults).join(', ')}</span></p>{/if}
            {/if}
            {#if editError}<p class="err" role="alert">{editError}</p>{/if}
            <div class="end"><button class="btn primary" disabled={!s.enabled || !dirty || busyJob(man)} onclick={() => askSave(man)}>Appliquer…</button></div>
          </section>

          {#if man.sso && hasAuthentik}
            <h2>Connexion unique</h2>
            <section class="box line">
              <span>Authentik</span>
              <button class="btn" disabled={!s.enabled || busyJob(man)} onclick={() => linkSso(man)} title="Recrée la connexion dans Authentik et relance l'app (données conservées)">Raccorder</button>
            </section>
          {/if}

          {#if man.id === 'traefik'}<h2>Adresses</h2><section class="box"><TraefikRoutes httpPort={man.installed.map?.['80']} httpsPort={man.installed.map?.['443']} /></section>{/if}

          <h2>Informations</h2>
          <dl class="box info">
            <dt>Conteneur</dt><dd class="mono">{man.installed.name}{#if man.installed.members?.length} + {man.installed.members.map((m) => m.name).join(', ')}{/if}</dd>
            <dt>Image</dt><dd class="mono">{man.image}</dd>
            <dt>Ports</dt><dd>{man.installed.ports.join(', ') || 'aucun'}</dd>
            <dt>Données</dt><dd class="mono">{s.dataRoot}</dd>
          </dl>

          <div class="danger-zone"><button class="btn danger" disabled={store.readOnly || busyJob(man)} onclick={() => askUninstall(man)}>Désinstaller…</button></div>

        {:else if sel}
          <!-- Fiche d'une app -->
          <header class="hero">
            <CatalogIcon app={sel} size={112} />
            <div class="who">
              <h1>{sel.name}</h1>
              <p class="muted">{sel.summary}</p>
              <div class="acts">
                {@render action(sel, true)}
                {#if sel.installed}<button class="pill alt big" onclick={() => go({ page: 'mine', manageId: sel.id })}>Gérer</button>{/if}
              </div>
            </div>
          </header>

          <ul class="facts">
            <li><small>Catégorie</small><b>{sel.category}</b></li>
            <li><small>Conteneurs</small><b>{1 + (sel.stack?.length ?? 0)}</b></li>
            <li><small>Port{sel.ports.length > 1 ? 's' : ''}</small><b>{(sel.installed?.ports.length ? sel.installed.ports : sel.ports.map((p) => p.default)).join(', ')}</b></li>
            <li><small>Connexion</small><b>{sel.sso ? 'Authentik' : 'Propre'}</b></li>
            <li><small>Source</small><b>{sel.custom ? 'Perso' : 'Catalogue'}</b></li>
          </ul>

          {#if sel.job?.state === 'error'}<p class="err" role="alert">{sel.job.error}</p>{/if}
          {#if busyJob(sel)}<p class="progress" role="status"><span class="spin" aria-hidden="true"></span>{sel.job.step}</p>{/if}
          {#if sel.note}<p class="note">{sel.note}</p>{/if}

          {#if !sel.installed && !busyJob(sel)}
            <h2>Installation</h2>
            <section class="box form">
              {#if formError}<p class="err" role="alert">{formError}</p>{/if}
              {#if canRoute}
                <label class="check"><input type="checkbox" bind:checked={viaTraefik} disabled={!s.enabled}><span>Adresse Traefik : <span class="mono">{slug(sel.id)}.{traefik.domain}</span></span></label>
              {/if}
              {#if sel.sso && hasAuthentik}<p class="muted small">Connexion unique Authentik automatique.</p>{/if}
              {#each sel.ports as p}
                <label>
                  <span>{p.label} <small class="muted">({p.udp ? 'TCP + UDP, ' : ''}{p.container} dans le conteneur{p.fixed ? ', imposé' : ''})</small></span>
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
              {#if sel.volumes.length}
                <table><tbody>{#each sel.volumes as v}<tr><td>{v.label}</td><td class="mono">{dataPath(v)}</td></tr>{/each}</tbody></table>
              {/if}
            </section>
          {/if}

          <h2>Informations</h2>
          <dl class="box info">
            <dt>Image</dt><dd class="mono">{sel.image}</dd>
            {#if sel.stack?.length}<dt>Pile</dt><dd>{sel.name}, {sel.stack.join(', ')}</dd>{/if}
            <dt>Ports</dt><dd>{sel.ports.map((p) => `${p.label || p.container}${p.udp ? ' (TCP + UDP)' : ''}`).join(' · ')}</dd>
            {#if sel.volumes.length}<dt>Données</dt><dd>{sel.volumes.map((v) => v.label || v.sub).join(' · ')}</dd>{/if}
          </dl>
          {#if sel.custom && !sel.installed}
            <div class="danger-zone"><button class="btn" disabled={!s.enabled} onclick={() => askRemoveCustom(sel)}>Supprimer ce modèle…</button></div>
          {/if}

          {#if byCat(sel.category).length > 1}
            <h2>Aussi dans {sel.category}</h2>
            <ul class="grid">{#each byCat(sel.category).filter((a) => a.id !== sel.id).slice(0, 6) as a (a.id)}{@render card(a)}{/each}</ul>
          {/if}

        {:else if page === 'mine'}
          <!-- Mes apps -->
          {#if s.outdated.length}<p class="note">{s.outdated.length} mise{s.outdated.length > 1 ? 's' : ''} à jour disponible{s.outdated.length > 1 ? 's' : ''}.</p>{/if}
          <ul class="mine">
            {#each [...s.installed, ...s.apps.filter((a) => !a.installed && busyJob(a))] as a (a.id)}
              {@const st = stateOf(a)}
              <li>
                <button class="who" onclick={() => go({ manageId: a.id })}>
                  <CatalogIcon app={a} size={44} />
                  <span class="txt"><b>{a.name}</b><small class="state {st?.tone}">{st?.label}</small></span>
                </button>
                {@render action(a)}
                {#if a.installed}<button class="pill alt" onclick={() => go({ manageId: a.id })}>Gérer</button>{/if}
              </li>
            {:else}
              <li class="hint">{s.loaded ? 'Aucune app installée.' : 'Lecture…'}</li>
            {/each}
          </ul>

        {:else if page === 'cat'}
          <ul class="grid">{#each byCat(cat) as a (a.id)}{@render card(a)}{/each}</ul>

        {:else}
          <!-- Découvrir -->
          {#if !s.loaded}<p class="hint">Lecture du catalogue…</p>{/if}
          {#each cats as c}
            <section class="shelf">
              <header><h2>{c}</h2>{#if byCat(c).length > 6}<button class="link" onclick={() => go({ page: 'cat', cat: c })}>Tout voir</button>{/if}</header>
              <ul class="grid">{#each byCat(c).slice(0, 6) as a (a.id)}{@render card(a)}{/each}</ul>
            </section>
          {/each}
        {/if}
      </div>
    </div>
  </div>
</div>

<CustomAppDialog bind:this={customDlg} onadd={addCustom} />

<dialog bind:this={dlg} aria-labelledby="st-title" onclose={() => (ask = null)}>
  {#if ask}
    <div class="msg">
      <p id="st-title"><b>{ask.title}</b></p>
      {#if ask.text}<p>{ask.text}</p>{/if}
    </div>
    <footer><button class="btn" onclick={() => dlg.close()}>Annuler</button><button class="btn {ask.danger ? 'danger' : 'primary'}" onclick={doConfirm}>{ask.label}</button></footer>
  {/if}
</dialog>

<style>
  .grow { flex: 1; }
  .split { flex: 1; min-height: 0; display: flex; }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; }

  /* Barre latérale : recherche, Découvrir, Mes apps, catégories */
  .places { width: 200px; flex: none; display: flex; flex-direction: column; padding: 48px 8px 8px; margin: 8px; border-radius: calc(var(--radius) - 8px);
            background: var(--side-solid); box-shadow: var(--glass-rim); overflow-y: auto; }
  .places .search { width: 100%; margin-bottom: 8px; flex: none; }
  .places h3 { margin: 12px 8px 4px; font-size: 11px; font-weight: 600; color: var(--muted); }
  .places button { width: 100%; flex: none; display: flex; align-items: center; gap: 8px; height: 30px; padding: 0 8px; border: 0;
                   border-radius: var(--radius-item); background: transparent; text-align: left; cursor: var(--cur-arrow); color: var(--text); }
  .places button span { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .places button:hover:not(:disabled) { background: rgba(0,0,0,.05); }
  .places button.on { background: rgba(0,0,0,.1); }
  .places button:disabled { opacity: .45; }
  .places small { color: var(--muted); }
  .badge { min-width: 18px; height: 18px; padding: 0 5px; border-radius: 9px; background: var(--bad); color: #fff !important; font-size: 11px; font-weight: 600;
           display: inline-flex; align-items: center; justify-content: center; }

  .toolbar .title { font-weight: 700; font-size: 15px; padding-left: 6px; }
  .chev { font-size: 22px; line-height: 1; margin-top: -2px; }
  .msearch, .mnav { display: none; }
  .body { padding: 8px 28px 32px; }
  h1 { margin: 0; font-size: 26px; font-weight: 700; letter-spacing: -.01em; }
  h2 { margin: 26px 0 10px; font-size: 19px; font-weight: 700; }
  .muted { color: var(--muted); margin: 0; } .small { font-size: 12px; line-height: 1.45; }
  .mono { font-family: var(--mono); font-size: 11.5px; overflow-wrap: anywhere; }
  .err { color: var(--bad); margin: 8px 0; }

  /* Rayons de cartes */
  .shelf header { display: flex; align-items: baseline; justify-content: space-between; border-top: .5px solid var(--line); margin-top: 10px; }
  .shelf:first-of-type header { border-top: 0; margin-top: 0; }
  .link { border: 0; background: none; color: var(--accent); cursor: var(--cur-arrow); font-size: 13px; }
  .grid { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 4px 20px; }
  .card { display: flex; align-items: center; gap: 12px; padding: 10px 8px; border-radius: var(--radius-card); cursor: var(--cur-arrow); outline: 0; }
  .card:hover, .card:focus-visible { background: var(--soft); }
  .txt { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; text-align: left; }
  .txt b { font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .card .txt small { color: var(--muted); font-size: 12px; line-height: 1.35; display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }

  /* Boutons capsule façon App Store */
  .pill { flex: none; display: inline-flex; align-items: center; gap: 6px; height: 26px; min-width: 72px; justify-content: center; padding: 0 14px; border: 0;
          border-radius: 999px; background: var(--soft); color: var(--accent); font-weight: 700; font-size: 12.5px; cursor: var(--cur-arrow); }
  .pill:hover:not(:disabled) { background: color-mix(in srgb, var(--accent) 18%, var(--soft)); }
  .pill.big { height: 32px; min-width: 96px; font-size: 14px; padding: 0 20px; }
  .pill.get.big, .hero .pill.big:first-child:not(.alt):not(.busy) { background: var(--accent); color: #fff; }
  .pill.alt { color: var(--text); font-weight: 600; }
  .pill.busy { color: var(--muted); font-weight: 600; }
  .pill:disabled { opacity: .45; }

  /* Fiche */
  .hero { display: flex; gap: 24px; align-items: center; padding: 12px 0 18px; }
  .hero .who { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
  .hero .who .muted { font-size: 14px; line-height: 1.4; }
  .hero .acts { display: flex; gap: 8px; margin-top: 8px; }
  .hero.small { gap: 16px; padding-bottom: 8px; }
  .hero.small .acts { margin: 0; }
  .facts { list-style: none; margin: 0; padding: 12px 0; display: flex; border-top: .5px solid var(--line); border-bottom: .5px solid var(--line); overflow-x: auto; }
  .facts li { flex: 1; min-width: 96px; display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 0 10px; text-align: center; }
  .facts li + li { border-left: .5px solid var(--line); }
  .facts small { font-size: 10.5px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); font-weight: 600; }
  .facts b { font-size: 15px; color: var(--muted); }
  .note { margin: 14px 0 0; padding: 10px 14px; border-radius: var(--radius-card); background: var(--accent-soft); font-size: 12.5px; line-height: 1.5; }

  .box { margin: 0; padding: 14px 16px; border-radius: var(--radius-card); background: var(--soft); }
  .box.line, .box.upd { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
  .box.upd { margin-top: 14px; } .box.upd p { margin: 0; }
  .form label { display: flex; flex-direction: column; gap: 4px; margin-bottom: 12px; }
  .form .field { width: 100%; max-width: 420px; background: var(--view); }
  .form textarea.field { height: auto; padding: 8px 10px; max-width: none; resize: vertical; }
  .form label.check { flex-direction: row; align-items: center; gap: 8px; }
  .field[aria-invalid=true] { box-shadow: inset 0 0 0 1px var(--bad); }
  .end { display: flex; justify-content: flex-end; }
  .info { display: grid; grid-template-columns: max-content 1fr; gap: 8px 18px; }
  .info dt { color: var(--muted); } .info dd { margin: 0; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; }
  td { padding: 4px 0; border-top: .5px solid var(--line); vertical-align: top; } td:first-child { padding-right: 12px; white-space: nowrap; }
  .row-actions { display: flex; flex-wrap: wrap; gap: 6px; margin: 6px 0 0; }
  .danger-zone { margin-top: 24px; }
  .progress { display: flex; align-items: center; gap: 10px; color: var(--muted); }
  .spin { width: 12px; height: 12px; border: 2px solid var(--accent-soft); border-top-color: var(--accent); border-radius: 50%; animation: spin 1s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .spin { animation: none; } }

  /* Mes apps */
  .mine { list-style: none; margin: 0; padding: 0; }
  .mine li { display: flex; align-items: center; gap: 8px; padding: 8px 4px; border-bottom: .5px solid var(--line); }
  .mine .who { flex: 1; min-width: 0; display: flex; align-items: center; gap: 12px; border: 0; background: none; padding: 0; cursor: var(--cur-arrow); color: var(--text); }
  .mine .txt small { font-size: 12px; color: var(--muted); }

  dialog { width: min(300px, calc(100vw - 24px)); }
  dialog::backdrop { background: rgba(0,0,0,.18); }
  dialog .msg { padding: 20px 20px 4px; text-align: center; }
  dialog p { margin: 0 0 8px; line-height: 1.4; font-size: 12px; color: var(--muted); } dialog p b { color: var(--text); font-size: 13px; }
  dialog footer { display: flex; gap: 8px; padding: 8px 20px 18px; } dialog footer .btn { flex: 1; }

  @media (max-width: 767px) {
    .places { display: none; }
    .msearch, .mnav { display: block; flex: 1; min-width: 0; }
    .toolbar .title { display: none; }
    .body { padding: 8px 14px 24px; }
    .hero { gap: 14px; } .hero :global(.tile), .hero :global(.ci) { width: 72px !important; height: 72px !important; }
    h1 { font-size: 21px; }
    .grid { grid-template-columns: 1fr; }
  }
</style>
