<script>
  import AppIcon from './AppIcon.svelte'
  import Icon from './Icon.svelte'
  import { APPS, filterApps } from '../lib/wm.js'
  import { wm } from '../lib/wm.svelte.js'
  import { shell } from '../lib/ui.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { appStore } from '../lib/apps.svelte.js'
  import { appUrl } from '../lib/apps.js'

  let query = $state('')
  let sel = $state(0)
  let input = $state()
  $effect(() => { input?.focus(); appStore.refresh() })
  $effect(() => { query; sel = 0 })

  // Résultats : applications, services Docker (ouvrent leurs journaux), apps installées.
  const results = $derived.by(() => {
    const q = query.trim().toLowerCase()
    if (!q) return []
    const out = filterApps(q).map((k) => ({ kind: 'app', key: k, label: APPS[k].title, sub: APPS[k].about, run: () => wm.activate(k) }))
    for (const s of store.services.filter((s) => s.name.toLowerCase().includes(q)).slice(0, 5))
      out.push({ kind: 'svc', key: 's' + s.name, label: s.name, sub: `Service · ${s.state === 'running' ? 'en marche' : 'arrêté'} · ouvrir les journaux`,
                 run: () => wm.open('logs', { name: s.name, title: `Journaux : ${s.name}` }, 'logs:' + s.name) })
    for (const a of appStore.installed.filter((a) => appUrl(a) && a.name.toLowerCase().includes(q)))
      out.push({ kind: 'web', key: 'w' + a.id, label: a.name, sub: 'App installée · nouvel onglet', run: () => window.open(appUrl(a), '_blank', 'noopener'), tint: a.tint, icon: a.icon })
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
    <input bind:this={input} bind:value={query} placeholder="Recherche" aria-label="Rechercher une app ou un service" role="combobox" aria-expanded={results.length > 0} aria-controls="sp-list">
  </label>
  {#if results.length}
    <ul id="sp-list" role="listbox">
      {#each results as r, i (r.key)}
        <li role="option" aria-selected={i === sel}>
          <button class:sel={i === sel} onclick={() => go(r)} onpointerenter={() => (sel = i)}>
            {#if r.kind === 'app'}<AppIcon app={r.key} size={28} />
            {:else if r.kind === 'svc'}<span class="tile" style:background="#5d656d"><Icon name="layers" size={15} color="#fff" /></span>
            {:else}<span class="tile" style:background={r.tint}><Icon name={r.icon} size={15} color="#fff" /></span>{/if}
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
  .spot { position: fixed; z-index: 941; top: 18vh; left: 50%; transform: translateX(-50%); width: min(640px, calc(100vw - 24px)); border-radius: 14px; overflow: hidden;
          background: rgba(250,250,250,.97); box-shadow: 0 0 0 .5px rgba(0,0,0,.3), 0 24px 70px rgba(0,0,0,.4); }
  @supports (backdrop-filter: blur(1px)) { .spot { background: rgba(246,246,246,.82); backdrop-filter: blur(40px) saturate(1.8); } }
  .q { display: flex; align-items: center; gap: 10px; height: 52px; padding: 0 16px; }
  input { flex: 1; min-width: 0; border: 0; outline: 0; background: transparent; font-size: 22px; font-weight: 300; }
  ul { list-style: none; margin: 0; padding: 6px; border-top: .5px solid rgba(0,0,0,.12); max-height: 50vh; overflow-y: auto; }
  button { width: 100%; display: flex; align-items: center; gap: 10px; padding: 6px 10px; border: 0; border-radius: 7px; background: transparent; text-align: left; cursor: default; }
  button.sel { background: var(--accent); color: #fff; }
  button.sel small { color: rgba(255,255,255,.8); }
  .t { display: flex; flex-direction: column; min-width: 0; }
  small { color: var(--muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .tile { width: 28px; height: 28px; border-radius: 7px; display: inline-flex; align-items: center; justify-content: center; flex: none; }
  .none { margin: 0; padding: 14px 18px; border-top: .5px solid rgba(0,0,0,.12); color: var(--muted); }
</style>
