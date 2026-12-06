<script>
  import { useMenus } from '../lib/appmenu.svelte.js'
  import { session } from '../lib/auth.svelte.js'
  import { wm } from '../lib/wm.svelte.js'
  import { formatSize } from '../lib/format.js'
  import { treemap, kindOf, KIND_LABELS, crumbsOf } from '../lib/storage.js'

  let tab = $state('space')
  const admin = $derived(!session.enabled || session.admin)
  const errText = (e) => (e.message === 'Failed to fetch' ? 'Le serveur Atoll ne répond pas.' : e.message)

  // ---------- Espace occupé ----------
  let path = $state('')
  let d = $state(null)
  let scanning = $state(false)
  let error = $state('')
  let mapW = $state(0), mapH = $state(0)
  let hover = $state(null)

  async function scan(p = path, refresh = false) {
    scanning = true
    error = ''
    try {
      const r = await fetch(`/api/usage?path=${encodeURIComponent(p)}${refresh ? '&refresh=true' : ''}`)
      const j = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Analyse impossible.')
      d = j
      path = j.path
    } catch (e) { error = errText(e) } finally { scanning = false }
  }
  $effect(() => { session.role; scan('') })

  const rects = $derived(d ? treemap(d.children, mapW, mapH) : [])
  const crumbs = $derived(d ? crumbsOf(d.path, d.scope === 'host' ? 'Disque' : 'Partage') : [])
  const pct = (n) => (d?.size ? (100 * n) / d.size : 0)
  const parentOf = (p) => (p.includes('/') ? p.slice(0, p.lastIndexOf('/')) : '')
  const reveal = (e) => wm.open('fichiers', { goto: e.dir ? { path: e.path } : { path: parentOf(e.path), name: e.name } })
  const open = (e) => (e.dir ? scan(e.path) : reveal(e))

  // ---------- Disques ----------
  let disks = $state(null)
  let diskErr = $state('')
  let busy = $state('')
  let note = $state(null)

  async function loadDisks(rescan = false) {
    diskErr = ''
    try {
      let r = await fetch('/api/storage')
      if (r.status === 403) throw new Error("Réservé à l'administrateur : connecte-toi pour gérer les disques.")
      if (!r.ok) throw new Error('Lecture impossible.')
      disks = await r.json()
      if (rescan && disks.available) {
        busy = 'scan'
        r = await fetch('/api/storage/scan', { method: 'POST' })
        const j = await r.json().catch(() => ({}))
        if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Le service des disques ne répond pas.')
        disks = { ...disks, state: j }
      }
    } catch (e) { diskErr = errText(e) } finally { busy = '' }
  }
  $effect(() => { if (tab === 'disks') { session.role; loadDisks(true) } })

  async function order(action, target) {
    busy = `${action}:${target}`
    note = null
    try {
      const r = await fetch('/api/storage', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action, target }) })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Requête refusée.')
      disks = { ...disks, state: j }
      note = { ok: j.ok, text: j.message }
    } catch (e) { note = { ok: false, text: errText(e) } } finally { busy = '' }
  }
  const st = $derived(disks?.state)
  const canAct = $derived(disks?.available && !disks.read_only)
  const when = (t) => new Date(t * 1000).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' })

  useMenus(() => [
    { label: 'Stockage', items: [
      { label: 'Espace occupé', checked: tab === 'space', run: () => (tab = 'space') },
      { label: 'Disques', checked: tab === 'disks', run: () => (tab = 'disks') },
      '-',
      { label: 'Analyser à nouveau', run: () => (tab === 'space' ? scan(path, true) : loadDisks(true)) },
    ] },
  ])
</script>

<div class="app">
  <div class="toolbar" data-drag>
    <b class="ttl">Stockage</b>
    <span class="seg" role="tablist">
      <button role="tab" class:on={tab === 'space'} aria-selected={tab === 'space'} onclick={() => (tab = 'space')}>Espace occupé</button>
      <button role="tab" class:on={tab === 'disks'} aria-selected={tab === 'disks'} onclick={() => (tab = 'disks')}>Disques</button>
    </span>
    <span class="grow"></span>
    {#if tab === 'space'}
      <button class="btn" disabled={scanning || d?.parent == null} onclick={() => scan(d.parent)}>Remonter</button>
      <button class="btn" disabled={scanning} onclick={() => scan(path, true)}>{scanning ? 'Analyse…' : 'Analyser à nouveau'}</button>
    {:else}
      <button class="btn" disabled={!!busy || !disks?.available} onclick={() => loadDisks(true)}>{busy === 'scan' ? 'Lecture…' : 'Actualiser'}</button>
    {/if}
  </div>

  {#if tab === 'space'}
    <div class="view space">
      {#if error}<p class="banner" role="alert">{error}</p>{/if}
      {#if d}
        <nav class="crumbs" aria-label="Dossier analysé">
          {#each crumbs as c, i (c.path)}
            {#if i}<span>›</span>{/if}<button disabled={scanning} onclick={() => scan(c.path)}>{c.name}</button>
          {/each}
          <span class="grow"></span>
          <small>{formatSize(d.size)} · {d.files.toLocaleString('fr-FR')} fichiers{d.cached ? ` · analysé à ${when(d.scanned_at).split(' ')[1]}` : ''}</small>
        </nav>
        {#if d.partial}<p class="banner">Analyse partielle (trop de fichiers ou trop long) : les tailles sont des minimums.</p>{/if}
        {#if d.disk && !d.path}
          {@const used = (100 * d.disk.used) / d.disk.total}
          <div class="disk" title="Disque qui contient ce dossier">
            <div class="bar"><i style:width="{used}%" class:warn={used > 85}></i></div>
            <small>{formatSize(d.disk.used)} utilisés sur {formatSize(d.disk.total)} · {formatSize(d.disk.free)} libres</small>
          </div>
        {/if}
      {/if}

      <div class="map" class:dim={scanning} bind:clientWidth={mapW} bind:clientHeight={mapH} role="group" aria-label="Carte de l'espace occupé">
        {#each rects as r (r.item.path)}
          <button class="tile k-{kindOf(r.item)}" style:left="{r.x}px" style:top="{r.y}px" style:width="{r.w}px" style:height="{r.h}px"
                  title="{r.item.name} — {formatSize(r.item.size)} ({pct(r.item.size).toFixed(1)} %)" onclick={() => open(r.item)}
                  onmouseenter={() => (hover = r.item)} onmouseleave={() => (hover = null)}>
            {#if r.w > 70 && r.h > 34}<b>{r.item.name}</b><small>{formatSize(r.item.size)}</small>{/if}
          </button>
        {/each}
        {#if scanning && !rects.length}<p class="wait">Analyse du dossier… (un disque entier peut prendre une minute)</p>{/if}
        {#if d && !scanning && !rects.length}<p class="wait">Dossier vide.</p>{/if}
      </div>
      <p class="hint">{hover ? `${hover.name} · ${KIND_LABELS[kindOf(hover)]} · ${formatSize(hover.size)}` : 'Clique un dossier pour y entrer, un fichier pour le montrer dans Fichiers.'}</p>

      {#if d}
        <div class="cols">
          <section>
            <h2>Ce qui prend le plus de place ici</h2>
            <ul class="rows">
              {#each d.children.slice(0, 60) as c (c.path)}
                <li>
                  <button class="name" onclick={() => open(c)}><i class="sw k-{kindOf(c)}"></i>{c.name}{c.dir ? '/' : ''}</button>
                  <span class="pbar"><i style:width="{pct(c.size)}%"></i></span>
                  <span class="num">{formatSize(c.size)}</span>
                  <button class="link" title="Montrer dans Fichiers" onclick={() => reveal(c)}>Fichiers</button>
                </li>
              {/each}
              {#if d.more}<li class="more">… et {d.more} éléments plus petits</li>{/if}
            </ul>
          </section>
          <section>
            <h2>Plus gros fichiers</h2>
            <ul class="rows">
              {#each d.largest as f (f.path)}
                <li>
                  <button class="name" title={f.path} onclick={() => reveal(f)}><i class="sw k-{kindOf(f)}"></i>{f.name}</button>
                  <span class="num">{formatSize(f.size)}</span>
                </li>
              {:else}<li class="more">Aucun fichier.</li>{/each}
            </ul>
          </section>
        </div>
      {/if}
    </div>
  {:else}
    <div class="view body">
      {#if diskErr}<p class="banner" role="alert">{diskErr}</p>{/if}
      {#if disks && !disks.available}
        <p class="banner">Le service des disques n'est pas installé sur le serveur : relance la commande d'installation d'Atoll.</p>
      {:else if disks?.read_only}<p class="banner">Mode lecture seule : montage et instantanés désactivés.</p>{/if}
      {#if note}<p class={note.ok ? 'done' : 'banner'} role="status">{note.text}</p>{/if}

      {#if admin && st}
        <section>
          <h2>Disques USB et amovibles</h2>
          {#each st.devices as v (v.name)}
            <article class="card dev">
              <div><b>{v.label || v.name}</b><small>{v.model ? `${v.model} · ` : ''}/dev/{v.name} · {v.fstype} · {formatSize(v.size)}</small>
                {#if v.mountpoint}<small>Monté sur {v.mountpoint}</small>{/if}</div>
              {#if v.mountpoint}
                <button class="btn" onclick={() => wm.open('fichiers', { goto: { path: v.mountpoint.replace(/^\//, '') } })}>Ouvrir</button>
                {#if v.ours}<button class="btn" disabled={!canAct || !!busy} onclick={() => order('unmount', v.name)}>{busy === `unmount:${v.name}` ? 'Éjection…' : 'Éjecter'}</button>{/if}
              {:else if v.mountable}
                <button class="btn primary" disabled={!canAct || !!busy} onclick={() => order('mount', v.name)}>{busy === `mount:${v.name}` ? 'Montage…' : 'Monter'}</button>
              {:else}<small>Non montable ({v.fstype})</small>{/if}
            </article>
          {:else}<p class="empty">Aucun disque USB branché.</p>{/each}
        </section>

        {#if st.raid?.length}
          <section>
            <h2>RAID logiciel (mdadm)</h2>
            {#each st.raid as a (a.name)}
              <article class="card">
                <div class="head"><b>{a.name}</b><span class="pill" class:bad={a.degraded} class:ok={!a.degraded}><i></i>{a.degraded ? 'Dégradé' : a.state === 'active' ? 'Sain' : a.state}</span></div>
                <small>{a.level} · {a.devices.join(', ')}{a.status ? ` · [${a.status}]` : ''}</small>
                {#if a.progress}<div class="bar"><i style:width="{a.progress.percent}%"></i></div><small>{a.progress.kind === 'recovery' ? 'Reconstruction' : a.progress.kind === 'resync' ? 'Synchronisation' : a.progress.kind} : {a.progress.percent} %</small>{/if}
              </article>
            {/each}
          </section>
        {/if}

        {#if st.zfs?.length}
          <section>
            <h2>Pools ZFS</h2>
            {#each st.zfs as p (p.name)}
              <article class="card">
                <div class="head"><b>{p.name}</b><span class="pill" class:ok={p.health === 'ONLINE'} class:bad={p.health !== 'ONLINE'}><i></i>{p.health === 'ONLINE' ? 'En ligne' : p.health}</span></div>
                <div class="bar"><i style:width="{(100 * p.alloc) / p.size}%"></i></div>
                <small>{formatSize(p.alloc)} utilisés sur {formatSize(p.size)} · {formatSize(p.free)} libres</small>
                <div class="snaps">
                  <div class="head"><h3>Instantanés</h3>
                    <select bind:value={p.pick} aria-label="Jeu de données">
                      {#each st.datasets.filter((x) => x === p.name || x.startsWith(p.name + '/')) as ds (ds)}<option>{ds}</option>{/each}
                    </select>
                    <button class="btn" disabled={!canAct || !!busy} onclick={() => order('snapshot', p.pick ?? p.name)}>{busy.startsWith('snapshot') ? 'Création…' : 'Créer un instantané'}</button>
                  </div>
                  <ul class="rows">
                    {#each p.snapshots as s (s.name)}<li><span class="name">{s.name}</span><span class="num">{when(s.created)}</span><span class="num">{formatSize(s.used)}</span></li>
                    {:else}<li class="more">Aucun instantané.</li>{/each}
                  </ul>
                </div>
              </article>
            {/each}
          </section>
        {/if}
        {#if !st.raid?.length && !st.zfs?.length}<p class="empty">Ni RAID logiciel ni ZFS sur ce serveur.</p>{/if}
        <p class="hint">Relevé le {when(st.at)}. Les disques montés ici apparaissent dans Fichiers sous /media/atoll.</p>
      {/if}
    </div>
  {/if}
</div>

<style>
  .app { display: flex; flex-direction: column; height: 100%; }
  .toolbar { padding-left: 90px; }
  .ttl { font-size: 14px; margin-right: 6px; }
  .grow { flex: 1; }
  .seg { display: inline-flex; padding: 2px; border-radius: 999px; background: var(--soft); }
  .seg button { height: 24px; padding: 0 12px; border: 0; border-radius: 999px; background: transparent; color: var(--muted); font-size: 12px; }
  .seg button.on { background: var(--win); color: var(--text); box-shadow: 0 1px 2px rgba(0,0,0,.15); }
  .view { flex: 1; min-height: 0; overflow: auto; }
  .space { display: flex; flex-direction: column; padding: 4px 16px 16px; gap: 8px; }
  .body { padding: 6px 24px 24px; background: var(--group); }
  .crumbs { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; font-size: 12.5px; }
  .crumbs button { border: 0; background: none; padding: 2px 4px; border-radius: 6px; color: var(--accent); }
  .crumbs button:hover:not(:disabled) { background: var(--accent-soft); }
  .crumbs span { color: var(--muted); }
  .crumbs small, .disk small, .hint { color: var(--muted); font-size: 12px; }
  .hint { margin: 0; min-height: 16px; }
  .disk { display: flex; align-items: center; gap: 10px; }
  .disk .bar { flex: 1; max-width: 320px; }
  .bar { height: 6px; border-radius: 999px; background: var(--soft); overflow: hidden; margin: 6px 0 4px; }
  .bar i { display: block; height: 100%; background: var(--accent); border-radius: 999px; }
  .bar i.warn { background: var(--warn); }
  .map { position: relative; flex: none; height: clamp(220px, 46vh, 420px); border-radius: var(--radius-card, 14px); overflow: hidden; background: var(--soft); transition: opacity .2s; }
  .map.dim { opacity: .55; }
  .tile { position: absolute; border: 0; padding: 4px 6px; margin: 0; box-shadow: inset 0 0 0 1px rgba(255,255,255,.55); color: #fff; text-align: left;
          display: flex; flex-direction: column; justify-content: flex-start; overflow: hidden; font-size: 11.5px; line-height: 1.25; cursor: var(--cur-hand); }
  .tile:hover { filter: brightness(1.12); }
  .tile b { font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; text-shadow: 0 1px 2px rgba(0,0,0,.35); }
  .tile small { opacity: .85; text-shadow: 0 1px 2px rgba(0,0,0,.35); }
  .k-dir { background: #2f7de1; } .k-video { background: #c8443a; } .k-image { background: #1d9a5b; } .k-audio { background: #a24fc9; }
  .k-archive { background: #d98a1c; } .k-doc { background: #0a84a6; } .k-code { background: #5d656d; } .k-other { background: #8a8f98; }
  .wait { position: absolute; inset: 0; display: grid; place-items: center; margin: 0; color: var(--muted); }
  .cols { display: grid; grid-template-columns: minmax(0, 3fr) minmax(0, 2fr); gap: 16px; }
  @media (max-width: 700px) { .cols { grid-template-columns: 1fr; } }
  h2 { margin: 6px 0 6px; font-size: 13px; font-weight: 600; }
  h3 { margin: 0; font-size: 12.5px; font-weight: 600; flex: 1; }
  .rows { list-style: none; margin: 0; padding: 0; }
  .rows li { display: flex; align-items: center; gap: 8px; padding: 4px 2px; border-top: .5px solid var(--line); font-size: 12.5px; }
  .rows li:first-child { border-top: 0; }
  .name { flex: 1; min-width: 0; display: flex; align-items: center; gap: 7px; border: 0; background: none; padding: 0; text-align: left; color: var(--text);
          white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  button.name:hover { color: var(--accent); }
  .sw { flex: none; width: 10px; height: 10px; border-radius: 3px; }
  .pbar { width: 90px; height: 5px; border-radius: 999px; background: var(--soft); overflow: hidden; }
  .pbar i { display: block; height: 100%; background: var(--accent); }
  .num { color: var(--muted); font-variant-numeric: tabular-nums; white-space: nowrap; }
  .link { border: 0; background: none; color: var(--accent); font-size: 12px; padding: 0 2px; }
  .more, .empty { color: var(--muted); }
  section { margin-top: 18px; }
  .banner { margin: 10px 0 0; padding: 10px 14px; border-radius: 22px; background: var(--soft); }
  .done { margin: 10px 0 0; padding: 10px 14px; border-radius: 22px; background: var(--card); color: var(--text); }
  .card { background: var(--card); border-radius: 22px; padding: 14px 18px; margin-bottom: 10px; display: flex; flex-direction: column; gap: 2px; }
  .card small { color: var(--muted); }
  .card.dev { flex-direction: row; align-items: center; gap: 8px; }
  .card.dev > div { flex: 1; display: flex; flex-direction: column; min-width: 0; }
  .head { display: flex; align-items: center; gap: 8px; justify-content: space-between; }
  .pill { display: inline-flex; align-items: center; gap: 6px; height: 22px; padding: 0 10px; border-radius: 999px; font-size: 12px; background: var(--soft); }
  .pill i { width: 7px; height: 7px; border-radius: 50%; background: var(--faint); }
  .pill.ok i { background: var(--ok); } .pill.bad i { background: var(--bad); }
  .snaps { margin-top: 10px; }
  select { height: 26px; border-radius: 999px; padding: 0 8px; border: 0; background: var(--soft); color: var(--text); }
</style>
