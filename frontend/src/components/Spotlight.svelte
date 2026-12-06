<script>
  import AppIcon from './AppIcon.svelte'
  import Icon from './Icon.svelte'
  import CatalogIcon from './CatalogIcon.svelte'
  import { APPS, filterApps } from '../lib/wm.js'
  import { wm } from '../lib/wm.svelte.js'
  import { shell } from '../lib/ui.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { appStore, openApp } from '../lib/apps.svelte.js'
  import { appUrl } from '../lib/apps.js'
  import { SETTINGS_PANES } from '../lib/settings.js'

  let query = $state('')
  let sel = $state(0)
  let input = $state()
  $effect(() => { input?.focus(); appStore.refresh() })
  $effect(() => { query; sel = 0 })

  // Fichiers : recherche par nom côté serveur (même API que l'app Fichiers), après une courte pause de frappe.
  let files = $state([])
  $effect(() => {
    const q = query.trim()
    files = []
    if (q.length < 2) return
    const ctl = new AbortController()
    const t = setTimeout(async () => {
      try {
        const r = await fetch(`/api/files/search?path=&q=${encodeURIComponent(q)}`, { signal: ctl.signal })
        if (r.ok) files = (await r.json()).results.slice(0, 6)
      } catch { /* abandon ou serveur injoignable : pas de fichiers */ }
    }, 250)
    return () => { clearTimeout(t); ctl.abort() }
  })

  // Résultats : applications, réglages, services Docker (ouvrent leurs journaux), apps installées, fichiers.
  const results = $derived.by(() => {
    const q = query.trim().toLowerCase()
    if (!q) return []
    const out = filterApps(q).map((k) => ({ kind: 'app', key: k, label: APPS[k].title, sub: APPS[k].about, run: () => wm.activate(k) }))
    for (const p of SETTINGS_PANES.filter((p) => (p.label + ' ' + p.words).toLowerCase().includes(q)).slice(0, 3))
      out.push({ kind: 'set', key: 'r' + p.id, label: p.label, sub: 'Réglages', icon: p.icon, run: () => wm.open('reglages', { pane: p.id }) })
    for (const s of store.services.filter((s) => s.name.toLowerCase().includes(q)).slice(0, 5))
      out.push({ kind: 'svc', key: 's' + s.name, label: s.name, sub: `Service · ${s.state === 'running' ? 'en marche' : 'arrêté'} · ouvrir les journaux`,
                 run: () => wm.open('logs', { name: s.name, title: `Journaux : ${s.name}` }, 'logs:' + s.name) })
    for (const a of appStore.installed.filter((a) => appUrl(a) && a.name.toLowerCase().includes(q)))
      out.push({ kind: 'web', key: 'w' + a.id, label: a.name, sub: 'App installée', run: () => openApp(a), app: a })
    for (const f of files)
      out.push({ kind: 'file', key: 'f' + f.parent + '/' + f.name, label: f.name, sub: 'Fichiers · ' + (f.parent || '/'), icon: f.dir ? 'folder' : 'file',
                 run: () => wm.open('fichiers', { goto: f.dir ? { path: (f.parent ? f.parent + '/' : '') + f.name } : { path: f.parent, name: f.name } }) })
    return out
  })
  const go = (r) => { shell.spotlight = false; r.run() }
  function keys(e) {
    if (e.key === 'Escape') shell.spotlight = false
    else if (e.key === 'ArrowDown') { e.preventDefault(); sel = Math.min(sel + 1, results.length - 1) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); sel = Math.max(sel - 1, 0) }
    else if (e.key === 'Enter' && results[sel]) go(results[sel])
  }
</script>

<!-- svelte-ignore a11y_no_static_element_interactions, a11y_click_events_have_key_events -->
<div class="catch" onclick={() => (shell.spotlight = false)}></div>
<div class="spot" role="dialog" aria-label="Recherche" tabindex="-1" onkeydown={keys}>
  <label class="q">
    <Icon name="search" size={20} color="#6e6e73" />
    <input bind:this={input} bind:value={query} placeholder="Recherche" aria-label="Rechercher une app, un réglage, un service ou un fichier" role="combobox" aria-expanded={results.length > 0} aria-controls="sp-list">
  </label>
  {#if results.length}
    <ul id="sp-list" role="listbox">
      {#each results as r, i (r.key)}
        <li role="option" aria-selected={i === sel}>
          <button class:sel={i === sel} onclick={() => go(r)} onpointerenter={() => (sel = i)}>
            {#if r.kind === 'app'}<AppIcon app={r.key} size={28} />
            {:else if r.kind === 'svc'}<span class="tile" style:background="#5d656d"><Icon name="layers" size={15} color="#fff" /></span>
            {:else if r.kind === 'set' || r.kind === 'file'}<span class="tile plain"><Icon name={r.icon} size={16} /></span>
            {:else}<CatalogIcon app={r.app} size={28} />{/if}
            <span class="t"><b>{r.label}</b><small>{r.sub}</small></span>
          </button>
        </li>
      {/each}
    </ul>
  {:else if query.trim()}
    <p class="none">Aucun résultat pour « {query} ».</p>
  {/if}
</div>

<style>
  .catch { position: fixed; inset: 0; z-index: 940; }
  /* Tahoe : Spotlight en capsule de verre ; les résultats s'ouvrent dans le même bloc. */
  .spot { position: fixed; z-index: 941; top: 18vh; left: 50%; transform: translateX(-50%); animation: spot-in .22s var(--ease-out); width: min(660px, calc(100vw - 24px)); border-radius: 28px; overflow: hidden;
          background: var(--glass-solid); box-shadow: var(--glass-rim), 0 30px 80px rgba(0,0,0,.35); }
  @supports (backdrop-filter: blur(1px)) { .spot { background: var(--glass-strong); backdrop-filter: var(--glass-filter); } }
  @keyframes spot-in { from { opacity: 0; transform: translateX(-50%) scale(.96) translateY(-6px); } }
  @media (prefers-reduced-motion: reduce) { .spot { animation: none; } }
  .q { display: flex; align-items: center; gap: 12px; height: 56px; padding: 0 20px; }
  input { flex: 1; min-width: 0; border: 0; outline: 0; background: transparent; font-size: 22px; font-weight: 300; }
  ul { list-style: none; margin: 0; padding: 8px; border-top: .5px solid rgba(0,0,0,.08); max-height: 50vh; overflow-y: auto; }
  button { width: 100%; display: flex; align-items: center; gap: 10px; padding: 7px 12px; border: 0; border-radius: 14px; background: transparent; text-align: left; cursor: var(--cur-arrow); }
  button.sel { background: var(--accent); color: #fff; }
  button.sel small { color: rgba(255,255,255,.8); }
  .t { display: flex; flex-direction: column; min-width: 0; }
  small { color: var(--muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .tile.plain { background: var(--soft); color: var(--text); }
  .tile { width: 30px; height: 30px; border-radius: 8px; display: inline-flex; align-items: center; justify-content: center; flex: none; }
  .none { margin: 0; padding: 14px 20px; border-top: .5px solid rgba(0,0,0,.08); color: var(--muted); }
</style>
