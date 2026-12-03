<script>
  import AppIcon from './AppIcon.svelte'
  import Icon from './Icon.svelte'
  import { APPS, filterApps } from '../lib/wm.js'
  import { wm } from '../lib/wm.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { appStore } from '../lib/apps.svelte.js'
  import { appUrl } from '../lib/apps.js'

  let { onclose } = $props()
  let query = $state('')
  let sel = $state(0)
  let input = $state()
  const list = $derived(filterApps(query))
  $effect(() => { input?.focus(); appStore.refresh() })
  const installed = $derived(appStore.installed.filter((a) => appUrl(a) && (!query.trim() || a.name.toLowerCase().includes(query.trim().toLowerCase()))))
  $effect(() => { query; sel = 0 })

  const launch = (k) => { wm.open(k); onclose() }
  function keys(e) {
    if (e.key === 'Escape') onclose()
    else if (e.key === 'ArrowDown') { e.preventDefault(); sel = Math.min(sel + 1, list.length - 1) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); sel = Math.max(sel - 1, 0) }
    else if (e.key === 'Enter' && list[sel]) launch(list[sel])
  }
</script>

<!-- svelte-ignore a11y_no_static_element_interactions, a11y_click_events_have_key_events -->
<div class="catch" onclick={onclose}></div>
<div class="kick" role="dialog" aria-label="Lanceur d'applications" tabindex="-1" onkeydown={keys}>
  <div class="top">
    <span class="host"><b>homelab</b><small>{store.readOnly ? 'Lecture seule' : 'Accès complet'}</small></span>
    <label class="search">
      <Icon name="search" size={14} color="#6b7278" />
      <input bind:this={input} bind:value={query} placeholder="Rechercher…" aria-label="Rechercher une application">
    </label>
  </div>
  <ul role="listbox" aria-label="Applications">
    {#each list as k, i (k)}
      <li role="option" aria-selected={i === sel}>
        <button class:sel={i === sel} onclick={() => launch(k)} onpointerenter={() => (sel = i)}>
          <AppIcon app={k} size={32} />
          <span><b>{APPS[k].title}</b><small>{APPS[k].about}</small></span>
        </button>
      </li>
    {:else}
      {#if !installed.length}<li class="none">Aucune application ne correspond à « {query} ».</li>{/if}
    {/each}
  </ul>
  {#if installed.length}
    <h4>Apps installées <small>(s'ouvrent dans un nouvel onglet)</small></h4>
    <ul class="web">
      {#each installed as a (a.id)}
        <li><a href={appUrl(a)} target="_blank" rel="noopener" onclick={onclose}>
          <span class="tile" style:background={a.tint}><Icon name={a.icon} size={15} color="#fff" /></span>{a.name}</a></li>
      {/each}
    </ul>
  {/if}
  <footer><span><kbd>Alt+F1</kbd> ce menu</span><span><kbd>Alt+F4</kbd> fermer la fenêtre</span></footer>
</div>

<style>
  .catch { position: fixed; inset: 0; z-index: 900; }
  .kick { position: fixed; z-index: 901; left: 8px; bottom: 60px; width: 420px; max-width: calc(100vw - 16px);
          background: var(--win); border-radius: var(--radius); box-shadow: 0 0 0 1px rgba(0,0,0,.25), 0 16px 40px rgba(0,0,0,.3);
          display: flex; flex-direction: column; overflow: hidden; }
  .top { display: flex; align-items: center; gap: 12px; padding: 10px; border-bottom: 1px solid var(--line); }
  .host { display: flex; flex-direction: column; line-height: 1.2; padding-left: 2px; }
  .host small { color: var(--muted); font-size: 11.5px; }
  .search { flex: 1; display: flex; align-items: center; gap: 6px; height: 30px; padding: 0 8px; border: 1px solid var(--frame);
            border-radius: 4px; background: var(--view); }
  .search:focus-within { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent); }
  input { flex: 1; min-width: 0; border: 0; outline: 0; background: transparent; }
  ul { list-style: none; margin: 0; padding: 6px; background: var(--view); }
  button { width: 100%; display: flex; align-items: center; gap: 12px; padding: 6px 8px; border: 1px solid transparent;
           border-radius: 4px; background: transparent; text-align: left; }
  button.sel { background: var(--accent-soft); border-color: var(--accent-line); }
  button span { display: flex; flex-direction: column; min-width: 0; }
  small { color: var(--muted); font-size: 12px; }
  .none { padding: 16px 8px; color: var(--muted); }
  h4 { margin: 0; padding: 8px 14px 4px; font-size: 12px; font-weight: 600; color: var(--muted); background: var(--view); border-top: 1px solid var(--line); }
  h4 small { font-weight: 400; }
  .web { display: grid; grid-template-columns: 1fr 1fr; padding-top: 2px; }
  .web a { display: flex; align-items: center; gap: 8px; padding: 6px 8px; border: 1px solid transparent; border-radius: 4px; color: inherit; text-decoration: none; }
  .web a:hover, .web a:focus-visible { background: var(--accent-soft); border-color: var(--accent-line); outline: 0; }
  .tile { width: 26px; height: 26px; border-radius: 5px; display: inline-flex; align-items: center; justify-content: center; }
  footer { display: flex; gap: 18px; padding: 7px 12px; font-size: 11.5px; color: var(--muted); border-top: 1px solid var(--line); }
  kbd { font: inherit; padding: 0 4px; border: 1px solid var(--frame); border-radius: 3px; background: var(--view); color: var(--text); }
</style>
