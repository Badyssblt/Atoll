<script>
  import Icon from './Icon.svelte'
  import FilePreview from './FilePreview.svelte'
  import { store } from '../lib/store.svelte.js'
  import { crumbs, join, contentUrl, entryKind, entryMeta, formatDate, uploadFile } from '../lib/files.js'

  let path = $state('')
  let data = $state(null)
  let error = $state(null)
  let preview = $state(null)
  let uploads = $state([])
  let dragging = $state(false)
  let picker = $state()

  async function load(p) {
    try {
      const r = await fetch(`/api/files?path=${encodeURIComponent(p)}`)
      if (!r.ok) throw new Error(r.status === 404 ? 'Dossier introuvable.' : 'Accès refusé.')
      data = await r.json()
      path = data.path
      error = null
    } catch (e) {
      error = e.message === 'Failed to fetch' ? "L'API ne répond pas." : e.message
    }
  }
  $effect(() => { load('') })

  const open = (e) => {
    const kind = entryKind(e)
    if (kind === 'dir') load(join(path, e.name))
    else if (kind === 'file') location.assign(contentUrl(join(path, e.name), true))
    else preview = { entry: e, path: join(path, e.name) }
  }

  async function send(files) {
    if (!data?.writable) return
    for (const file of files) {
      const u = { id: crypto.randomUUID(), name: file.name, progress: 0, error: null, done: false }
      uploads = [...uploads, u]
      try {
        const r = await uploadFile(path, file, (p) => (u.progress = p))
        u.done = true
        u.name = r.name
      } catch (e) {
        u.error = e.message
        store.toast(`${file.name} : ${e.message}`, 'err')
      }
    }
    await load(path)
    setTimeout(() => (uploads = uploads.filter((u) => u.error)), 3500)
  }
  const ondrop = (e) => { e.preventDefault(); dragging = false; send([...e.dataTransfer.files]) }
  const ondragover = (e) => { if (data?.writable && e.dataTransfer?.types?.includes('Files')) { e.preventDefault(); dragging = true } }
</script>

<div class="zone" role="region" aria-label="Fichiers" {ondrop} {ondragover} ondragleave={() => (dragging = false)}>
  <div class="head">
    <div class="grow">
      <h1>Fichiers</h1>
      <nav class="crumbs" aria-label="Chemin">
        {#each crumbs(path) as c, i}
          {#if i}<Icon name="chevron" size={12} />{/if}
          <button class:cur={i === crumbs(path).length - 1} onclick={() => load(c.path)}
                  aria-current={i === crumbs(path).length - 1 ? 'location' : undefined}>{c.name}</button>
        {/each}
      </nav>
    </div>
    {#if data?.writable}
      <button class="primary" onclick={() => picker.click()}><Icon name="upload" size={15} />Envoyer</button>
      <input bind:this={picker} type="file" multiple hidden onchange={(e) => { send([...e.currentTarget.files]); e.currentTarget.value = '' }}>
    {/if}
  </div>

  {#if error}<div class="banner" role="alert">{error}</div>{/if}

  {#if uploads.length}
    <ul class="card ups" aria-label="Envois">
      {#each uploads as u (u.id)}
        <li>
          <span class="n">{u.name}</span>
          {#if u.error}<span class="err">{u.error}</span>
          {:else if u.done}<span class="ok">Envoyé</span>
          {:else}<span class="bar" role="progressbar" aria-label="Envoi de {u.name}" aria-valuenow={Math.round(u.progress * 100)} aria-valuemin="0" aria-valuemax="100"><i style:width="{u.progress * 100}%"></i></span>{/if}
        </li>
      {/each}
    </ul>
  {/if}

  {#if !data && !error}
    <p class="empty">Chargement…</p>
  {:else if data}
    {#if data.parent !== null}
      <button class="up" onclick={() => load(data.parent)}><Icon name="chevron" size={14} />Dossier parent</button>
    {/if}
    {#if !data.entries.length}
      <p class="empty">Ce dossier est vide.{data.writable ? ' Glisse des fichiers ici pour les envoyer.' : ''}</p>
    {:else}
      <ul class="card">
        {#each data.entries as e (e.name)}
          {@const kind = entryKind(e)}
          <li class="row">
            <button class="main" onclick={() => open(e)}>
              <span class="tile {kind}"><Icon name={kind === 'dir' ? 'folder' : kind === 'image' ? 'image' : 'file'} size={17} color="#fff" /></span>
              <span class="grow"><span class="name">{e.name}</span><span class="sub">{entryMeta(e)} · {formatDate(e.modified)}</span></span>
            </button>
            {#if !e.dir}
              <a class="ico" href={contentUrl(join(path, e.name), true)} download={e.name} aria-label="Télécharger {e.name}" title="Télécharger"><Icon name="download" size={16} /></a>
            {/if}
          </li>
        {/each}
      </ul>
      {#if data.truncated}<p class="note">Seuls les 2000 premiers éléments sont affichés.</p>{/if}
    {/if}
  {/if}

  {#if dragging}<div class="drop" aria-hidden="true"><Icon name="upload" size={28} />Dépose pour envoyer dans « {crumbs(path).at(-1).name} »</div>{/if}
</div>
{#if preview}<FilePreview {...preview} onclose={() => (preview = null)} />{/if}

<style>
  .zone { position: relative; display: flex; flex-direction: column; gap: 14px; min-height: 100%; }
  .head { display: flex; align-items: flex-end; gap: 12px; }
  .grow { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  h1 { margin: 0; font-size: 22px; letter-spacing: -.2px; }
  .crumbs { display: flex; align-items: center; flex-wrap: wrap; gap: 2px; margin-top: 4px; color: var(--muted); }
  .crumbs button { border: 0; background: transparent; padding: 4px 6px; border-radius: 6px; color: var(--muted); min-height: 28px; }
  .crumbs button:hover { background: rgba(0,0,0,.06); }
  .crumbs .cur { color: var(--text); font-weight: 600; }
  .primary { display: flex; align-items: center; gap: 6px; height: 34px; padding: 0 16px; border: 0; border-radius: 8px; background: var(--accent); color: #fff; font-weight: 600; }
  .up { align-self: flex-start; display: flex; align-items: center; gap: 6px; border: 0; background: transparent; color: var(--accent); padding: 4px 4px; min-height: 28px; }
  .up :global(svg) { transform: rotate(180deg); }
  .card { list-style: none; margin: 0; padding: 0; background: #fff; border-radius: 12px; box-shadow: 0 0 0 1px var(--line); overflow: hidden; }
  .row { display: flex; align-items: center; border-bottom: 1px solid var(--line); }
  .row:last-child { border-bottom: 0; }
  .main { flex: 1; min-width: 0; display: flex; align-items: center; gap: 14px; min-height: 56px; padding: 8px 8px 8px 16px; border: 0; background: transparent; text-align: left; }
  .main:hover { background: rgba(0,0,0,.025); }
  .tile { flex: none; width: 34px; height: 34px; border-radius: 9px; display: flex; align-items: center; justify-content: center; box-shadow: inset 0 -2px 0 rgba(0,0,0,.12); background: #6f7885; }
  .tile.dir { background: #4a9fe6; } .tile.image { background: #9141ac; } .tile.text { background: #26a269; }
  .name { display: block; font-size: 13.5px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .sub { display: block; font-size: 12px; color: var(--muted); margin-top: 1px; }
  .grow { min-width: 0; }
  .ico { flex: none; width: 40px; height: 40px; margin-right: 8px; border-radius: 8px; display: flex; align-items: center; justify-content: center; color: var(--muted); }
  .ico:hover { background: rgba(0,0,0,.07); color: var(--text); }
  .ups { padding: 4px 0; } .ups li { display: flex; align-items: center; gap: 12px; padding: 6px 16px; }
  .n { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .bar { width: 140px; height: 6px; border-radius: 3px; background: rgba(0,0,0,.08); overflow: hidden; } .bar i { display: block; height: 100%; background: var(--accent); }
  .ok { color: #1a7f4b; font-weight: 600; } .err { color: #a3161f; font-weight: 600; }
  .banner { background: rgba(255,120,0,.12); color: #8a3300; padding: 10px 14px; border-radius: 10px; }
  .empty, .note { color: var(--muted); text-align: center; padding: 32px 0; margin: 0; } .note { padding: 8px; font-size: 12.5px; }
  .drop { position: absolute; inset: -8px; border: 2px dashed var(--accent); border-radius: 14px; background: rgba(47,125,225,.1); display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; color: var(--accent); font-weight: 600; pointer-events: none; }
  @media (max-width: 767px) { .ico { width: 44px; height: 44px; } .main { min-height: 60px; } .bar { width: 80px; } }
</style>
