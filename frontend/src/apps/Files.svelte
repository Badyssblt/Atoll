<script>
  import Icon from '../components/Icon.svelte'
  import { store } from '../lib/store.svelte.js'
  import { wm } from '../lib/wm.svelte.js'
  import { crumbs, join, contentUrl, entryKind, formatDate, uploadFile, postJson, KIND_LABEL } from '../lib/files.js'
  import { session } from '../lib/auth.svelte.js'
  import { shell } from '../lib/ui.svelte.js'
  import { formatSize } from '../lib/format.js'

  let path = $state('')
  let data = $state(null)
  let error = $state(null)
  let back = $state([])
  let sel = $state(null)
  let uploads = $state([])
  let dragging = $state(false)
  let picker = $state()
  const touch = matchMedia('(pointer: coarse)').matches

  async function load(p, remember = true) {
    try {
      const r = await fetch(`/api/files?path=${encodeURIComponent(p)}`)
      if (!r.ok) throw new Error(r.status === 404 ? 'Ce dossier n’existe plus.' : (await r.json().catch(() => ({}))).detail ?? 'Accès refusé à ce dossier.')
      const next = await r.json()
      if (remember && data && next.path !== path) back = [...back.slice(-30), path]
      data = next
      path = next.path
      sel = null
      error = null
    } catch (e) {
      error = e.message === 'Failed to fetch' ? 'Le serveur homelab-ui ne répond pas.' : e.message
    }
  }
  // Au démarrage et à chaque changement de session (connexion, déconnexion) : retour à la racine de la portée.
  $effect(() => { session.role; back = []; data = null; load('') })

  const goBack = () => { const p = back.at(-1); back = back.slice(0, -1); load(p, false) }
  function open(e) {
    const kind = entryKind(e)
    const p = join(path, e.name)
    if (kind === 'dir') load(p)
    else if (kind === 'file') location.assign(contentUrl(p, true))
    else wm.open('apercu', { path: p, entry: $state.snapshot(e), title: e.name }, `apercu:${p}`)
  }
  const click = (e) => (touch ? open(e) : (sel = e.name))
  const selected = $derived(data?.entries.find((e) => e.name === sel) ?? null)

  function keys(ev) {
    const list = data?.entries ?? []
    const i = list.findIndex((e) => e.name === sel)
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
      ev.preventDefault()
      const n = list[Math.max(0, Math.min(list.length - 1, i + (ev.key === 'ArrowDown' ? 1 : -1)))]
      if (n) sel = n.name
    } else if (ev.key === 'Enter' && selected) open(selected)
    else if (ev.key === 'Backspace' && data?.parent !== null) load(data.parent)
  }

  async function send(files) {
    if (!data?.writable) return
    for (const file of files) {
      const u = $state({ id: crypto.randomUUID(), name: file.name, progress: 0, error: null, done: false })
      uploads = [...uploads, u]
      try {
        const r = await uploadFile(path, file, (p) => (u.progress = p))
        u.done = true
        u.name = r.name
        store.toast(`${r.name} envoyé`)
      } catch (e) {
        u.error = e.message
        store.toast(`${file.name} : ${e.message}`, 'err')
      }
    }
    await load(path, false)
    setTimeout(() => (uploads = uploads.filter((u) => !u.done)), 2500)
  }
  const ondrop = (e) => { e.preventDefault(); dragging = false; send([...e.dataTransfer.files]) }
  const ondragover = (e) => { if (data?.writable && e.dataTransfer?.types?.includes('Files')) { e.preventDefault(); dragging = true } }
  // Créer, renommer, supprimer : réservés à l'administrateur, dans les zones inscriptibles.
  let dlg = $state()
  let action = $state(null) // { kind: 'mkdir' | 'rename' | 'delete', name?: string, recursive?: boolean }
  let field = $state('')
  let busy = $state(false)
  let formError = $state('')
  const ask = (kind) => {
    action = { kind, recursive: false }
    field = kind === 'rename' ? selected.name : ''
    formError = ''
    dlg.showModal()
  }
  const closeDlg = () => { dlg.close(); action = null }
  async function run(e) {
    e.preventDefault()
    busy = true
    formError = ''
    try {
      if (action.kind === 'mkdir') await postJson('/api/files/mkdir', { path, name: field.trim() })
      else if (action.kind === 'rename') await postJson('/api/files/rename', { path: join(path, selected.name), name: field.trim() })
      else await postJson('/api/files/delete', { path: join(path, selected.name), confirm: true, recursive: action.recursive })
      store.toast(action.kind === 'mkdir' ? `Dossier « ${field.trim()} » créé` : action.kind === 'rename' ? 'Élément renommé' : `« ${selected.name} » supprimé`)
      closeDlg()
      await load(path, false)
    } catch (err) {
      formError = err.message === 'Failed to fetch' ? 'Le serveur homelab-ui ne répond pas.' : err.message
      if (action?.kind === 'delete' && /pas vide/.test(formError)) action.recursive = true // propose « supprimer avec son contenu »
    } finally {
      busy = false
    }
  }
  const dirs = $derived(data?.entries.filter((e) => e.dir).length ?? 0)
</script>

<div class="app" role="region" aria-label="Fichiers" {ondrop} {ondragover} ondragleave={() => (dragging = false)}>
  <div class="toolbar">
    <button class="tool" onclick={goBack} disabled={!back.length} aria-label="Précédent" title="Précédent">
      <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3.5 5.5 8l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.5"/></svg></button>
    <button class="tool" onclick={() => load(data.parent)} disabled={!data || data.parent === null} aria-label="Dossier parent" title="Dossier parent (Retour arrière)">
      <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 10 8 5.5l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.5"/></svg></button>
    <nav class="crumbs field" aria-label="Emplacement">
      {#each crumbs(path, data?.root_name) as c, i}
        {#if i}<svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><path d="m3.5 2 3 3-3 3" fill="none" stroke="#8a9095" stroke-width="1.3"/></svg>{/if}
        <button class:cur={i === crumbs(path, data?.root_name).length - 1} onclick={() => load(c.path)}
                aria-current={i === crumbs(path, data?.root_name).length - 1 ? 'location' : undefined}>{c.name}</button>
      {/each}
    </nav>
    {#if data?.writable}
      <button class="tool" onclick={() => ask('mkdir')} title="Nouveau dossier"><Icon name="folder" size={14} />Nouveau dossier</button>
      {#if selected}
        <button class="tool" onclick={() => ask('rename')}>Renommer</button>
        <button class="tool del" onclick={() => ask('delete')}>Supprimer</button>
      {/if}
    {/if}
    {#if selected && !selected.dir}
      <a class="tool" href={contentUrl(join(path, selected.name), true)} download={selected.name}><Icon name="download" size={14} />Télécharger</a>
    {/if}
    {#if data?.writable}
      <button class="tool" onclick={() => picker.click()}><Icon name="upload" size={14} />Envoyer</button>
      <input bind:this={picker} type="file" multiple hidden onchange={(e) => { send([...e.currentTarget.files]); e.currentTarget.value = '' }}>
    {/if}
  </div>

  {#if error}<div class="banner" role="alert">{error}</div>{/if}

  <div class="split">
    <nav class="places" aria-label="Raccourcis">
      <h3>Emplacements</h3>
      {#each data?.places ?? [] as p (p.path)}
        <button class:on={p.path === '' ? path === '' : path === p.path || path.startsWith(p.path + '/')} onclick={() => load(p.path)}><Icon name="folder" size={15} />{p.name}</button>
      {/each}
      {#if session.enabled && !session.admin}
        <p class="note">Session invitée.<br><button class="link" onclick={() => (shell.login = true)}>Se connecter</button> pour parcourir tout le disque.</p>
      {/if}
    </nav>

    <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
    <div class="view" tabindex="0" onkeydown={keys} role="grid" aria-label="Contenu du dossier">
      {#if !data && !error}
        <p class="hint">Lecture du dossier…</p>
      {:else if data && !data.entries.length}
        <p class="hint">Ce dossier est vide.{data.writable ? ' Glisse des fichiers ici ou utilise « Envoyer ».' : ''}</p>
      {:else if data}
        <table>
          <thead><tr><th>Nom</th><th class="num">Taille</th><th class="date">Modifié</th></tr></thead>
          <tbody>
            {#each data.entries as e (e.name)}
              {@const kind = entryKind(e)}
              <tr class:sel={sel === e.name} onclick={() => click(e)} ondblclick={() => open(e)} aria-selected={sel === e.name}>
                <td class="name"><span class="ic {kind}"><Icon name={kind === 'dir' ? 'folder' : kind === 'image' ? 'image' : 'file'} size={16} /></span>{e.name}</td>
                <td class="num">{e.dir ? '' : formatSize(e.size)}</td>
                <td class="date">{formatDate(e.modified)}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      {/if}
    </div>
  </div>

  {#if uploads.length}
    <ul class="ups" aria-label="Envois en cours">
      {#each uploads as u (u.id)}
        <li>
          <span class="n">{u.name}</span>
          {#if u.error}<span class="err">{u.error}</span>
          {:else if u.done}<span>Envoyé</span>
          {:else}<span class="meter" role="progressbar" aria-label="Envoi de {u.name}" aria-valuenow={Math.round(u.progress * 100)} aria-valuemin="0" aria-valuemax="100"><i style:width="{u.progress * 100}%"></i></span>{/if}
        </li>
      {/each}
    </ul>
  {/if}

  <footer class="statusbar">
    {#if selected}
      <span>{selected.name}</span><span>{selected.dir ? 'Dossier' : `${KIND_LABEL[entryKind(selected)]}, ${formatSize(selected.size)}`}</span>
    {:else if data}
      <span>{dirs} dossier{dirs > 1 ? 's' : ''}, {data.entries.length - dirs} fichier{data.entries.length - dirs > 1 ? 's' : ''}</span>
      {#if data.truncated}<span>Seuls les 2000 premiers éléments sont affichés</span>{/if}
    {/if}
    <span class="grow"></span>
    {#if data?.scope === 'host'}<span>Disque entier · {session.user}</span>{/if}
    {#if data && !data.writable}<span>Lecture seule</span>{/if}
  </footer>

  <dialog bind:this={dlg} oncancel={() => (action = null)} aria-labelledby="fa-title">
    {#if action}
      <form onsubmit={run}>
        {#if action.kind === 'delete'}
          <svg width="52" height="52" viewBox="0 0 56 56" aria-hidden="true"><rect x="4" y="4" width="48" height="48" rx="12" fill="#ff453a"/><path d="M19 21h18M24 21v-3h8v3M21 21l1 17h12l1-17" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></svg>
          <h2 id="fa-title">Supprimer « {selected?.name} » ?</h2>
          <p class="sub">{#if action.recursive}Ce dossier n'est pas vide : tout son contenu sera supprimé.{:else}L'élément sera supprimé définitivement : il n'y a pas de corbeille.{/if} L'action est inscrite au journal d'audit.</p>
        {:else}
          <h2 id="fa-title">{action.kind === 'mkdir' ? 'Nouveau dossier' : 'Renommer'}</h2>
          <label>Nom<input class="field" bind:value={field} required maxlength="255" autocomplete="off"></label>
        {/if}
        {#if formError}<p class="err" role="alert">{formError}</p>{/if}
        <div class="row">
          <button type="button" class="btn" onclick={closeDlg}>Annuler</button>
          <button class="btn" class:primary={action.kind !== 'delete'} class:danger={action.kind === 'delete'} disabled={busy || (action.kind !== 'delete' && !field.trim())}>
            {action.kind === 'mkdir' ? 'Créer' : action.kind === 'rename' ? 'Renommer' : action.recursive ? 'Tout supprimer' : 'Supprimer'}
          </button>
        </div>
      </form>
    {/if}
  </dialog>

  {#if dragging}<div class="drop" aria-hidden="true">Dépose pour envoyer dans « {crumbs(path).at(-1).name} »</div>{/if}
</div>

<style>
  .app { position: relative; }
  .note { margin: 14px 8px 0; font-size: 12px; color: var(--muted); line-height: 1.45; }
  .link { border: 0; background: transparent; padding: 0; color: var(--accent); cursor: default; font: inherit; text-decoration: underline; }
  .tool.del { color: #d1343b; }
  dialog { border: 0; padding: 0; border-radius: 14px; width: min(300px, calc(100vw - 24px)); background: rgba(246,246,246,.98); color: var(--text); box-shadow: 0 0 0 .5px rgba(0,0,0,.3), 0 20px 50px rgba(0,0,0,.35); }
  dialog::backdrop { background: rgba(0,0,0,.18); }
  dialog form { display: flex; flex-direction: column; align-items: stretch; gap: 10px; padding: 20px 22px 18px; }
  dialog svg { align-self: center; } dialog h2 { margin: 0; text-align: center; font-size: 14px; }
  dialog .sub { margin: 0; text-align: center; font-size: 12px; color: var(--muted); line-height: 1.4; }
  dialog label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
  dialog label .field { height: 28px; color: var(--text); font-size: 13px; }
  dialog .err { margin: 0; color: #d1343b; font-size: 12px; text-align: center; }
  dialog .row { display: flex; gap: 8px; } dialog .row .btn { flex: 1; height: 28px; }
  .grow { flex: 1; }
  a.tool { color: inherit; text-decoration: none; }
  .crumbs { flex: 1; min-width: 0; display: flex; align-items: center; gap: 0; padding: 0 2px; overflow: hidden; }
  .crumbs button { flex: none; border: 0; background: transparent; padding: 2px 6px; border-radius: 3px; cursor: default; }
  .crumbs button:hover { background: var(--accent-soft); }
  .crumbs .cur { font-weight: 600; }
  .split { flex: 1; min-height: 0; display: flex; }
  .places { width: 180px; flex: none; padding: 8px 6px; background: var(--side-solid); border-right: .5px solid var(--frame); overflow-y: auto; }
  h3 { margin: 4px 6px 6px; font-size: 12px; font-weight: 600; color: var(--muted); }
  .places button { width: 100%; display: flex; align-items: center; gap: 8px; height: 28px; padding: 0 8px; border: 1px solid transparent;
                   border-radius: 6px; background: transparent; text-align: left; white-space: nowrap; overflow: hidden; cursor: default; }
  .places button :global(svg) { flex: none; color: #3d8fd9; }
  .places button:hover { background: rgba(0,0,0,.05); }
  .places button.on { background: rgba(0,0,0,.1); border-color: transparent; }
  .view:focus-visible { outline-offset: -2px; }
  table { width: 100%; border-collapse: separate; border-spacing: 0; table-layout: fixed; }
  th { position: sticky; top: 0; height: 26px; padding: 0 8px; background: #fff; border-bottom: .5px solid var(--frame); box-shadow: inset -.5px 0 0 var(--line);
       text-align: left; font-weight: 500; font-size: 12px; color: var(--muted); }
  th.num { width: 100px; } th.date { width: 130px; }
  td { height: 30px; padding: 0 8px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; cursor: default; }
  tbody tr:nth-child(even) td { background: var(--zebra); }
  tr.sel td:first-child { border-radius: 6px 0 0 6px; } tr.sel td:last-child { border-radius: 0 6px 6px 0; }
  tr.sel td { background: var(--accent) !important; color: #fff; }
  tr.sel .ic { color: #fff !important; }
  .name { display: flex; align-items: center; gap: 8px; }
  .ic { flex: none; display: flex; color: #6b7278; } .ic.dir { color: #3d8fd9; } .ic.image { color: #8e44ad; } .ic.text { color: #27ae60; }
  .num { text-align: right; font-variant-numeric: tabular-nums; }
  .date { color: var(--muted); } tr.sel .date { color: #fff; }
  .ups { flex: none; list-style: none; margin: 0; padding: 4px 10px; background: var(--win); border-top: 1px solid var(--line); }
  .ups li { display: flex; align-items: center; gap: 12px; height: 26px; }
  .n { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .meter { width: 140px; height: 8px; border: 1px solid var(--frame); border-radius: 2px; background: #fff; overflow: hidden; }
  .meter i { display: block; height: 100%; background: var(--accent); }
  .err { color: var(--bad); }
  .drop { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; border: 2px dashed var(--accent);
          background: rgba(47,125,225,.12); color: #1d5fae; font-weight: 600; pointer-events: none; }
  @media (max-width: 767px) { .places { display: none; } th.date, td.date { display: none; } td { height: 44px; } }
</style>
