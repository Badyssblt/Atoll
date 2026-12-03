<script>
  import AppIcon from './AppIcon.svelte'
  import Icon from './Icon.svelte'
  import { APPS, filterApps } from '../lib/wm.js'
  import { wm } from '../lib/wm.svelte.js'
  import { shell } from '../lib/ui.svelte.js'
  import { appStore } from '../lib/apps.svelte.js'
  import { appUrl } from '../lib/apps.js'

  let query = $state('')
  let input = $state()
  $effect(() => { input?.focus(); appStore.refresh() })
  const list = $derived(filterApps(query))
  const web = $derived(appStore.installed.filter((a) => appUrl(a) && (!query.trim() || a.name.toLowerCase().includes(query.trim().toLowerCase()))))
  const launch = (k) => { shell.launchpad = false; wm.activate(k) }
  function keys(e) {
    if (e.key === 'Escape') shell.launchpad = false
    else if (e.key === 'Enter' && list.length) launch(list[0])
  }
</script>

<!-- svelte-ignore a11y_no_static_element_interactions, a11y_click_events_have_key_events -->
<div class="lp" role="dialog" aria-label="Launchpad" tabindex="-1" onkeydown={keys} onclick={(e) => e.target === e.currentTarget || e.target.classList.contains('grid') ? (shell.launchpad = false) : null}>
  <label class="search">
    <Icon name="search" size={14} color="#fff" />
    <input bind:this={input} bind:value={query} placeholder="Rechercher" aria-label="Rechercher une application">
  </label>
  <ul class="grid">
    {#each list as k (k)}
      <li><button onclick={() => launch(k)}><AppIcon app={k} size={84} /><span>{APPS[k].short ?? APPS[k].title}</span></button></li>
    {/each}
    {#each web as a (a.id)}
      <li><a href={appUrl(a)} target="_blank" rel="noopener" onclick={() => (shell.launchpad = false)} title="S'ouvre dans un nouvel onglet">
        <span class="tile" style:background={a.tint}><Icon name={a.icon} size={44} color="#fff" /></span><span>{a.name}</span></a></li>
    {/each}
  </ul>
  {#if !list.length && !web.length}<p class="none">Aucune application ne correspond à « {query} ».</p>{/if}
</div>

<style>
  .lp { position: fixed; z-index: 950; inset: 0; display: flex; flex-direction: column; align-items: center; padding-top: 44px; overflow-y: auto;
        background: rgba(30,32,50,.62); color: #fff; animation: in .18s ease-out; }
  @supports (backdrop-filter: blur(1px)) { .lp { backdrop-filter: blur(40px) saturate(1.5) brightness(.8); } }
  @keyframes in { from { opacity: 0; transform: scale(1.04); } }
  @media (prefers-reduced-motion: reduce) { .lp { animation: none; } }
  .search { display: flex; align-items: center; gap: 6px; width: 240px; height: 28px; padding: 0 10px; border-radius: 8px; background: rgba(255,255,255,.18);
            box-shadow: inset 0 0 0 .5px rgba(255,255,255,.3); }
  .search:focus-within { background: rgba(255,255,255,.26); }
  input { flex: 1; min-width: 0; border: 0; outline: 0; background: transparent; color: #fff; }
  input::placeholder { color: rgba(255,255,255,.7); }
  .grid { list-style: none; margin: 56px 0 40px; padding: 0 5vw; display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
          gap: 40px 12px; width: min(1000px, 100%); align-content: start; flex: 1; }
  .grid button, .grid a { width: 100%; display: flex; flex-direction: column; align-items: center; gap: 10px; border: 0; background: transparent;
                          color: #fff; text-decoration: none; cursor: default; }
  .grid span:last-child { font-size: 13px; text-shadow: 0 1px 3px rgba(0,0,0,.5); text-align: center; }
  .tile { width: 84px; height: 84px; border-radius: 23%; display: flex; align-items: center; justify-content: center; box-shadow: 0 3px 8px rgba(0,0,0,.3); }
  .grid :global(.ai) { box-shadow: 0 3px 8px rgba(0,0,0,.3); border-radius: 23% !important; }
  .none { color: rgba(255,255,255,.8); }
</style>
